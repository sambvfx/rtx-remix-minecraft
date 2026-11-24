# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Prepare a game directory for a client the tools did not start.

`rtx.bat launch` stages a world and writes the options a scripted session needs into the game directory of the
client it starts. A client started some other way, such as a loader's development client run from the checkout,
gets neither, and three defaults then stop a session before it begins: the first-run accessibility screen sits
in front of a quick-play world, an unfocused window opens the pause menu, and the old copy of a save keeps
whatever the last session built. `stage_world` puts the fixture's world in place and sets those options, leaving
every other option as it was. It starts nothing.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from . import loader_registry
from .benchmark import runner, util

# What a scripted session needs, and why each default gets in the way.
SESSION_OPTIONS = {
    "pauseOnLostFocus": "false",  # an unfocused window would open the pause menu, which swallows chat
    "onboardAccessibility": "false",  # the first-run screen would sit in front of a quick-play world
    "tutorialStep": "none",  # the movement tutorial draws over the view
    "skipMultiplayerWarning": "true",
}


def write_session_options(game_dir: Path, data_version: int) -> Path:
    """Sets SESSION_OPTIONS in the game directory's options.txt and keeps every other line.

    A new file starts with the data version: without it the game treats the file as one from an old release, runs
    its options through every upgrade step, and can reject current key names.
    """
    path = game_dir / "options.txt"
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines() if path.exists() else []
    if not any(line.startswith("version:") for line in lines):
        lines.insert(0, f"version:{data_version}")
    remaining = dict(SESSION_OPTIONS)
    for index, line in enumerate(lines):
        key = line.split(":", 1)[0]
        if key in remaining:
            lines[index] = f"{key}:{remaining.pop(key)}"
    lines += [f"{key}:{value}" for key, value in remaining.items()]
    game_dir.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def stage_world(world: str, game_dir: Path) -> Path:
    """Replaces `<game_dir>/saves/<world>` with the fixture's world and sets the session options.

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
    write_session_options(game_dir, loader_registry.load_registry().minecraft_data_version)
    return target
