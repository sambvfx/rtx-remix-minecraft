# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Prepare a game directory for a client the tools did not start.

`rtx.bat launch` stages a world and writes the options a scripted session needs into the game directory of the
client it starts. A client started some other way, such as a loader's development client run from the checkout,
gets neither, and three defaults then stop a session before it begins: the first-run accessibility screen sits
in front of a quick-play world, an unfocused window opens the pause menu, and the old copy of a save keeps
whatever the last session built. The rest make sessions differ from each other and from the desk they run on: a
new game directory opens a window of the game's default size and plays its music, the view follows whatever the
last person to use the directory chose, replies come in that person's language, and an unfocused window draws ten
frames a second. `stage_world` puts the fixture's world in place and sets those options, taking the view from the
tools configuration as `rtx.bat launch` does, and leaves every other option as it was. It starts nothing.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from . import loader_registry
from .benchmark import runner, util

# The window a staged game directory opens. Small enough that a burst stays cheap and that an image is read at
# full size rather than scaled down.
SESSION_WINDOW = (1280, 720)

# What a scripted session needs, and why each default gets in the way.
SESSION_OPTIONS = {
    "pauseOnLostFocus": "false",  # an unfocused window would open the pause menu, which swallows chat
    "onboardAccessibility": "false",  # the first-run screen would sit in front of a quick-play world
    "tutorialStep": "none",  # the movement tutorial draws over the view
    "skipMultiplayerWarning": "true",
    # A session runs in the background of a desk someone is using, and nothing it checks is heard.
    "soundCategory_master": "0.0",
    # One window size for every loader and every game directory, so that two sessions' pictures and frame times
    # compare. The game reads these ahead of the size its launcher asked for; Forge and NeoForge open the window
    # before the game does, and write_loader_window sizes theirs.
    "overrideWidth": str(SESSION_WINDOW[0]),
    "overrideHeight": str(SESSION_WINDOW[1]),
    "fullscreen": "false",
    # A steps file matches the game's replies by their English text.
    "lang": "en_us",
    # The title screen would ask the Realms service whether there is news.
    "realmsNotifications": "false",
    # What is drawn, beyond what the tools configuration names (runner.picture_option_values). Each is the game's
    # own default except view bobbing and the field-of-view effects, which move the view with the player's speed,
    # and the interface scale, which the game would otherwise pick from the window size.
    "bobView": "false",
    "fovEffectScale": "0.0",
    "guiScale": "2",
    "gamma": "0.5",
    "particles": "0",
    "renderClouds": '"true"',
    "ao": "true",
    "entityDistanceScaling": "1.0",
    "mipmapLevels": "4",
    "biomeBlendRadius": "2",
}

# The mod's own settings a session needs, beside the ones the tools configuration pins (render.modSettings). The
# mod draws an unfocused window at ten frames a second, and a session's window is rarely the focused one; this is
# the value its Unlimited choice stores.
SESSION_MOD_SETTINGS = {"framerate.unfocused": 260}


def write_session_options(game_dir: Path, data_version: int, picture: dict[str, str] | None = None) -> Path:
    """Sets SESSION_OPTIONS and the `picture` options in the game directory's options.txt and keeps every other line.

    A new file starts with the data version: without it the game treats the file as one from an old release, runs
    its options through every upgrade step, and can reject current key names.
    """
    path = game_dir / "options.txt"
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines() if path.exists() else []
    if not any(line.startswith("version:") for line in lines):
        lines.insert(0, f"version:{data_version}")
    remaining = {**SESSION_OPTIONS, **(picture or {})}
    for index, line in enumerate(lines):
        key = line.split(":", 1)[0]
        if key in remaining:
            lines[index] = f"{key}:{remaining.pop(key)}"
    lines += [f"{key}:{value}" for key, value in remaining.items()]
    game_dir.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def write_loader_window(game_dir: Path) -> Path:
    """Sets SESSION_WINDOW in the file Forge and NeoForge size their window from, keeping every other line.

    Those loaders open the game's window themselves, before the game reads its options, and the game keeps it: a
    new game directory opens at 854x480 whatever options.txt asks for. Each fills in the keys a short file lacks.
    Fabric does not read the file.
    """
    path = game_dir / "config" / "fml.toml"
    wanted = {
        "earlyWindowWidth": str(SESSION_WINDOW[0]),
        "earlyWindowHeight": str(SESSION_WINDOW[1]),
        "earlyWindowMaximized": "false",
    }
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines() if path.exists() else []
    for index, line in enumerate(lines):
        key = line.split("=", 1)[0].strip()
        if key in wanted:
            lines[index] = f"{key} = {wanted.pop(key)}"
    # Ahead of everything else, where a key belongs to no table.
    lines[:0] = [f"{key} = {value}" for key, value in wanted.items()]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def write_session_settings(game_dir: Path, config: dict) -> None:
    """Sets SESSION_MOD_SETTINGS and the configuration's pinned mod settings in the game directory's mod settings
    file, keeping every other setting in it."""
    pinned = {**((config.get("render") or {}).get("modSettings") or {}), **SESSION_MOD_SETTINGS}
    runner.write_rtx_settings({"render": {"modSettings": pinned}}, run_dir=game_dir)


def stage_world(world: str, game_dir: Path) -> Path:
    """Replaces `<game_dir>/saves/<world>` with the fixture's world and sets the session's options and mod settings.

    The save takes the fixture folder's name, which is also the name a quick-play launch is given.
    """
    name = runner.normalize_benchmark_name(world, "world")
    source = runner.benchmark_worlds_dir() / name / runner.WORLD_DIR_NAME
    if not runner.is_minecraft_world(source):
        known = ", ".join(sorted(path.name for path in runner.benchmark_worlds_dir().glob("*") if path.is_dir()))
        raise RuntimeError(
            f"no world fixture '{name}' under {runner.benchmark_worlds_dir()} (there: {known or 'none'})"
        )
    saves = game_dir / "saves"
    target = saves / name
    lock = target / "session.lock"
    if lock.exists():
        try:
            # The game locks this file while the world is loaded, and a locked file cannot be read.
            with lock.open("rb") as stream:
                stream.read(1)
        except OSError:
            raise RuntimeError(f"{target} is open in a running game; close it before staging the world") from None
    if target.exists():
        util.ensure_inside(target, saves)
        shutil.rmtree(target)
    saves.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, target)
    config = runner.load_config()
    write_session_options(
        game_dir, loader_registry.load_registry().minecraft_data_version, runner.picture_option_values(config)
    )
    write_session_settings(game_dir, config)
    write_loader_window(game_dir)
    return target
