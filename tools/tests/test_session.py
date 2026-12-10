# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0

import re
from pathlib import Path
from unittest.mock import Mock

import pytest

from rtx_tools import session
from rtx_tools._diag_win32 import Win32, WindowInfo
from rtx_tools.benchmark import runner, util

ENTER, ESC, T = 0x0D, 0x1B, ord("T")


class FakeGame:
    """Stands in for the game window: records posted messages and logs a reply when chat is sent.

    A screen that is open swallows chat. Escape closes it; with none open, Escape opens the pause menu, which the
    integrated server logs.
    """

    def __init__(
        self,
        log: Path,
        screen_open: bool = False,
        silent: bool = False,
        loading_enters: int = 0,
        answer: str | None = None,
    ):
        self.log = log
        self.answer = answer
        self.sent: list[str] = []
        self.screen_open = screen_open
        self.silent = silent
        # The world-loading screen: it swallows this many chat lines, Escape does not close it, and the game keeps
        # logging its own lines meanwhile.
        self.loading_enters = loading_enters
        self.loading = loading_enters > 0
        self.typed = ""
        self.messages: list[tuple[int, int, int]] = []
        self.native = Mock(spec=Win32)
        self.native.scan_code.side_effect = lambda key: key & 0x7F
        self.native.post_message.side_effect = self._post
        self.native.has_exited.return_value = False

    def _post(self, hwnd: int, message: int, wparam: int, lparam: int) -> None:
        self.messages.append((message, wparam, lparam))
        if message == session.WM_CHAR:
            self.typed += chr(wparam)
        elif message == session.WM_KEYUP and wparam == ENTER:
            sent, self.typed = self.typed, ""
            self.sent.append(sent)
            if self.loading_enters:
                self.loading_enters -= 1
                self.loading = self.loading_enters > 0 or self.loading
                self._log("[Render thread/INFO] (RemixRenderer) Reloading textures, materials, and terrain")
            elif not self.screen_open and not self.silent:
                self._log(f"[Render thread/INFO] [System] [CHAT] {self.answer or f'reply to {sent}'}")
        elif message == session.WM_KEYUP and wparam == ESC:
            if self.loading:
                self.loading = self.loading_enters > 0  # the loading screen ignores Escape, then goes on its own
                return
            self.screen_open = not self.screen_open
            if self.screen_open:
                self._log("[Server thread/INFO] (Minecraft) Saving and pausing game...")

    def _log(self, line: str) -> None:
        with self.log.open("a", encoding="utf-8") as stream:
            stream.write(line + "\n")


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(session.time, "sleep", lambda seconds: None)


@pytest.fixture
def client(tmp_path):
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "latest.log").write_text("[main/INFO] Steve joined the game\n", encoding="utf-8")
    return session.Client(pid=4242, hwnd=77, title="Minecraft 1.21.1", game_dir=tmp_path)


def test_key_names_map_to_virtual_keys():
    assert session.parse_key("f2") == 0x71
    assert session.parse_key("F12") == 0x7B
    assert session.parse_key("t") == ord("T")
    assert session.parse_key("7") == ord("7")
    assert session.parse_key("esc") == ESC
    assert session.parse_chord("F3+T") == [0x72, ord("T")]
    with pytest.raises(session.SessionError, match="Unknown key 'F25'"):
        session.parse_key("F25")


def test_game_directory_comes_from_the_command_line_then_the_checkout_then_the_launcher(tmp_path):
    project, fallback = tmp_path / "checkout", tmp_path / "prism" / ".minecraft"
    elsewhere = tmp_path / "instances" / "dev" / ".minecraft"

    launched = f'javaw.exe -cp x.jar Main --username a --gameDir "{elsewhere}" --assetsDir y'
    assert session.game_dir_from_command_line(launched, project, fallback) == elsewhere

    module = f"{project}\\versions\\1.21.1\\fabric"
    development = f"java.exe -Dfabric.dli.config={module}\\.gradle\\loom-cache\\launch.cfg @{module}\\build\\args Main"
    assert session.game_dir_from_command_line(development, project, fallback) == project / "run"

    relative = f"java.exe -cp {project}\\run\\x Main --gameDir ."
    assert session.game_dir_from_command_line(relative, project, fallback) == project / "run"

    assert session.game_dir_from_command_line("java.exe -cp other Main", project, fallback) == fallback


def test_the_client_is_a_checkout_java_process_that_owns_a_game_window(tmp_path, monkeypatch):
    project = tmp_path / "checkout"
    monkeypatch.setattr(util, "PROJECT_DIR", project)
    monkeypatch.setattr(util, "RUN_DIR", tmp_path / "prism" / ".minecraft")
    monkeypatch.setattr(
        runner,
        "java_process_command_lines",
        lambda: [
            (10, f"java.exe org.gradle.launcher.daemon.bootstrap.GradleDaemon {project}\\.gradle\\x"),
            (20, f"java.exe -cp {project}\\build\\classes Main --gameDir {project}\\run --quickPlaySingleplayer flat"),
            (30, "java.exe -cp C:\\other\\game Main"),
        ],
    )
    native = Mock(spec=Win32)
    native.visible_windows.return_value = [
        WindowInfo(1, 30, "Minecraft 1.21.1"),  # another checkout's game
        WindowInfo(2, 20, "Console"),  # this client's log window
        WindowInfo(3, 20, "Minecraft* 1.21.1 - Singleplayer"),
    ]
    native.window_class.side_effect = lambda hwnd: session.GLFW_WINDOW_CLASS if hwnd in (1, 3) else "ConsoleWindowClass"

    found = session.find_client(native)

    assert found == session.Client(20, 3, "Minecraft* 1.21.1 - Singleplayer", project / "run", "flat")
    native.visible_windows.return_value = [WindowInfo(1, 30, "Minecraft 1.21.1")]
    assert session.find_client(native) is None
    with pytest.raises(session.SessionError, match="No running Minecraft client"):
        session.require_client(native)


def test_a_chord_holds_every_key_but_the_last_and_releases_in_reverse(client, tmp_path):
    game = FakeGame(client.log)

    session.press(game.native, client, session.parse_chord("F3+T"))

    assert [(message, key) for message, key, _ in game.messages] == [
        (session.WM_KEYDOWN, 0x72),
        (session.WM_KEYDOWN, T),
        (session.WM_KEYUP, T),
        (session.WM_KEYUP, 0x72),
    ]
    down, up = game.messages[1][2], game.messages[2][2]
    assert down == 1 | ((T & 0x7F) << 16)
    assert up == down | 0xC0000000


def test_a_command_is_typed_into_chat_and_its_reply_is_read_from_the_log(client):
    game = FakeGame(client.log)

    result = session.send_command(game.native, client, "/rtx status", re.compile(r"reply to /rtx status"))

    assert result.ok
    assert result.lines == ["[Render thread/INFO] [System] [CHAT] reply to /rtx status"]
    # Chat opens with T as a key, not as a character, so the command is not prefixed with a stray letter.
    assert game.messages[0][:2] == (session.WM_KEYDOWN, T)
    assert "".join(chr(key) for message, key, _ in game.messages if message == session.WM_CHAR) == "/rtx status"


def _keys_up(game: FakeGame) -> list[int]:
    return [key for message, key, _ in game.messages if message == session.WM_KEYUP]


def test_a_command_swallowed_by_an_open_screen_is_retried_after_escape(client):
    game = FakeGame(client.log, screen_open=True)

    result = session.send_command(
        game.native, client, "/rtx dev settle", re.compile(r"reply to /rtx dev settle"), timeout=0.0, tries=2
    )

    assert result.ok
    assert _keys_up(game) == [T, ENTER, ESC, T, ENTER]


def test_a_command_that_landed_with_an_unexpected_reply_is_not_retyped(client):
    game = FakeGame(client.log)

    result = session.send_command(game.native, client, "/rtx status", re.compile(r"never"), timeout=0.0, tries=2)

    assert not result.ok
    assert result.lines == ["[Render thread/INFO] [System] [CHAT] reply to /rtx status"]
    assert _keys_up(game) == [T, ENTER]
    assert not game.screen_open


def test_a_silent_command_does_not_leave_the_pause_menu_open(client):
    # Nothing was logged, so the driver tries Escape; no screen was open, so that opened the pause menu.
    game = FakeGame(client.log, silent=True)

    result = session.send_command(game.native, client, "/gamerule x", re.compile(r"never"), timeout=0.0, tries=2)

    assert not result.ok
    assert _keys_up(game) == [T, ENTER, ESC, ESC]
    assert not game.screen_open


def test_lines_the_game_logs_on_its_own_do_not_pass_for_a_reply(client):
    # The loading screen swallows the first attempt while the game logs something unrelated.
    game = FakeGame(client.log, loading_enters=1)

    result = session.send_command(game.native, client, "/rtx status", re.compile(r"reply to"), timeout=0.0, tries=2)

    assert result.ok
    assert _keys_up(game) == [T, ENTER, ESC, T, ENTER]


def test_a_reply_is_a_chat_line_or_the_record_of_an_operator_command():
    assert session.LANDED.search("[00:00:01] [Render thread/INFO] (Minecraft) [System] [CHAT] Camera: idle")
    assert session.LANDED.search("[00:00:01] [Server thread/INFO] (Minecraft) [Steve: Changed the block at 8, 64, 6]")
    assert session.LANDED.search("[00:00:01] [Server thread/INFO]: [Steve: Running function scene:build]\n")
    assert not session.LANDED.search("[00:00:01] [Render thread/INFO] (ChunkManager) ChunkManager cleared")
    assert not session.LANDED.search("[00:00:01] [Server thread/INFO] (Minecraft) Steve joined the game")


def test_the_answer_is_picked_out_of_everything_the_game_logged():
    lines = [
        "[00:00:01] [Render thread/INFO] (PerformanceTimer) === Performance Report ===",
        "  Frame: 8.1 ms",
        "[00:00:01] [Render thread/INFO] (Minecraft) [System] [CHAT] Camera: idle",
        "  held at 8.5 64.0 2.5",
        "[00:00:01] [Render thread/INFO] (ChunkManager) ChunkManager cleared",
        "[00:00:02] [Server thread/INFO] (Minecraft) [Steve: Changed the block at 8, 64, 6]",
        "[00:00:02] [Render thread/ERROR] (RemixRenderer) Could not set the option",
        "java.lang.IllegalStateException: no renderer",
        "[00:00:03] [Render thread/INFO] (PerformanceTimer) Terrain: 1.0 ms",
    ]

    assert session.replies(lines) == [
        "Camera: idle",
        "  held at 8.5 64.0 2.5",
        "[Steve: Changed the block at 8, 64, 6]",
        "[00:00:02] [Render thread/ERROR] (RemixRenderer) Could not set the option",
        "java.lang.IllegalStateException: no renderer",
    ]


def test_replies_are_picked_out_of_a_forge_log_too():
    # Forge and NeoForge put the date and milliseconds in front of every line.
    lines = [
        "[25Nov2026 16:59:10.626] [Render thread/INFO] [com.nvidia.rtxremix.PerformanceTimer/]: ",
        "=== Performance Report (300 frames) ===",
        "[25Nov2026 16:59:18.056] [Render thread/INFO] [com.nvidia.rtxremix.minecraft.SceneSettle/]: Scene settled",
        "[25Nov2026 16:59:18.057] [Render thread/INFO] [net.minecraft.client.gui.components.ChatComponent/]: "
        "[System] [CHAT] Scene settled: 60 quiet frames",
    ]

    assert session.replies(lines) == ["Scene settled: 60 quiet frames"]


def test_the_settle_step_passes_its_timeout_to_the_game_and_reports_the_verdict(client):
    game = FakeGame(client.log, answer="Scene settled: 60 quiet frames after 180 frames; image steady")

    settled, lines = session.settle(game.native, client, quiet_frames=60, timeout=30)

    assert settled
    assert lines == ["Scene settled: 60 quiet frames after 180 frames; image steady"]
    assert game.sent == ["/rtx dev settle 60 30"]

    session.settle(game.native, client, geometry=True)

    assert game.sent[-1] == "/rtx dev settle geometry 60 60"


def test_the_measure_step_waits_for_the_frame_times(client):
    reply = "Measured 5.0 s: 1600 frames, mean 3.12 ms (320 fps), median 3.10 ms, longest 9.80 ms"
    game = FakeGame(client.log, answer=reply)

    measured, lines = session.measure(game.native, client, seconds=5)

    assert measured
    assert lines == [reply]
    assert game.sent == ["/rtx dev measure 5"]


def test_a_game_that_could_not_time_frames_fails_the_measure_step(client):
    game = FakeGame(client.log, answer="Frames NOT measured: the Remix renderer is not initialized")

    measured, lines = session.measure(game.native, client)

    assert not measured
    assert lines == ["Frames NOT measured: the Remix renderer is not initialized"]
    assert game.sent == ["/rtx dev measure 10"]


def test_the_window_line_says_whether_the_game_kept_the_foreground(client):
    game = FakeGame(client.log)
    game.native.client_size.return_value = (1280, 720)

    game.native.is_foreground.return_value = True
    assert session.describe_window(game.native, client, True) == "Window: 1280x720, in the foreground"
    assert session.describe_window(game.native, client, False) == (
        "Window: 1280x720, in the foreground for only part of the measurement"
    )
    game.native.is_foreground.return_value = False
    assert session.describe_window(game.native, client, False) == "Window: 1280x720, NOT in the foreground"


def test_gpu_memory_is_described_for_the_game_and_the_machine(machine):
    assert session.describe_gpu_memory(4242) == "GPU memory: 5120 MiB held by the game, 6656 MiB in use by all"
    machine["all"] = None
    assert session.describe_gpu_memory(4242) == "GPU memory: 5120 MiB held by the game"
    machine["process"] = None
    assert session.describe_gpu_memory(4242) == "GPU memory: no reading for the game"


def test_a_scene_that_did_not_settle_fails_the_settle_step(client):
    game = FakeGame(client.log, answer="Scene NOT settled after 30.0 s; image still changing")

    settled, lines = session.settle(game.native, client, timeout=30)

    assert not settled
    assert lines == ["Scene NOT settled after 30.0 s; image still changing"]


def test_the_burst_step_waits_for_the_files_and_names_the_folder_the_game_chose(client):
    game = FakeGame(client.log, answer="Burst capture 1764000000: 8 frames to Screenshots/burst_1764000000")
    waited = []

    folder, lines = session.capture_burst(
        game.native, client, wait_complete=lambda burst, timeout, frames: waited.append((burst, timeout, frames))
    )

    assert folder == client.game_dir / "Screenshots" / "burst_1764000000"
    assert waited == [(folder, 120.0, 8)]
    assert game.sent == ["/rtx dev capture burst"]
    assert lines == ["Burst capture 1764000000: 8 frames to Screenshots/burst_1764000000"]


def test_the_burst_step_sends_the_count_and_the_id_it_is_given(client):
    game = FakeGame(client.log, answer="Burst capture 5: 12 frames to Screenshots/burst_5")

    session.capture_burst(game.native, client, frames=12, burst_id=5, wait_complete=lambda *args: None)
    session.capture_burst(game.native, client, burst_id=5, wait_complete=lambda *args: None)

    assert game.sent == ["/rtx dev capture burst 12 5", "/rtx dev capture burst 8 5"]


def test_a_burst_the_game_refuses_is_not_waited_for(client):
    game = FakeGame(client.log, answer="Burst capture did NOT start: id 5 was the last burst; use a new id")
    waited = []

    folder, lines = session.capture_burst(
        game.native, client, burst_id=5, wait_complete=lambda burst, timeout, frames: waited.append(burst)
    )

    assert folder is None and not waited
    assert lines == ["Burst capture did NOT start: id 5 was the last burst; use a new id"]


def test_waiting_for_the_join_also_waits_out_the_loading_screen(client, monkeypatch):
    game = FakeGame(client.log, loading_enters=2)
    monkeypatch.setattr(session, "find_client", lambda native, game_dir: client)

    assert session.wait_joined(game.native, timeout=60.0, answer_wait=0.0) is client

    probes = "".join(chr(key) for message, key, _ in game.messages if message == session.WM_CHAR)
    assert probes == session.READY_PROBE * 3


def test_waiting_fails_when_the_joined_game_never_answers(client, monkeypatch):
    game = FakeGame(client.log, screen_open=True)
    monkeypatch.setattr(session, "find_client", lambda native, game_dir: client)

    with pytest.raises(session.SessionError, match="did not answer a command"):
        session.wait_joined(game.native, timeout=0.0, answer_wait=0.0)


SERVER_JOIN = (
    "[14:51:25] [Render thread/INFO] (Minecraft) Connecting to 127.0.0.1, 25599\n"
    "[14:51:27] [Render thread/INFO] (Minecraft) Loaded 2 advancements\n"
)


def test_a_server_join_is_the_advancements_that_follow_the_connection():
    loading = "[12:51:42] [Render thread/INFO] (Minecraft) Loaded 1399 advancements\n"

    assert session.joined_line(SERVER_JOIN) == "[14:51:27] [Render thread/INFO] (Minecraft) Loaded 2 advancements"
    assert session.joined_line(SERVER_JOIN.splitlines()[0]) is None
    # A single-player world loads its advancements before the player is in it.
    assert session.joined_line(loading) is None
    assert session.joined_line(loading + "[12:51:44] [Server thread/INFO] (Minecraft) Steve joined the game\n") == (
        "[12:51:44] [Server thread/INFO] (Minecraft) Steve joined the game"
    )


def test_waiting_for_the_join_takes_a_server_that_announces_nothing(client, monkeypatch):
    client.log.write_text(SERVER_JOIN, encoding="utf-8")
    game = FakeGame(client.log)
    monkeypatch.setattr(session, "find_client", lambda native, game_dir: client)

    assert session.wait_joined(game.native, timeout=60.0, answer_wait=0.0) is client


def test_waiting_for_the_join_fails_at_the_title_screen(client, monkeypatch):
    client.log.write_text("[12:00:00] [main/INFO] Loading Minecraft 1.21.1\n", encoding="utf-8")
    game = FakeGame(client.log)
    monkeypatch.setattr(session, "find_client", lambda native, game_dir: client)

    with pytest.raises(session.SessionError, match="did not join a world"):
        session.wait_joined(game.native, timeout=0.0, answer_wait=0.0)
    assert not game.messages


def test_the_preset_at_start_is_the_one_a_launch_named_or_the_one_the_runtime_chose(client):
    assert session.graphics_preset_at_start(client, "") is None

    runtime_log = client.game_dir / "rtx-remix" / "logs" / "remix-dxvk.log"
    runtime_log.parent.mkdir(parents=True)
    runtime_log.write_text(
        "[15:09:39.198] info:  Automatic Graphics Preset in use (Set rtx.graphicsPreset to something other than Auto)\n"
        "[15:09:39.199] info:  NVIDIA Blackwell architecture detected, setting default graphics settings to Ultra\n",
        encoding="utf-8",
    )
    assert session.graphics_preset_at_start(client, "") == "Ultra (chosen for the GPU)"

    named = "[12:00:03] [Render thread/INFO] (RTX Remix) Remix graphics preset 'high' applied for this session\n"
    assert session.graphics_preset_at_start(client, named) == "high (named at launch)"


def test_one_try_never_presses_escape(client):
    game = FakeGame(client.log, screen_open=True)

    result = session.send_command(game.native, client, "/rtx status", re.compile(r"reply"), timeout=0.0, tries=1)

    assert not result.ok
    assert _keys_up(game) == [T, ENTER]


def test_waiting_on_the_log_stops_when_the_game_exits(client):
    game = FakeGame(client.log)
    game.native.has_exited.return_value = True

    assert session.wait_for_log(game.native, client, re.compile("never"), timeout=60.0) is None
    assert session.wait_for_log(game.native, client, session.JOINED, timeout=60.0) == (
        "[main/INFO] Steve joined the game"
    )


@pytest.fixture
def machine(monkeypatch):
    """The machine facts `status` reads from Windows, as plain values a test can set."""
    readings = {"process": 5 * 1024**3, "all": 6 * 1024**3 + 512 * 1024**2}
    monkeypatch.setattr(session.gpu_memory, "process_dedicated_bytes", lambda pid: readings["process"])
    monkeypatch.setattr(session.gpu_memory, "machine_dedicated_bytes", lambda: readings["all"])
    return readings


def quiet_desktop(game: FakeGame) -> FakeGame:
    game.native.is_foreground.return_value = False
    game.native.responding.return_value = True
    game.native.client_size.return_value = (1280, 720)
    game.native.visible_windows.return_value = []
    return game


def test_status_reports_join_and_window_state(client, machine):
    game = quiet_desktop(FakeGame(client.log))

    report = session.status(game.native, client)

    assert report["pid"] == 4242
    assert report["joined"] is True
    assert report["foreground"] is False
    assert report["gameDir"] == str(client.game_dir)
    assert report["world"] is None
    assert report["windowSize"] == [1280, 720]
    assert report["graphicsPresetAtStart"] is None
    assert report["gpuMemoryMiB"] == 5120
    assert report["gpuMemoryAllProcessesMiB"] == 6656
    assert report["resourcePacks"] is None
    assert report["otherClients"] == []


def test_status_leaves_gpu_memory_empty_when_windows_has_no_reading(client, machine):
    machine["process"] = machine["all"] = None

    report = session.status(quiet_desktop(FakeGame(client.log)).native, client)

    assert report["gpuMemoryMiB"] is None
    assert report["gpuMemoryAllProcessesMiB"] is None


def test_resource_packs_are_the_folder_packs_of_the_last_load():
    log = (
        "[12:00:01] [Render thread/INFO] (Minecraft) Reloading ResourceManager: vanilla, fabric, fabric-api\n"
        "[12:00:09] [Render thread/INFO] (Minecraft) Steve joined the game\n"
        "[12:03:00] [Render thread/INFO] (Minecraft) Reloading ResourceManager: vanilla, fabric, "
        "file/RTX Remix Materials 0.61.0, file/overrides.zip\n"
    )

    assert session.resource_packs(log) == ["RTX Remix Materials 0.61.0", "overrides.zip"]
    assert session.resource_packs(log.splitlines()[0]) == []
    assert session.resource_packs("[12:00:00] [main/INFO] Loading Minecraft 1.21.1") is None


def test_other_clients_are_the_game_windows_of_other_java_processes(client):
    game = FakeGame(client.log)
    game.native.visible_windows.return_value = [
        WindowInfo(77, client.pid, "Minecraft 1.21.1"),
        WindowInfo(80, 5000, "Minecraft* 1.21.1 - Singleplayer"),
        WindowInfo(81, 6000, "Some other GLFW tool"),
        WindowInfo(82, 7000, "Editor"),
    ]
    game.native.window_class.side_effect = lambda hwnd: "Notepad" if hwnd == 82 else session.GLFW_WINDOW_CLASS
    game.native.process.side_effect = lambda pid: Mock(is_java=pid != 6000)
    lines = [(5000, r'javaw.exe -cp x net.minecraft.client.main.Main --gameDir "D:\other checkout\run" --version 1')]

    assert session.other_clients(game.native, client, lambda: lines) == [
        {"pid": 5000, "title": "Minecraft* 1.21.1 - Singleplayer", "gameDir": r"D:\other checkout\run"}
    ]


def test_other_clients_asks_for_no_command_lines_when_no_other_game_window_is_up(client):
    game = FakeGame(client.log)
    game.native.visible_windows.return_value = [WindowInfo(77, client.pid, "Minecraft 1.21.1")]
    game.native.window_class.return_value = session.GLFW_WINDOW_CLASS

    def never() -> list[tuple[int, str]]:
        raise AssertionError("the process list is slow to read and was not needed")

    assert session.other_clients(game.native, client, never) == []


def test_a_step_line_splits_like_a_shell_but_keeps_backslashes():
    assert session.split_step('command "/rtx dev settle 60 30" --expect "Scene (settled|NOT settled)"') == [
        "command",
        "/rtx dev settle 60 30",
        "--expect",
        "Scene (settled|NOT settled)",
    ]
    assert session.split_step(r'command "/rtx status" --expect "Loaded Chunks: \d+"') == [
        "command",
        "/rtx status",
        "--expect",
        r"Loaded Chunks: \d+",
    ]
    assert session.split_step("  # a comment") == []
    assert session.split_step("") == []
    assert session.split_step("key F3+S  # not a comment here") == ["key", "F3+S", "#", "not", "a", "comment", "here"]
    with pytest.raises(ValueError):
        session.split_step('command "/unclosed')


def test_the_driver_finds_the_client_once_and_again_only_when_it_is_gone(client, monkeypatch):
    native = Mock(spec=Win32)
    native.window_exists.return_value = True
    native.has_exited.return_value = False
    finds = []
    monkeypatch.setattr(session, "require_client", lambda native, game_dir: finds.append(game_dir) or client)
    driver = session.Driver(native)

    assert driver.client() is client
    assert driver.client() is client
    assert len(finds) == 1

    native.window_exists.return_value = False
    assert driver.client() is client
    assert len(finds) == 2
    driver.forget()
    native.window_exists.return_value = True
    driver.client()
    assert len(finds) == 3


@pytest.fixture
def batch(client, monkeypatch):
    """The command line wired to a fake game, for `session run`."""
    from rtx_tools import _diag_win32, cli

    game = FakeGame(client.log)
    game.native.window_exists.return_value = True
    monkeypatch.setattr(_diag_win32, "Win32", lambda: game.native)
    monkeypatch.setattr(cli.client, "active", lambda: None)
    monkeypatch.setattr(session, "require_client", lambda native, game_dir: client)
    return cli, game


def test_run_executes_the_steps_in_one_process_and_reports_each(batch, tmp_path, capsys):
    cli, game = batch
    steps = tmp_path / "steps.txt"
    lines = [
        "# hold a pose, then look",
        'command "/rtx dev camera hold" --expect "reply to /rtx dev camera hold"',
        "",
        "key F3+S",
        "sleep 0",
    ]
    steps.write_text("\n".join(lines) + "\n", encoding="utf-8")

    assert cli.main(["session", "run", str(steps)]) == 0

    out = capsys.readouterr().out
    assert '> command "/rtx dev camera hold" --expect "reply to /rtx dev camera hold"' in out
    assert "\nreply to /rtx dev camera hold\n" in out
    assert "[CHAT]" not in out
    assert "> key F3+S" in out
    assert "3 steps, 0 failed" in out
    assert [key for message, key, _ in game.messages if message == session.WM_KEYUP][-2:] == [ord("S"), 0x72]


def test_run_stops_at_the_first_failed_step_unless_told_to_keep_going(batch, tmp_path, capsys):
    cli, game = batch
    steps = tmp_path / "steps.txt"
    steps.write_text(
        'command "/first" --expect "never" --timeout 0 --no-retry\ncommand "/second" --expect "reply to /second"\n',
        encoding="utf-8",
    )

    assert cli.main(["session", "run", str(steps)]) == 1
    captured = capsys.readouterr()
    assert "FAILED (exit 1)" in captured.out
    assert "1 steps, 1 failed" in captured.out
    assert "/second" not in captured.out

    assert cli.main(["session", "run", str(steps), "--keep-going"]) == 1
    captured = capsys.readouterr()
    assert "reply to /second" in captured.out
    assert "2 steps, 1 failed" in captured.out


def test_run_rejects_a_line_that_is_not_a_step_before_touching_the_game(batch, tmp_path, capsys):
    cli, game = batch
    steps = tmp_path / "steps.txt"
    steps.write_text("launch --world x\n", encoding="utf-8")

    assert cli.main(["session", "run", str(steps)]) == 2
    assert "line 1 is not a session step" in capsys.readouterr().err
    assert game.messages == []


def test_a_screenshot_clears_chat_first_unless_told_to_keep_it(client):
    game = FakeGame(client.log)
    f2, f3, d = 0x71, 0x72, ord("D")
    shots = iter(["first.png", "second.png"])

    def post(hwnd: int, message: int, key: int, lparam: int) -> None:
        game.messages.append((message, key, lparam))
        if message == session.WM_KEYUP and key == f2:
            client.screenshots.mkdir(exist_ok=True)
            (client.screenshots / next(shots)).write_bytes(b"png")

    game.native.post_message.side_effect = post

    assert session.screenshot(game.native, client).name == "first.png"
    assert _keys_up(game) == [d, f3, f2]

    game.messages.clear()
    assert session.screenshot(game.native, client, clear_chat=False).name == "second.png"
    assert _keys_up(game) == [f2]


def test_the_settle_and_burst_steps_run_from_a_steps_file(batch, client, monkeypatch, capsys):
    from rtx_tools import burst

    cli, game = batch
    waited = []
    monkeypatch.setattr(burst, "wait_complete", lambda folder, timeout, frames: waited.append((folder.name, frames)))

    game.answer = "Scene settled: 60 quiet frames after 800 frames; image steady"
    assert cli.main(["session", "settle", "--geometry", "--timeout", "5"]) == 0
    assert game.sent == ["/rtx dev settle geometry 60 5"]
    assert "image steady" in capsys.readouterr().out

    game.answer = "Scene NOT settled after 5.0 s; image still darkening as a whole, by 0.0012 a second"
    assert cli.main(["session", "settle", "--timeout", "5"]) == 1
    captured = capsys.readouterr()
    assert "image still darkening" in captured.out
    assert "did not settle" in captured.err

    game.answer = "Burst capture 9: 4 frames to Screenshots/burst_9"
    assert cli.main(["session", "burst", "4", "--id", "9"]) == 0
    assert waited == [("burst_9", 4)]
    assert capsys.readouterr().out.rstrip().endswith(str(client.game_dir / "Screenshots" / "burst_9"))

    game.answer = "Burst capture did NOT start: this Remix runtime has no burst capture (GENERAL_FAILURE)"
    assert cli.main(["session", "burst"]) == 1
    captured = capsys.readouterr()
    assert "has no burst capture" in captured.out
    assert "did not start a burst" in captured.err


def test_a_command_a_shell_turned_into_a_path_is_refused_before_it_is_typed(batch, capsys):
    cli, game = batch

    assert cli.main(["session", "command", "C:/Program Files/Git/rtx dev option rtx.enablePSTR"]) == 2

    assert "the shell rewrote the command" in capsys.readouterr().err
    assert game.messages == []


def test_match_only_prints_the_one_line_asked_for_out_of_a_long_reply(batch, capsys):
    cli, game = batch
    game.answer = "RTX Status\n  Light Reach: 128 blocks\n  Active Lights: 3"

    assert cli.main(["session", "command", "/rtx status", "--expect", "Active Lights", "--match-only"]) == 0

    assert capsys.readouterr().out == "  Active Lights: 3\n"


def test_the_measure_step_prints_the_frame_times_and_the_gpu_memory(batch, machine, capsys):
    cli, game = batch

    game.native.is_foreground.return_value = False
    game.native.client_size.return_value = (1920, 1080)
    game.answer = "Measured 2.0 s: 640 frames, mean 3.12 ms (320 fps), longest 9.80 ms"
    assert cli.main(["session", "measure", "2"]) == 0
    assert game.sent == ["/rtx dev measure 2"]
    assert capsys.readouterr().out.splitlines() == [
        "Measured 2.0 s: 640 frames, mean 3.12 ms (320 fps), longest 9.80 ms",
        "Window: 1920x1080, NOT in the foreground",
        "GPU memory: 5120 MiB held by the game, 6656 MiB in use by all",
    ]

    game.answer = "Frames NOT measured: the Remix renderer is not initialized"
    assert cli.main(["session", "measure"]) == 1
    captured = capsys.readouterr()
    assert "GPU memory" not in captured.out
    assert "did not time any frames" in captured.err
