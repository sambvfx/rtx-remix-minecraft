# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Write a Minecraft save from nothing: a flat world that allows commands, for building a test scene.

Checking a change in a running game usually needs a scene made for it, and a scene needs a world whose content is
known. This writes one without the game: a `level.dat` for a flat, empty world in creative mode with commands
allowed, and a data pack with one function to build the scene in. The game generates the chunks on first load.

The world is made to hold still: the daylight cycle, weather, mob spawning, fire spread and random ticks are off,
and the time is noon.
"""

from __future__ import annotations

import gzip
import json
import shutil
import struct
from pathlib import Path

from . import loader_registry
from .benchmark import runner, util

# The data pack format each supported Minecraft data version reads.
PACK_FORMATS = {3955: 48}  # Minecraft 1.21.1

# Layers from the bottom of the world at y=-64. The top of the floor is y=63, so y=64 is the first air block.
LAYERS = (("minecraft:bedrock", 1), ("minecraft:stone", 126), ("minecraft:smooth_stone", 1))
FLOOR_Y = 64
SPAWN = (8, FLOOR_Y, 2)
SCENE_PACK = "scene"

STILL_SCENE_RULES = {
    "doDaylightCycle": "false",
    "doWeatherCycle": "false",
    "doMobSpawning": "false",
    "doFireTick": "false",
    "randomTickSpeed": "0",
    "mobGriefing": "false",
    "doImmediateRespawn": "true",
    "keepInventory": "true",
    "fallDamage": "false",
    "spawnRadius": "0",
}

BUILD_FUNCTION = f"""\
# Build the scene here. Run it once the player has joined: /function {SCENE_PACK}:build
# A load function runs before any player exists, so anything that needs the player belongs here.
#
# The floor's top is y={FLOOR_Y - 1}, so y={FLOOR_Y} is the first air block. The player spawns at
# {SPAWN[0] + 0.5} {SPAWN[1]} {SPAWN[2] + 0.5} looking toward positive Z.
#
# fill 0 {FLOOR_Y} 10 16 {FLOOR_Y + 6} 10 minecraft:stone_bricks
# setblock 8 {FLOOR_Y} 6 minecraft:lantern
"""


class Byte(int):
    """NBT byte."""


class Int(int):
    """NBT int."""


class Long(int):
    """NBT long."""


class Float(float):
    """NBT float."""


class Double(float):
    """NBT double."""


def _name(text: str) -> bytes:
    data = text.encode("utf-8")
    return struct.pack(">H", len(data)) + data


def _encode(value: object) -> tuple[int, bytes]:
    """A value's NBT tag id and payload. A plain int or float has no tag: the level names each number's width."""
    if isinstance(value, Byte):
        return 1, struct.pack(">b", int(value))
    if isinstance(value, Int):
        return 3, struct.pack(">i", int(value))
    if isinstance(value, Long):
        return 4, struct.pack(">q", int(value))
    if isinstance(value, Float):
        return 5, struct.pack(">f", float(value))
    if isinstance(value, Double):
        return 6, struct.pack(">d", float(value))
    if isinstance(value, str):
        return 8, _name(value)
    if isinstance(value, list):
        items = [_encode(item) for item in value]
        element = items[0][0] if items else 0
        return 9, struct.pack(">bi", element, len(items)) + b"".join(payload for _, payload in items)
    if isinstance(value, dict):
        body = b""
        for key, item in value.items():
            tag, payload = _encode(item)
            body += bytes([tag]) + _name(str(key)) + payload
        return 10, body + b"\x00"
    raise TypeError(f"no NBT tag for {type(value).__name__}")


def encode_nbt(root: dict) -> bytes:
    """An unnamed root compound, as Minecraft stores `level.dat` before compression."""
    return b"\x0a" + _name("") + _encode(root)[1]


def flat_level(name: str, data_version: int, minecraft_version: str, data_packs: list[str]) -> dict:
    """The `level.dat` content of a flat world. The Nether and the End are the game's own, which keeps the world
    one the game opens without asking about experimental settings."""
    overworld = {
        "type": "minecraft:overworld",
        "generator": {
            "type": "minecraft:flat",
            "settings": {
                "biome": "minecraft:plains",
                "features": Byte(0),
                "lakes": Byte(0),
                "layers": [{"block": block, "height": Int(height)} for block, height in LAYERS],
                "structure_overrides": [],
            },
        },
    }
    nether = {
        "type": "minecraft:the_nether",
        "generator": {
            "type": "minecraft:noise",
            "settings": "minecraft:nether",
            "biome_source": {"type": "minecraft:multi_noise", "preset": "minecraft:nether"},
        },
    }
    end = {
        "type": "minecraft:the_end",
        "generator": {
            "type": "minecraft:noise",
            "settings": "minecraft:end",
            "biome_source": {"type": "minecraft:the_end"},
        },
    }
    return {
        "Data": {
            "DataVersion": Int(data_version),
            "version": Int(19133),
            "Version": {"Id": Int(data_version), "Name": minecraft_version, "Series": "main", "Snapshot": Byte(0)},
            "LevelName": name,
            "initialized": Byte(1),
            "GameType": Int(1),
            "allowCommands": Byte(1),
            "hardcore": Byte(0),
            "Difficulty": Byte(0),
            "DifficultyLocked": Byte(0),
            "SpawnX": Int(SPAWN[0]),
            "SpawnY": Int(SPAWN[1]),
            "SpawnZ": Int(SPAWN[2]),
            "SpawnAngle": Float(0.0),
            "Time": Long(0),
            "DayTime": Long(6000),
            "raining": Byte(0),
            "thundering": Byte(0),
            "rainTime": Int(10_000_000),
            "thunderTime": Int(10_000_000),
            "clearWeatherTime": Int(10_000_000),
            "GameRules": dict(STILL_SCENE_RULES),
            "DataPacks": {"Enabled": ["vanilla", *[f"file/{pack}" for pack in data_packs]], "Disabled": []},
            "WorldGenSettings": {
                "seed": Long(1),
                "generate_features": Byte(0),
                "bonus_chest": Byte(0),
                "dimensions": {
                    "minecraft:overworld": overworld,
                    "minecraft:the_nether": nether,
                    "minecraft:the_end": end,
                },
            },
            "DragonFight": {"NeedsStateScanning": Byte(1), "DragonKilled": Byte(0), "PreviouslyKilled": Byte(0)},
            "CustomBossEvents": {},
            "ScheduledEvents": [],
            "WanderingTraderSpawnChance": Int(25),
            "WanderingTraderSpawnDelay": Int(24000),
            "BorderCenterX": Double(0.0),
            "BorderCenterZ": Double(0.0),
            "BorderSize": Double(59999968.0),
            "BorderSizeLerpTarget": Double(59999968.0),
            "BorderSizeLerpTime": Long(0),
            "BorderSafeZone": Double(5.0),
            "BorderDamagePerBlock": Double(0.2),
            "BorderWarningBlocks": Double(5.0),
            "BorderWarningTime": Double(15.0),
        }
    }


def write_flat_save(save: Path, name: str, data_version: int, minecraft_version: str) -> None:
    """Writes `level.dat` and the scene data pack into an empty `save` directory."""
    if data_version not in PACK_FORMATS:
        known = ", ".join(str(version) for version in sorted(PACK_FORMATS))
        raise RuntimeError(
            f"world new does not know the data pack format for Minecraft {minecraft_version} "
            f"(data version {data_version}); it knows data versions {known}. Add it to scratch_world.PACK_FORMATS."
        )
    functions = save / "datapacks" / SCENE_PACK / "data" / SCENE_PACK / "function"
    functions.mkdir(parents=True)
    pack = {"pack": {"pack_format": PACK_FORMATS[data_version], "description": f"Scene for {name}"}}
    (save / "datapacks" / SCENE_PACK / "pack.mcmeta").write_text(json.dumps(pack, indent=2) + "\n", encoding="utf-8")
    (functions / "build.mcfunction").write_text(BUILD_FUNCTION, encoding="utf-8", newline="\n")
    level = flat_level(name, data_version, minecraft_version, [SCENE_PACK])
    with gzip.open(save / "level.dat", "wb") as stream:
        stream.write(encode_nbt(level))


def create(name: str, *, replace: bool = False) -> Path:
    """Creates the fixture `tools/assets/worlds/<name>/` holding a flat world for the selected Minecraft version."""
    world_name = runner.normalize_benchmark_name(name, "world")
    registry = loader_registry.load_registry()
    target_dir = runner.benchmark_worlds_dir() / world_name
    save = target_dir / runner.WORLD_DIR_NAME
    if save.exists():
        if not replace:
            raise RuntimeError(f"world '{world_name}' already exists; pass --replace to write it again")
        util.ensure_inside(save, runner.benchmark_worlds_dir())
        shutil.rmtree(save)
    save.mkdir(parents=True)
    write_flat_save(save, world_name, registry.minecraft_data_version, registry.minecraft_version)
    (target_dir / runner.CAMERAS_DIR_NAME).mkdir(exist_ok=True)
    return target_dir
