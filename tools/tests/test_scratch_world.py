# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0

import gzip
import json
import struct

import pytest

from rtx_tools import cli, scratch_world
from rtx_tools.benchmark import runner, util

pytestmark = pytest.mark.usefixtures("isolated_tools_config")


def decode_nbt(data: bytes):
    """A reader written apart from the encoder under test: the root compound of gzip-free NBT bytes."""
    position = 0

    def take(fmt: str):
        nonlocal position
        (value,) = struct.unpack_from(fmt, data, position)
        position += struct.calcsize(fmt)
        return value

    def text() -> str:
        nonlocal position
        length = take(">H")
        value = data[position : position + length].decode("utf-8")
        position += length
        return value

    def payload(tag: int):
        if tag == 1:
            return take(">b")
        if tag == 3:
            return take(">i")
        if tag == 4:
            return take(">q")
        if tag == 5:
            return take(">f")
        if tag == 6:
            return take(">d")
        if tag == 8:
            return text()
        if tag == 9:
            element, count = take(">b"), take(">i")
            return [payload(element) for _ in range(count)]
        if tag == 10:
            compound = {}
            while (child := take(">b")) != 0:
                key = text()
                compound[key] = payload(child)
            return compound
        raise AssertionError(f"unexpected tag {tag}")

    assert take(">b") == 10 and text() == ""
    root = payload(10)
    assert position == len(data), "trailing bytes after the root compound"
    return root


@pytest.fixture
def worlds(tmp_path, monkeypatch):
    monkeypatch.setattr(util, "ASSETS_DIR", tmp_path / "assets")
    monkeypatch.setattr(cli.client, "active", lambda: None)
    return tmp_path / "assets" / "worlds"


def test_the_encoder_writes_every_tag_a_level_needs():
    root = {
        "byte": scratch_world.Byte(-1),
        "int": scratch_world.Int(3955),
        "long": scratch_world.Long(2**40),
        "float": scratch_world.Float(0.5),
        "double": scratch_world.Double(59999968.0),
        "text": "minecraft:flat",
        "empty": [],
        "names": ["vanilla", "file/scene"],
        "nested": {"layers": [{"height": scratch_world.Int(126)}], "none": {}},
    }

    assert decode_nbt(scratch_world.encode_nbt(root)) == root
    with pytest.raises(TypeError, match="no NBT tag for int"):
        scratch_world.encode_nbt({"plain": 1})


def test_new_writes_a_flat_world_that_allows_commands_and_holds_still(worlds):
    target = scratch_world.create("scratch")

    save = target / "world"
    data = decode_nbt(gzip.decompress((save / "level.dat").read_bytes()))["Data"]
    assert (data["DataVersion"], data["Version"]["Name"]) == (3955, "1.21.1")
    assert (data["GameType"], data["allowCommands"], data["Difficulty"]) == (1, 1, 0)
    assert (data["SpawnX"], data["SpawnY"], data["SpawnZ"], data["DayTime"]) == (8, 64, 2, 6000)
    assert data["GameRules"]["doDaylightCycle"] == "false" and data["GameRules"]["doMobSpawning"] == "false"
    assert data["DataPacks"]["Enabled"] == ["vanilla", "file/scene"]
    dimensions = data["WorldGenSettings"]["dimensions"]
    # The game asks about experimental settings unless all three dimensions are there.
    assert set(dimensions) == {"minecraft:overworld", "minecraft:the_nether", "minecraft:the_end"}
    settings = dimensions["minecraft:overworld"]["generator"]["settings"]
    assert dimensions["minecraft:overworld"]["generator"]["type"] == "minecraft:flat"
    # Layers start at y=-64, so the floor's top block is y=63 and the spawn stands on it.
    assert sum(layer["height"] for layer in settings["layers"]) - 64 == data["SpawnY"]
    assert settings["layers"][-1]["block"] == "minecraft:smooth_stone"

    pack = json.loads((save / "datapacks" / "scene" / "pack.mcmeta").read_text(encoding="utf-8"))
    assert pack["pack"]["pack_format"] == 48
    build = save / "datapacks" / "scene" / "data" / "scene" / "function" / "build.mcfunction"
    lines = build.read_text(encoding="utf-8").splitlines()
    assert lines and all(line.startswith("#") for line in lines), "the starter function must do nothing until edited"
    assert (target / "cameras").is_dir()
    assert runner.is_minecraft_world(save)


def test_new_refuses_to_write_over_a_world_unless_told_to(worlds):
    target = scratch_world.create("scratch")
    marker = target / "world" / "region"
    marker.mkdir()

    with pytest.raises(RuntimeError, match="already exists; pass --replace"):
        scratch_world.create("scratch")
    assert marker.exists()

    scratch_world.create("scratch", replace=True)
    assert not marker.exists()
    assert (target / "world" / "level.dat").is_file()


def test_new_names_a_data_version_it_has_no_pack_format_for(tmp_path):
    with pytest.raises(RuntimeError, match="does not know the data pack format for Minecraft 9.9"):
        scratch_world.write_flat_save(tmp_path / "save", "x", 99999, "9.9")


def test_the_command_prints_where_the_scene_goes_and_how_to_launch(worlds, capsys):
    assert cli.main(["world", "new", "scratch"]) == 0

    out = capsys.readouterr().out
    assert "build.mcfunction" in out
    assert "rtx.bat launch --world scratch" in out
    assert (worlds / "scratch" / "world" / "level.dat").is_file()


def test_a_scene_file_becomes_the_new_world_s_build_function(worlds, tmp_path, capsys):
    scene = tmp_path / "wall.mcfunction"
    scene.write_text("fill 0 64 10 16 69 10 minecraft:stone_bricks\n", encoding="utf-8")

    assert cli.main(["world", "new", "scratch", "--scene", str(scene)]) == 0

    built = worlds / "scratch" / "world" / "datapacks" / "scene" / "data" / "scene" / "function" / "build.mcfunction"
    assert built.read_text(encoding="utf-8") == scene.read_text(encoding="utf-8")
    assert str(scene) in capsys.readouterr().out


def test_a_missing_scene_file_stops_before_anything_is_written(worlds, tmp_path, capsys):
    assert cli.main(["world", "new", "scratch", "--scene", str(tmp_path / "nowhere.mcfunction")]) == 2

    assert "no scene function" in capsys.readouterr().err
    assert not (worlds / "scratch").exists()
