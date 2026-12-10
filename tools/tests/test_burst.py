# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0

import json
import struct
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from rtx_tools import burst

WIDTH, HEIGHT, FRAMES = 160, 96, 6
DX10 = int.from_bytes(b"DX10", "little")
GLI1 = int.from_bytes(b"GLI1", "little")
DDPF_FOURCC = 0x4


def _header(
    fourcc: int,
    bits: int = 0,
    masks: tuple[int, int, int, int] = (0, 0, 0, 0),
    size: tuple[int, int] = (HEIGHT, WIDTH),
) -> bytes:
    pixel_format = [32, DDPF_FOURCC, fourcc, bits, *masks]
    words = [124, 0x1007, size[0], size[1], 0, 0, 1, *[0] * 11, *pixel_format, 0x1000, 0, 0, 0, 0]
    return b"DDS " + struct.pack("<31I", *words)


def _write_legacy(path: Path, pixels: np.ndarray, d3dfmt: int) -> None:
    path.write_bytes(_header(d3dfmt, size=(pixels.shape[0], pixels.shape[1])) + pixels.tobytes())


def _write_dx10(path: Path, pixels: np.ndarray, dxgi: int) -> None:
    path.write_bytes(_header(DX10) + struct.pack("<5I", dxgi, 3, 0, 1, 0) + pixels.tobytes())


def _write_gli(path: Path, pixels: np.ndarray) -> None:
    """The runtime's packed albedo as gli writes it: its own FourCC, masks naming blue low, an extension header."""
    masks = (0x3FF00000, 0xFFC00, 0x3FF, 0xC0000000)
    path.write_bytes(_header(GLI1, 32, masks) + struct.pack("<5I", 56, 3, 0, 1, 0) + pixels.tobytes())


def _pack_normal(x: float, y: float) -> int:
    return (int(round(x * 32767)) & 0xFFFF) | ((int(round(y * 32767)) & 0xFFFF) << 16)


def _write_burst(folder: Path) -> None:
    """A still scene whose final image blinks in a top-right square while every surface input holds."""
    folder.mkdir(parents=True)
    rng = np.random.default_rng(7)
    base = (rng.random((HEIGHT, WIDTH, 4)) * 0.5).astype(np.float16)
    rows = ["index frameId deltaMs realDeltaMs debugViewIdx"]
    for index in range(FRAMES):
        rows.append(f"{index} {500 + index} 16.6 16.9 0")
        beauty = base.copy()
        if index % 2:
            beauty[12:36, 120:152, :3] = 1.0
        _write_legacy(folder / f"{index:03d}_beauty.dds", beauty, 113)
        _write_legacy(folder / f"{index:03d}_composite.dds", (base * 4).astype(np.float16), 113)
        albedo = np.full((HEIGHT, WIDTH, 1), 512 | (256 << 10) | (128 << 20), np.uint32)
        _write_gli(folder / f"{index:03d}_albedo.dds", albedo)
        normal = np.full((HEIGHT, WIDTH, 1), _pack_normal(0.0, 0.0), np.uint32)
        _write_dx10(folder / f"{index:03d}_normal.dds", normal, 42)
        _write_dx10(folder / f"{index:03d}_roughness.dds", np.full((HEIGHT, WIDTH, 1), 128, np.uint8), 61)
        _write_legacy(folder / f"{index:03d}_linearZ.dds", np.full((HEIGHT, WIDTH, 1), 20.0, np.float32), 114)
        _write_legacy(folder / f"{index:03d}_motion.dds", np.zeros((HEIGHT, WIDTH, 2), np.float16), 112)
    (folder / "frames.txt").write_text("\n".join(rows) + "\n", encoding="utf-8")


def test_analysis_localizes_a_blink_and_leaves_steady_inputs_at_zero(tmp_path):
    folder = tmp_path / "burst_1"
    _write_burst(folder)

    summary = burst.analyze(folder)

    assert [frame["frameId"] for frame in summary["frames"]] == list(range(500, 500 + FRAMES))
    beauty = summary["channels"]["beauty"]
    assert beauty["frames"] == FRAMES
    assert (beauty["width"], beauty["height"]) == (WIDTH, HEIGHT)
    hottest = beauty["hottestCells"][0]
    assert (hottest["row"], hottest["column"]) in {(1, 6), (2, 6), (1, 7), (2, 7)}
    assert beauty["changedPixelFraction"] > 0.03
    for steady in ("composite", "albedo", "normal", "roughness", "linearZ", "motion"):
        assert summary["channels"][steady]["maxDeviation"] == 0.0
        assert summary["channels"][steady]["changedPixelFraction"] == 0.0

    analysis = folder / "analysis"
    assert json.loads((analysis / "summary.json").read_text(encoding="utf-8")) == summary
    for name in ("overview.png", "variation.png", "beauty_first.png", "beauty_variation.png"):
        assert (analysis / name).exists()
    heat = np.asarray(Image.open(analysis / "beauty_variation.png"))
    assert heat[24, 136].max() > 200  # inside the blinking square
    assert heat[80, 20].max() < 60  # far from it


def test_packed_normal_decodes_to_the_stored_direction(tmp_path):
    path = tmp_path / "000_normal.dds"
    # Octahedral (0.5, 0) is a direction half way between +Z and +X.
    _write_dx10(path, np.full((HEIGHT, WIDTH, 1), _pack_normal(0.5, 0.0), np.uint32), 42)

    normal = burst._decode_normal(burst.read_dds(path))[0, 0]

    np.testing.assert_allclose(normal, np.array([1.0, 0.0, 1.0]) / np.sqrt(2.0), atol=1e-4)


def test_an_edge_that_moves_one_pixel_between_frames_is_not_a_change(tmp_path):
    folder = tmp_path / "burst_2"
    folder.mkdir()
    for index in range(FRAMES):
        depth = np.full((HEIGHT, WIDTH, 1), 4.0, np.float32)
        depth[:, 80 + index % 2 :] = 40.0  # the edge sits at column 80 or 81, as sub-pixel jitter leaves it
        _write_legacy(folder / f"{index:03d}_linearZ.dds", depth, 114)

    channel = burst.analyze(folder)["channels"]["linearZ"]

    assert channel["rawMeanStd"] > 0.0
    assert channel["maxDeviation"] == 0.0
    assert channel["changedPixelFraction"] == 0.0


def test_packed_albedo_unpacks_red_from_the_low_bits(tmp_path):
    path = tmp_path / "000_albedo.dds"
    _write_gli(path, np.full((HEIGHT, WIDTH, 1), 1023 | (0 << 10) | (511 << 20), np.uint32))

    rgb = burst._rgb(burst.read_dds(path))[0, 0]

    np.testing.assert_allclose(rgb, [1.0, 0.0, 511 / 1023], atol=1e-6)


def test_waiting_returns_once_every_listed_frame_has_all_its_images(tmp_path):
    folder = tmp_path / "burst_3"
    _write_burst(folder)

    burst.wait_complete(folder, timeout=5.0, frames=FRAMES, poll=0.0)


def test_waiting_reports_what_is_missing_when_the_burst_never_completes(tmp_path):
    folder = tmp_path / "burst_4"
    _write_burst(folder)
    (folder / f"{FRAMES - 1:03d}_motion.dds").unlink()

    with pytest.raises(SystemExit) as raised:
        burst.wait_complete(folder, timeout=0.0, frames=FRAMES, poll=0.0)
    assert f"frames.txt lists {FRAMES} of {FRAMES} frames" in str(raised.value)
    assert f"motion {FRAMES - 1}" in str(raised.value)

    with pytest.raises(SystemExit, match="lists 6 of 12 frames"):
        burst.wait_complete(folder, timeout=0.0, frames=12, poll=0.0)

    with pytest.raises(SystemExit, match="lists 0 frames; no images"):
        burst.wait_complete(tmp_path / "burst_missing", timeout=0.0, poll=0.0)


def _write_beauty(folder: Path, frames: list[np.ndarray]) -> None:
    """A burst with only a final image: one height x width x 3 array in 0..1 per frame."""
    folder.mkdir(parents=True, exist_ok=True)
    for index, rgb in enumerate(frames):
        rgba = np.concatenate([rgb, np.ones_like(rgb[..., :1])], axis=-1).astype(np.float16)
        _write_legacy(folder / f"{index:03d}_beauty.dds", rgba, 113)


def _grey(value: float = 0.25) -> np.ndarray:
    return np.full((HEIGHT, WIDTH, 3), value, np.float32)


def test_comparing_a_burst_with_itself_finds_nothing(tmp_path):
    before, after = tmp_path / "burst_1", tmp_path / "burst_2"
    _write_burst(before)
    _write_burst(after)

    summary = burst.compare(before, after)

    assert set(summary["channels"]) == {"beauty", "composite", "albedo", "normal", "roughness", "linearZ", "motion"}
    for channel in summary["channels"].values():
        assert channel["changedPixelFraction"] == 0.0
        assert channel["rawChangedPixelFraction"] == 0.0
        assert channel["floorChangedPixelFraction"] is None
    out = after / "compare_burst_1"
    assert summary["out"] == str(out)
    for name in ("comparison.png", "comparison.json", "beauty_before.png", "beauty_after.png", "beauty_change.png"):
        assert (out / name).exists()


def test_a_region_that_differs_between_the_bursts_is_counted_and_located(tmp_path):
    changed = _grey()
    changed[60:84, 20:60] = 0.9  # bottom left: rows 60 to 83 of 96, columns 20 to 59 of 160
    _write_beauty(tmp_path / "before", [_grey()] * 4)
    _write_beauty(tmp_path / "after", [changed] * 4)

    channel = burst.compare(tmp_path / "before", tmp_path / "after")["channels"]["beauty"]

    assert channel["changedPixelFraction"] == pytest.approx(24 * 40 / (HEIGHT * WIDTH), abs=0.002)
    hottest = channel["hottestCells"][0]
    assert hottest["row"] in (5, 6) and hottest["column"] in (1, 2)
    heat = np.asarray(Image.open(tmp_path / "after" / "compare_before" / "beauty_change.png"))
    assert heat[72, 40].max() > 200
    assert heat[10, 140].max() == 0


def test_what_flickers_inside_a_burst_is_not_a_change_between_bursts(tmp_path):
    lit = _grey()
    lit[10:30, 100:140] = 1.0
    # A flame that is lit on two frames of six before and on four of six after: the settled images differ there,
    # but only because the flame was caught in different phases.
    _write_beauty(tmp_path / "before", [lit, lit, _grey(), _grey(), _grey(), _grey()])
    _write_beauty(tmp_path / "after", [lit, lit, lit, lit, _grey(), _grey()])

    channel = burst.compare(tmp_path / "before", tmp_path / "after")["channels"]["beauty"]

    assert channel["rawChangedPixelFraction"] > 0.04
    assert channel["changedPixelFraction"] == 0.0


def test_a_floor_excuses_what_differs_between_two_runs_of_the_base_revision(tmp_path):
    noisy_a, noisy_b, after = _grey(), _grey(), _grey()
    noisy_a[40:60, 10:40] = 0.30  # glass that converges a little differently on every run
    noisy_b[40:60, 10:40] = 0.36
    after[40:60, 10:40] = 0.33
    after[70:90, 110:150] = 0.8  # the real change
    _write_beauty(tmp_path / "before", [noisy_a] * 4)
    _write_beauty(tmp_path / "again", [noisy_b] * 4)
    _write_beauty(tmp_path / "after", [after] * 4)

    without = burst.compare(tmp_path / "before", tmp_path / "after")["channels"]["beauty"]
    with_floor = burst.compare(tmp_path / "before", tmp_path / "after", floor=tmp_path / "again")["channels"]["beauty"]

    glass, change = 20 * 30 / (HEIGHT * WIDTH), 20 * 40 / (HEIGHT * WIDTH)
    assert without["changedPixelFraction"] == pytest.approx(glass + change, abs=0.002)
    assert with_floor["changedPixelFraction"] == pytest.approx(change, abs=0.002)
    assert with_floor["floorChangedPixelFraction"] == pytest.approx(glass, abs=0.002)
    assert with_floor["hottestCells"][0]["row"] in (5, 6, 7)


def test_channels_that_cannot_be_compared_are_named_rather_than_dropped(tmp_path):
    _write_burst(tmp_path / "before")
    _write_beauty(tmp_path / "after", [np.full((HEIGHT // 2, WIDTH // 2, 3), 0.25, np.float32)] * 2)

    with pytest.raises(SystemExit, match="no channel of the same size in common"):
        burst.compare(tmp_path / "before", tmp_path / "after")

    _write_beauty(tmp_path / "same", [_grey()] * 2)
    summary = burst.compare(tmp_path / "before", tmp_path / "same")
    assert list(summary["channels"]) == ["beauty"]
    assert summary["skipped"]["albedo"] == "only in one of the bursts"

    with pytest.raises(SystemExit, match="No burst frames"):
        burst.compare(tmp_path / "before", tmp_path / "missing")


def test_the_compare_command_prints_one_line_per_channel(tmp_path, capsys):
    from rtx_tools import cli

    changed = _grey()
    changed[0:12, 0:20] = 0.9
    _write_beauty(tmp_path / "before", [_grey()] * 3)
    _write_beauty(tmp_path / "after", [changed] * 3)

    assert cli.main(["burst", "compare", str(tmp_path / "before"), str(tmp_path / "after")]) == 0

    out = capsys.readouterr().out
    assert "before -> after (no noise floor given)" in out
    assert "beauty" in out and "row 0 col 0" in out


def test_frames_left_by_an_earlier_longer_burst_are_not_part_of_this_one(tmp_path):
    folder = tmp_path / "burst_5"
    _write_burst(folder)
    # An earlier burst under the same id ran longer: its last frames are still in the folder.
    stale = np.ones((HEIGHT, WIDTH, 4), np.float16)
    _write_legacy(folder / f"{FRAMES:03d}_beauty.dds", stale, 113)
    _write_legacy(folder / f"{FRAMES + 1:03d}_beauty.dds", stale, 113)

    burst.wait_complete(folder, timeout=5.0, frames=FRAMES, poll=0.0)
    summary = burst.analyze(folder)

    assert summary["channels"]["beauty"]["frames"] == FRAMES


def test_bursts_are_listed_with_their_size_and_removed_by_id(tmp_path, monkeypatch, capsys):
    from rtx_tools import cli
    from rtx_tools.benchmark import util

    game_dir = tmp_path / "game"
    screenshots = game_dir / "Screenshots"
    _write_burst(screenshots / "burst_7")
    _write_burst(screenshots / "burst_8")
    (screenshots / "2026-01-01_00.00.00.png").write_bytes(b"not a burst")
    monkeypatch.setattr(util, "RUN_DIR", game_dir)
    monkeypatch.setattr(util, "PROJECT_DIR", tmp_path / "checkout")
    monkeypatch.setattr(cli.client, "active", lambda: None)
    monkeypatch.setattr(cli.session, "find_client", lambda native: None)
    assert cli.main(["burst", "analyze", "7"]) == 0
    capsys.readouterr()

    assert cli.main(["burst", "list"]) == 0
    out = capsys.readouterr().out
    assert f"{FRAMES:>6}" in out and "beauty composite albedo" in out and "analyzed" in out
    assert "2 bursts" in out
    assert [entry["id"] for entry in burst.list_bursts(screenshots)] == [7, 8]

    assert cli.main(["burst", "remove"]) == 2
    assert cli.main(["burst", "remove", "7"]) == 0
    assert not (screenshots / "burst_7").exists() and (screenshots / "burst_8").exists()
    assert cli.main(["burst", "remove", "--all"]) == 0
    assert "1 bursts removed" in capsys.readouterr().out
    assert [path.name for path in screenshots.iterdir()] == ["2026-01-01_00.00.00.png"]


def test_only_a_burst_folder_is_ever_removed(tmp_path):
    keep = tmp_path / "Screenshots"
    keep.mkdir()
    (keep / "shot.png").write_bytes(b"x")

    with pytest.raises(SystemExit):
        burst.remove(keep)
    assert (keep / "shot.png").exists()


def test_a_bare_id_names_a_burst_in_the_game_directory(tmp_path, monkeypatch, capsys):
    from rtx_tools import cli
    from rtx_tools.benchmark import util

    game_dir = tmp_path / "game"
    _write_burst(game_dir / "Screenshots" / "burst_7")
    monkeypatch.setattr(util, "RUN_DIR", game_dir)
    monkeypatch.setattr(util, "PROJECT_DIR", tmp_path / "checkout")
    monkeypatch.setattr(cli.client, "active", lambda: None)
    monkeypatch.setattr(cli.session, "find_client", lambda native: None)

    assert cli.main(["burst", "analyze", "7"]) == 0
    assert (game_dir / "Screenshots" / "burst_7" / "analysis" / "summary.json").exists()
    assert cli.main(["burst", "compare", "burst_7", "7", "--out", str(tmp_path / "out")]) == 0
    assert "burst_7 -> burst_7" in capsys.readouterr().out


def test_a_burst_is_found_by_id_after_the_game_that_took_it_has_closed(tmp_path, monkeypatch, capsys):
    from rtx_tools import cli
    from rtx_tools.benchmark import util

    # No client is running, and the burst is where a development client writes, not where the launcher's does.
    checkout = tmp_path / "checkout"
    _write_burst(checkout / "run" / "Screenshots" / "burst_7")
    _write_burst(tmp_path / "launcher" / "Screenshots" / "burst_3")
    monkeypatch.setattr(util, "RUN_DIR", tmp_path / "launcher")
    monkeypatch.setattr(util, "PROJECT_DIR", checkout)
    monkeypatch.setattr(cli.client, "active", lambda: None)
    monkeypatch.setattr(cli.session, "find_client", lambda native: None)

    assert cli.main(["burst", "list"]) == 0
    assert "2 bursts" in capsys.readouterr().out
    assert cli.main(["burst", "remove", "7"]) == 0
    assert not (checkout / "run" / "Screenshots" / "burst_7").exists()
    assert (tmp_path / "launcher" / "Screenshots" / "burst_3").exists()


def test_a_region_limits_the_numbers_to_that_part_of_every_channel(tmp_path, capsys):
    from rtx_tools import cli

    folder = tmp_path / "burst_1"
    _write_burst(folder)

    # The blinking square covers rows 12 to 36 and columns 120 to 152 of a 96 by 160 image.
    inside = burst.analyze(folder, burst.parse_region("0.75,0.125,0.95,0.375"))
    outside = burst.analyze(folder, burst.parse_region("0,0.5,0.5,1"))

    assert inside["channels"]["beauty"]["changedPixelFraction"] == 1.0
    assert outside["channels"]["beauty"]["changedPixelFraction"] == 0.0
    assert inside["region"] == [0.75, 0.125, 0.95, 0.375]
    # The hottest cell still names where in the whole image the change is.
    assert outside["channels"]["beauty"]["hottestCells"] == inside["channels"]["beauty"]["hottestCells"]

    assert cli.main(["burst", "analyze", str(folder), "--region", "0.75,0.125,0.95,0.375"]) == 0
    out = capsys.readouterr().out
    assert "numbers are for the region 0.75,0.125,0.95,0.375" in out
    assert "composite is only partly shaded" in out

    changed = _grey()
    changed[0:12, 0:20] = 0.9
    _write_beauty(tmp_path / "before", [_grey()] * 3)
    _write_beauty(tmp_path / "after", [changed] * 3)
    whole = burst.compare(tmp_path / "before", tmp_path / "after")
    corner = burst.compare(tmp_path / "before", tmp_path / "after", region=(0.0, 0.0, 0.1, 0.1))
    assert (
        corner["channels"]["beauty"]["changedPixelFraction"] > 0.9 > whole["channels"]["beauty"]["changedPixelFraction"]
    )


@pytest.mark.parametrize("text", ["0.2,0.2,0.1,0.9", "0,0,1", "0,0,1.5,1", "a,b,c,d"])
def test_a_region_that_is_not_inside_the_image_is_refused(text, capsys):
    from rtx_tools import cli

    with pytest.raises(ValueError):
        burst.parse_region(text)
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["burst", "analyze", "burst_1", "--region", text])


def test_the_numbers_say_how_bright_each_channel_is_as_well_as_how_much_it_changed(tmp_path, capsys):
    from rtx_tools import cli

    bright = _grey()
    bright[:, :] = 0.8
    _write_beauty(tmp_path / "before", [_grey()] * 3)
    _write_beauty(tmp_path / "after", [bright] * 3)

    summary = burst.compare(tmp_path / "before", tmp_path / "after")["channels"]["beauty"]
    assert summary["meanLevelAfter"] == pytest.approx(0.8, abs=0.01)
    assert summary["meanLevelBefore"] < summary["meanLevelAfter"]
    assert burst.analyze(tmp_path / "after")["channels"]["beauty"]["meanLevel"] == pytest.approx(0.8, abs=0.01)

    assert cli.main(["burst", "compare", str(tmp_path / "before"), str(tmp_path / "after")]) == 0
    assert f"{summary['meanLevelBefore']:.3f}>{summary['meanLevelAfter']:.3f}" in capsys.readouterr().out
