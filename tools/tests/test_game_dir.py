# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0

import pytest

from rtx_tools import cli, game_dir, scratch_world
from rtx_tools.benchmark import util

pytestmark = pytest.mark.usefixtures("isolated_tools_config")


@pytest.fixture
def worlds(tmp_path, monkeypatch):
    monkeypatch.setattr(util, "ASSETS_DIR", tmp_path / "assets")
    monkeypatch.setattr(cli.client, "active", lambda: None)
    monkeypatch.setattr(cli.session, "find_client", lambda native: None)
    scratch_world.create("scratch")
    return tmp_path / "assets" / "worlds"


def _options(path):
    return dict(line.split(":", 1) for line in path.read_text(encoding="utf-8").splitlines())


def test_a_new_options_file_starts_with_the_data_version_and_the_session_options(tmp_path):
    path = game_dir.write_session_options(tmp_path / "run", 3955)

    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "version:3955"
    assert _options(path) == {"version": "3955", **game_dir.SESSION_OPTIONS}


def test_existing_options_keep_everything_but_the_session_options(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    (run / "options.txt").write_text(
        "version:3955\nfov:0.5\npauseOnLostFocus:true\nlang:en_gb\nonboardAccessibility:true\n", encoding="utf-8"
    )

    path = game_dir.write_session_options(run, 9999)

    options = _options(path)
    assert options["version"] == "3955" and options["fov"] == "0.5" and options["lang"] == "en_gb"
    assert options["pauseOnLostFocus"] == "false" and options["onboardAccessibility"] == "false"
    assert path.read_text(encoding="utf-8").count("pauseOnLostFocus") == 1


def test_staging_replaces_the_save_with_the_fixture_s_world(worlds, tmp_path):
    run = tmp_path / "run"
    stale = run / "saves" / "scratch" / "region"
    stale.mkdir(parents=True)
    (stale / "r.0.0.mca").write_bytes(b"what the last session built")

    save = game_dir.stage_world("scratch", run)

    assert save == run / "saves" / "scratch"
    assert (save / "level.dat").is_file()
    assert not (save / "region").exists()
    assert _options(run / "options.txt")["pauseOnLostFocus"] == "false"


def test_staging_an_unknown_world_names_the_ones_there_are(worlds, tmp_path):
    with pytest.raises(RuntimeError, match="no world fixture 'nowhere'.*scratch"):
        game_dir.stage_world("nowhere", tmp_path / "run")
    assert not (tmp_path / "run").exists()


def test_the_command_stages_and_says_what_to_start(worlds, tmp_path, capsys):
    assert cli.main(["world", "stage", "scratch", "--game-dir", str(tmp_path / "run")]) == 0

    out = capsys.readouterr().out
    assert str(tmp_path / "run" / "saves" / "scratch") in out
    assert "Quick-play world name: scratch" in out


def test_the_command_refuses_while_a_client_runs_from_that_directory(worlds, tmp_path, monkeypatch, capsys):
    run = tmp_path / "run"
    client = cli.session.Client(pid=4242, hwnd=7, title="Minecraft", game_dir=run)
    monkeypatch.setattr(cli.session, "find_client", lambda native: client)

    assert cli.main(["world", "stage", "scratch", "--game-dir", str(run)]) == 1

    assert "PID 4242" in capsys.readouterr().err
    assert not (run / "saves").exists()
