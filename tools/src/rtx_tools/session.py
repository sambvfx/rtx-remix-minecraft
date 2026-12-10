# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Drive a Minecraft client that is already running from this checkout.

Nothing here launches the game: `rtx.bat launch` does that. This module finds the checkout's running client by
its command line and window, sends it keys and chat commands as window messages, and reads what the game wrote
back. Posted messages take no focus and move no real mouse or keyboard, so a session can be driven while the
desktop is in use.

A chat command's reply is read from `logs/latest.log`, where Minecraft records every chat line and the mod logs
its own command results. A command sent while a screen is open can be swallowed, so `send_command` reports the
log lines that followed it and whether the expected one arrived, rather than assuming the input landed.

An unfocused game window renders at the mod's background frame rate (10 FPS by default), so anything counted in
frames takes longer while the desktop is in use. `status` reports whether the window is in the foreground, and
the other facts about the machine that change what a capture or a timing means: the size the game draws at, the
resource packs it loaded, the GPU memory it holds, and any other game client that shares the GPU.
"""

from __future__ import annotations

import re
import shlex
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import gpu_memory
from ._diag_win32 import Win32
from .benchmark import runner, util

GLFW_WINDOW_CLASS = "GLFW30"
JOINED = re.compile(r"joined the game")
# A client that joins someone else's server logs no join line of its own: the server announces a player to the
# ones already there. It does log the connection, and then the advancements a server sends a player on arrival.
_CONNECTING = re.compile(r"Connecting to \S+, \d+")
_ADVANCEMENTS = re.compile(r"Loaded \d+ advancements")
# How the runtime's log names the graphics preset it chose for the GPU, and how the mod's log names one a launch
# asked for instead.
_AUTOMATIC_PRESET = re.compile(r"setting default graphics settings to (\w+)")
_LAUNCH_PRESET = re.compile(r"Remix graphics preset '([^']+)' applied for this session")
# What the integrated server logs when the pause menu opens in a single-player world.
PAUSED = re.compile(r"Saving and pausing game")
# A line only a chat command leaves: its reply in chat, or the server's record of an operator command, which ends
# the line as [<player>: <what it did>]. The game logs plenty else on its own, so other lines prove nothing.
LANDED = re.compile(r"\[CHAT\]|\[[^\[\]:]+: [^\[\]]*\]\s*$", re.MULTILINE)
# A command that always answers in chat and changes nothing.
READY_PROBE = "/rtx camera"
# How a log line starts: the time, then the thread and the level.
# The mod's replies to /rtx dev settle, /rtx dev measure and /rtx dev capture burst.
SETTLE_REPLY = re.compile(r"Scene (NOT )?settled")
MEASURE_REPLY = re.compile(r"Measured [\d.]+ s|Frames NOT measured")
DEFAULT_MEASURE_SECONDS = 10
BURST_STARTED = re.compile(r"Burst capture (\d+): (\d+) frames")
_BURST_REPLY = re.compile(BURST_STARTED.pattern + "|Burst capture did NOT start")
DEFAULT_BURST_FRAMES = 8  # what the game captures when no count is given
_LOG_PREFIX = re.compile(r"^\[(?:\w+ )?\d\d:\d\d:\d\d(?:\.\d+)?\] \[[^\]]*/([A-Z]+)\]")
_CHAT = "[CHAT] "
_OPERATOR_RECORD = re.compile(r"\[[^\[\]:]+: [^\[\]]*\]\s*$")

WM_CLOSE = 0x0010
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_CHAR = 0x0102

_NAMED_KEYS = {
    "ENTER": 0x0D,
    "RETURN": 0x0D,
    "ESC": 0x1B,
    "ESCAPE": 0x1B,
    "TAB": 0x09,
    "SPACE": 0x20,
    "SHIFT": 0x10,
    "CTRL": 0x11,
    "ALT": 0x12,
    "LEFT": 0x25,
    "UP": 0x26,
    "RIGHT": 0x27,
    "DOWN": 0x28,
    "SLASH": 0xBF,
}
# What the game logs each time it loads its resources, at startup and on every reload: the packs, lowest first.
_RESOURCE_RELOAD = re.compile(r"Reloading ResourceManager: (.*)$", re.MULTILINE)
_FILE_PACK = "file/"
_GAME_DIR_ARGUMENT = re.compile(r'--gameDir[= ]+(?:"([^"]+)"|(\S+))')
_WORLD_ARGUMENT = re.compile(r'--quickPlaySingleplayer[= ]+(?:"([^"]+)"|(\S+))')


class SessionError(RuntimeError):
    """The running client could not be found or did not do what was asked in time."""


@dataclass(frozen=True)
class Client:
    pid: int
    hwnd: int
    title: str
    game_dir: Path
    # The save the game was started straight into, when it was; a world opened from the menu is not known.
    world: str | None = None

    @property
    def log(self) -> Path:
        return self.game_dir / "logs" / "latest.log"

    @property
    def screenshots(self) -> Path:
        return self.game_dir / "screenshots"


def parse_key(name: str) -> int:
    """The virtual-key code for a key name: a letter, a digit, F1 to F24, or a name such as ESC or ENTER."""
    key = name.strip().upper()
    if len(key) == 1 and (key.isalpha() or key.isdigit()):
        return ord(key)
    if re.fullmatch(r"F([1-9]|1[0-9]|2[0-4])", key):
        return 0x70 + int(key[1:]) - 1
    if key in _NAMED_KEYS:
        return _NAMED_KEYS[key]
    raise SessionError(f"Unknown key '{name}'. Use a letter, a digit, F1 to F24, or one of {sorted(_NAMED_KEYS)}.")


def parse_chord(text: str) -> list[int]:
    """`F3+T` is F3 held while T is tapped; a single name is one tap."""
    return [parse_key(part) for part in text.split("+")]


def game_dir_from_command_line(command_line: str, project_dir: Path, fallback: Path) -> Path:
    """Where a client keeps its logs and screenshots, from how it was started.

    A launcher passes an absolute `--gameDir`. A client that Gradle started from the checkout passes none, or one
    relative to its working directory, and that directory is the checkout's `run` folder.
    """
    match = _GAME_DIR_ARGUMENT.search(command_line)
    if match:
        candidate = Path(match.group(1) or match.group(2))
        if candidate.is_absolute():
            return candidate
    if runner.find_checkout_java_processes([(0, command_line)], project_dir=project_dir):
        return project_dir / "run"
    return fallback


def find_client(native: Win32, game_dir: Path | None = None) -> Client | None:
    """The checkout's running client: a Java process started from it that owns a visible game window."""
    owned = dict(runner.find_checkout_java_processes(runner.java_process_command_lines(), game_dir=util.RUN_DIR))
    for window in native.visible_windows():
        if window.pid in owned and native.window_class(window.hwnd) == GLFW_WINDOW_CLASS:
            resolved = game_dir or game_dir_from_command_line(owned[window.pid], util.PROJECT_DIR, util.RUN_DIR)
            world = _WORLD_ARGUMENT.search(owned[window.pid])
            return Client(window.pid, window.hwnd, window.title, resolved, world and (world.group(1) or world.group(2)))
    return None


def require_client(native: Win32, game_dir: Path | None = None) -> Client:
    client = find_client(native, game_dir)
    if client is None:
        raise SessionError(
            "No running Minecraft client from this checkout was found. Start one with tools\\rtx.bat launch."
        )
    return client


class Driver:
    """Finds the checkout's client once and keeps it for the steps that follow.

    Finding the client asks Windows for every Java command line, which takes longer than most steps do.
    """

    def __init__(self, native: Win32, game_dir: Path | None = None) -> None:
        self._native = native
        self._game_dir = game_dir
        self._client: Client | None = None

    def client(self) -> Client:
        known = self._client
        if known is None or not self._native.window_exists(known.hwnd) or self._native.has_exited(known.pid):
            self._client = known = require_client(self._native, self._game_dir)
        return known

    def wait_joined(self, timeout: float) -> Client:
        self._client = wait_joined(self._native, timeout, self._game_dir)
        return self._client

    def forget(self) -> None:
        self._client = None


def split_step(line: str) -> list[str]:
    """One line of a steps file as words, or an empty list for a blank line or a # comment.

    Quotes group words as in a shell. A backslash is an ordinary character, so a regular expression is written
    as it would be in Python, without doubling.
    """
    stripped = line.strip()
    if not stripped or stripped.startswith("#"):
        return []
    lexer = shlex.shlex(stripped, posix=True)
    lexer.whitespace_split = True
    lexer.escape = ""
    lexer.commenters = ""
    return list(lexer)


def replies(lines: list[str]) -> list[str]:
    """What a command answered, out of everything the game logged after it.

    The game logs on its own all the time, and a performance report alone is ninety lines, so the answer to a
    command is easy to lose. Kept are chat lines, as the text that appeared in chat; the server's records of
    operator commands; and warnings and errors, whole, since a command that failed often says so only there.
    A line with no log prefix continues the one before it, as the rest of a multi-line reply or a stack trace.
    """
    kept: list[str] = []
    keeping = False
    for line in lines:
        prefix = _LOG_PREFIX.match(line)
        chat = line.find(_CHAT)
        if chat >= 0:
            kept.append(line[chat + len(_CHAT) :])
            keeping = True
        elif prefix is None:
            if keeping:
                kept.append(line)
        elif record := _OPERATOR_RECORD.search(line):
            kept.append(record.group(0).strip())
            keeping = True
        else:
            keeping = prefix.group(1) in ("WARN", "ERROR", "FATAL")
            if keeping:
                kept.append(line)
    return kept


def read_log(client: Client, start: int = 0) -> str:
    try:
        with client.log.open("rb") as stream:
            stream.seek(start)
            return stream.read().decode("utf-8", "replace")
    except OSError:
        return ""


def log_size(client: Client) -> int:
    try:
        return client.log.stat().st_size
    except OSError:
        return 0


def wait_for_log(
    native: Win32,
    client: Client,
    pattern: re.Pattern[str],
    timeout: float,
    start: int = 0,
    sleep: Callable[[float], None] = time.sleep,
) -> str | None:
    """The first log line after `start` that matches, or None when the time runs out or the game exits."""
    deadline = time.monotonic() + timeout
    while True:
        for line in read_log(client, start).splitlines():
            if pattern.search(line):
                return line.strip()
        if time.monotonic() >= deadline or native.has_exited(client.pid):
            return None
        sleep(0.05)


def joined_line(log: str) -> str | None:
    """The first log line that shows the player in a world, or None.

    In a single-player world that is the integrated server's join line. On someone else's server it is the
    advancements the client loads after connecting, since the client's own join is announced only to the others.
    """
    connecting = False
    for line in log.splitlines():
        if JOINED.search(line):
            return line.strip()
        if _CONNECTING.search(line):
            connecting = True
        elif connecting and _ADVANCEMENTS.search(line):
            return line.strip()
    return None


def wait_for_join(native: Win32, client: Client, timeout: float) -> str | None:
    """The line that shows the player in a world, or None when the time runs out or the game exits."""
    deadline = time.monotonic() + timeout
    while True:
        line = joined_line(read_log(client))
        if line is not None or time.monotonic() >= deadline or native.has_exited(client.pid):
            return line
        time.sleep(0.05)


def wait_joined(native: Win32, timeout: float, game_dir: Path | None = None, answer_wait: float = 2.0) -> Client:
    """Waits for the checkout's client to show its window, for the player to join a world, and for the game
    to answer a command.

    The log is only read once the window exists: until the new game starts, `latest.log` still holds the
    previous run and its join line. The world-loading screen can stay up for some seconds after that line and
    swallows chat, so a harmless command is typed until one is answered.
    """
    deadline = time.monotonic() + timeout
    client = find_client(native, game_dir)
    while client is None:
        if time.monotonic() >= deadline:
            raise SessionError(f"No client window from this checkout appeared within {timeout:.0f} s.")
        time.sleep(1.0)
        client = find_client(native, game_dir)
    if wait_for_join(native, client, max(1.0, deadline - time.monotonic())) is None:
        raise SessionError(f"The client (PID {client.pid}) did not join a world within {timeout:.0f} s.")
    while True:
        typed_at = log_size(client)
        _type_chat(native, client, READY_PROBE)
        if wait_for_log(native, client, LANDED, answer_wait, typed_at) is not None:
            return client
        if time.monotonic() >= deadline or native.has_exited(client.pid):
            raise SessionError(
                f"The client (PID {client.pid}) joined a world but did not answer a command within {timeout:.0f} s; "
                "a screen may be open over the game."
            )


def press(native: Win32, client: Client, chord: list[int], hold: float = 0.06) -> None:
    """Holds every key but the last, taps the last, then releases in reverse order."""

    def post(message: int, key: int) -> None:
        lparam = 1 | (native.scan_code(key) << 16) | (0xC0000000 if message == WM_KEYUP else 0)
        native.post_message(client.hwnd, message, key, lparam)

    for key in chord[:-1]:
        post(WM_KEYDOWN, key)
        time.sleep(0.1)
    post(WM_KEYDOWN, chord[-1])
    time.sleep(hold)
    post(WM_KEYUP, chord[-1])
    for key in reversed(chord[:-1]):
        time.sleep(0.05)
        post(WM_KEYUP, key)


def _type_chat(native: Win32, client: Client, text: str) -> None:
    # T opens chat without posting a character, so no stray letter precedes the command.
    press(native, client, [parse_key("T")])
    time.sleep(0.35)
    for character in text:
        native.post_message(client.hwnd, WM_CHAR, ord(character), 1)
        time.sleep(0.008)
    time.sleep(0.15)
    press(native, client, [parse_key("ENTER")])


@dataclass(frozen=True)
class CommandResult:
    matched: str | None
    lines: list[str]

    @property
    def ok(self) -> bool:
        return self.matched is not None


def send_command(
    native: Win32,
    client: Client,
    command: str,
    expect: re.Pattern[str] | None = None,
    timeout: float = 15.0,
    settle: float = 1.5,
    tries: int = 2,
) -> CommandResult:
    """Types a chat command and reads what the game logged after it.

    With `expect`, waits for a matching log line. Without it, returns the lines logged in the `settle` seconds
    after the command, and `matched` is the last of them or None when the game logged nothing.

    A command that leaves no reply at all was probably typed into an open screen, which swallows it. With
    `tries` above one, Escape is pressed to close that screen and the command is typed again. Escape opens the
    pause menu when no screen was open, so if the game logs that it paused, the menu is closed again and nothing
    is retyped: the command had landed and simply did not log what was expected.
    """
    if len(command) > 256:
        raise SessionError("Minecraft chat accepts at most 256 characters.")
    start = log_size(client)
    matched = None
    for attempt in range(tries):
        typed_at = log_size(client)
        _type_chat(native, client, command)
        if expect is None:
            time.sleep(settle)
            break
        matched = wait_for_log(native, client, expect, timeout, start)
        if matched is not None or attempt + 1 == tries or LANDED.search(read_log(client, typed_at)):
            break
        escaped_at = log_size(client)
        press(native, client, [parse_key("ESC")])
        time.sleep(1.0)
        if PAUSED.search(read_log(client, escaped_at)):
            press(native, client, [parse_key("ESC")])
            time.sleep(0.5)
            break
    lines = [line.rstrip() for line in read_log(client, start).splitlines() if line.strip()]
    if expect is None:
        matched = lines[-1] if lines else None
    return CommandResult(matched, lines)


def settle(
    native: Win32, client: Client, quiet_frames: int = 60, timeout: int = 60, geometry: bool = False
) -> tuple[bool, list[str]]:
    """Runs `/rtx dev settle` and waits for its verdict: whether the scene settled, and what the game answered.

    The game's own wait ends after `timeout` seconds, so this one allows a little longer and never retypes.
    `geometry` waits for the terrain alone, not for the image to stop changing.
    """
    command = f"/rtx dev settle {'geometry ' if geometry else ''}{quiet_frames} {timeout}"
    result = send_command(native, client, command, SETTLE_REPLY, timeout=timeout + 15.0, tries=1)
    return result.ok and "NOT settled" not in (result.matched or ""), replies(result.lines)


def measure(native: Win32, client: Client, seconds: int = DEFAULT_MEASURE_SECONDS) -> tuple[bool, list[str]]:
    """Runs `/rtx dev measure` and waits for its result: whether frames were timed, and what the game answered.

    The game replies once the span has passed, so this waits a little longer than that and never retypes.
    """
    result = send_command(native, client, f"/rtx dev measure {seconds}", MEASURE_REPLY, timeout=seconds + 30.0, tries=1)
    return result.ok and "NOT measured" not in (result.matched or ""), replies(result.lines)


def describe_window(native: Win32, client: Client, was_foreground: bool) -> str:
    """One line with the size the game draws at and whether its window had the foreground for a measurement.

    Only Windows knows which window is in the foreground. The game counts its window as active whenever it is
    the active one of its own thread, which a window that opened behind another still is.
    """
    width, height = native.client_size(client.hwnd)
    is_foreground = native.is_foreground(client.hwnd)
    if was_foreground and is_foreground:
        where = "in the foreground"
    elif not was_foreground and not is_foreground:
        where = "NOT in the foreground"
    else:
        where = "in the foreground for only part of the measurement"
    return f"Window: {width}x{height}, {where}"


def describe_gpu_memory(pid: int) -> str:
    """One line with the dedicated GPU memory a process holds and what the whole machine has in use."""
    held = gpu_memory.mebibytes(gpu_memory.process_dedicated_bytes(pid))
    everyone = gpu_memory.mebibytes(gpu_memory.machine_dedicated_bytes())
    if held is None:
        return "GPU memory: no reading for the game"
    return f"GPU memory: {held} MiB held by the game" + ("" if everyone is None else f", {everyone} MiB in use by all")


def capture_burst(
    native: Win32,
    client: Client,
    frames: int | None = None,
    burst_id: int | None = None,
    timeout: float = 120.0,
    wait_complete: Callable[[Path, float, int], None] | None = None,
) -> tuple[Path | None, list[str]]:
    """Starts a burst capture and waits until its files are written: the burst's folder, and what the game said.

    The game answers when the burst starts and the runtime writes the images afterwards, so a burst read straight
    after the reply is incomplete. Without an id the game takes one from the clock; the reply names it either way.
    The folder is None when the game refused, for example an id it used last or a runtime without bursts.
    """
    words = ["/rtx dev capture burst"]
    if frames is not None or burst_id is not None:
        words.append(str(DEFAULT_BURST_FRAMES if frames is None else frames))
    if burst_id is not None:
        words.append(str(burst_id))
    result = send_command(native, client, " ".join(words), _BURST_REPLY, timeout=15.0)
    started = BURST_STARTED.search(result.matched or "")
    if started is None:
        return None, replies(result.lines)
    folder = client.game_dir / "Screenshots" / f"burst_{started.group(1)}"
    if wait_complete is None:
        from . import burst

        wait_complete = burst.wait_complete
    wait_complete(folder, timeout, int(started.group(2)))
    return folder, replies(result.lines)


def screenshot(native: Win32, client: Client, timeout: float = 20.0, clear_chat: bool = True) -> Path:
    """Presses F2 and returns the PNG Minecraft wrote.

    F2 saves Minecraft's own framebuffer. That is the path-traced image with the HUD, but not necessarily what
    the window presents: frame generation and the loading screen are composed later.

    Every command's reply stays in chat for ten seconds and would be in the picture, so chat is cleared first
    with F3+D, and the game is given a few frames to draw without it: F2 saves the frame already rendered.
    """
    if clear_chat:
        press(native, client, parse_chord("F3+D"))
        time.sleep(0.4)
    before = set(client.screenshots.glob("*.png")) if client.screenshots.exists() else set()
    press(native, client, [parse_key("F2")])
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        new = set(client.screenshots.glob("*.png")) - before if client.screenshots.exists() else set()
        if new:
            path = max(new, key=lambda candidate: candidate.stat().st_mtime)
            # The PNG is encoded on a worker; wait until its size holds still.
            size = -1
            while size != path.stat().st_size:
                size = path.stat().st_size
                time.sleep(0.3)
            return path
        time.sleep(0.2)
    raise SessionError(f"No screenshot appeared in {client.screenshots} within {timeout:.0f} s.")


def close(native: Win32, client: Client, timeout: float = 120.0) -> bool:
    """Asks the window to close, as its close button does, and waits for the game to exit."""
    native.post_message(client.hwnd, WM_CLOSE, 0, 0)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if native.has_exited(client.pid):
            return True
        time.sleep(0.5)
    return False


def resource_packs(log: str) -> list[str] | None:
    """The packs from the resource-pack folder that the game last loaded, lowest first; None before any load.

    The game also lists its own resources and one pack per mod, which are the same on every launch of a build.
    What differs between two sessions is what the player enabled, and that is what a capture depends on.
    """
    reloads = _RESOURCE_RELOAD.findall(log)
    if not reloads:
        return None
    names = [name.strip() for name in reloads[-1].split(",")]
    return [name[len(_FILE_PACK) :] for name in names if name.startswith(_FILE_PACK)]


def other_clients(
    native: Win32,
    client: Client,
    command_lines: Callable[[], list[tuple[int, str]]] = runner.java_process_command_lines,
) -> list[dict]:
    """Game windows that belong to other Java processes, from any checkout or launcher.

    A second client shares the GPU, so frame times and GPU memory read while one is up describe both.
    """
    windows = [
        window
        for window in native.visible_windows()
        if window.pid != client.pid and native.window_class(window.hwnd) == GLFW_WINDOW_CLASS
    ]
    windows = [window for window in windows if (found := native.process(window.pid)) is not None and found.is_java]
    if not windows:
        return []
    lines = dict(command_lines())
    others = []
    for window in windows:
        game_dir = _GAME_DIR_ARGUMENT.search(lines.get(window.pid, ""))
        others.append(
            {
                "pid": window.pid,
                "title": window.title,
                "gameDir": game_dir and (game_dir.group(1) or game_dir.group(2)),
            }
        )
    return others


def graphics_preset_at_start(client: Client, log: str) -> str | None:
    """The graphics preset the game started with, as the logs name it, or None when neither log says.

    The runtime picks one for the GPU unless a launch names one, so two machines can draw the same scene at
    different quality. A preset chosen later in the settings screen is not logged; `/rtx dev option
    rtx.graphicsPreset` reads the current one.
    """
    if asked := _LAUNCH_PRESET.search(log):
        return f"{asked.group(1)} (named at launch)"
    try:
        runtime_log = (client.game_dir / "rtx-remix" / "logs" / "remix-dxvk.log").read_text("utf-8", "replace")
    except OSError:
        return None
    chosen = _AUTOMATIC_PRESET.search(runtime_log)
    return f"{chosen.group(1)} (chosen for the GPU)" if chosen else None


def status(native: Win32, client: Client) -> dict:
    log = read_log(client)
    return {
        "pid": client.pid,
        "window": client.hwnd,
        "title": client.title,
        "gameDir": str(client.game_dir),
        "world": client.world,
        "log": str(client.log),
        "joined": joined_line(log) is not None,
        "foreground": native.is_foreground(client.hwnd),
        "responding": native.responding(client.hwnd),
        "windowSize": list(native.client_size(client.hwnd)),
        "graphicsPresetAtStart": graphics_preset_at_start(client, log),
        "resourcePacks": resource_packs(log),
        "gpuMemoryMiB": gpu_memory.mebibytes(gpu_memory.process_dedicated_bytes(client.pid)),
        "gpuMemoryAllProcessesMiB": gpu_memory.mebibytes(gpu_memory.machine_dedicated_bytes()),
        "otherClients": other_clients(native, client),
    }
