# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Turn a Remix burst capture into images and numbers a reviewer or an agent can read.

`/rtx dev capture burst` has the runtime dump, for each of a run of consecutive frames, the final image and the
screen-aligned surface inputs behind it, as `NNN_<channel>.dds` in `Screenshots/burst_<id>/`. Every image of one
frame comes from that same frame. This module decodes them and writes, under `<burst>/analysis/`:

- `overview.png`: every channel of the first frame, labelled;
- `variation.png`: for every channel, how much each pixel changed across the burst;
- `<channel>_first.png`, `<channel>_variation.png` and `<channel>_variation_raw.png`: one channel at a time, full size;
- `summary.json`: the numbers, including where on screen each channel changed most.

The surface inputs are rendered with a different sub-pixel offset each frame, so every edge and texel boundary in
them moves by a pixel from frame to frame in a perfectly still scene. The variation images and numbers therefore
measure each pixel against the settled value of its 3x3 neighbourhood, which ignores that movement; the `_raw`
image and the `raw*` numbers are the plain per-pixel standard deviation.

A channel that varies where its inputs do not is the place to look: a stable albedo under a flickering final
image points at lighting or the denoiser, while a varying albedo points at capture or materials.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import struct
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

# Deviation, in display units (0..1), that saturates the heat map. Fixed so that heat maps from different runs
# compare by eye.
HEAT_FULL_SCALE = 0.10
# A pixel counts as changed when its deviation from the settled image exceeds this.
CHANGED_DEVIATION = 0.02
GRID = 8  # the screen is reported as GRID x GRID cells, row 0 at the top
# Threads for the per-frame and per-channel work. Each holds a few full-size images, so more is not better.
_WORKERS = min(6, os.cpu_count() or 1)

_FRAME_FILE = re.compile(r"^(\d+)_([A-Za-z0-9]+)\.dds$")

# DXGI_FORMAT values, from the DX10 header extension.
_DXGI = {
    2: ("f4", 4),  # R32G32B32A32_FLOAT
    10: ("f2", 4),  # R16G16B16A16_FLOAT
    16: ("f4", 2),  # R32G32_FLOAT
    24: ("u4", 1),  # R10G10B10A2_UNORM, unpacked below
    28: ("u1", 4),  # R8G8B8A8_UNORM
    29: ("u1", 4),  # R8G8B8A8_UNORM_SRGB
    34: ("f2", 2),  # R16G16_FLOAT
    41: ("f4", 1),  # R32_FLOAT
    42: ("u4", 1),  # R32_UINT
    54: ("f2", 1),  # R16_FLOAT
    57: ("u2", 1),  # R16_UINT
    61: ("u1", 1),  # R8_UNORM
    62: ("u1", 1),  # R8_UINT
}
# D3DFORMAT values a legacy header carries in its FourCC field.
_D3DFMT = {
    111: ("f2", 1),  # R16F
    112: ("f2", 2),  # G16R16F
    113: ("f2", 4),  # A16B16G16R16F
    114: ("f4", 1),  # R32F
    115: ("f4", 2),  # G32R32F
    116: ("f4", 4),  # A32B32G32R32F
}
# gli writes a format DDS cannot name under its own "GLI1" FourCC, followed by a 20-byte extension header. The
# runtime's packed albedo (Vulkan A2B10G10R10, red in the low ten bits) arrives this way. Its channel masks name
# the opposite order from the bytes, which are the Vulkan image's own, so the masks only identify the layout.
_GLI1 = int.from_bytes(b"GLI1", "little")
_TEN_BIT_MASKS = {0x3FF, 0xFFC00, 0x3FF00000}
_PACKED_10_10_10_2 = "packed-10-10-10-2"


@dataclass(frozen=True)
class DdsImage:
    """One decoded mip level 0: `data` is height x width x channels in the file's own numeric type."""

    data: np.ndarray
    layout: str


def read_dds(path: Path) -> DdsImage:
    raw = path.read_bytes()
    if raw[:4] != b"DDS ":
        raise ValueError(f"{path.name} is not a DDS file")
    header = struct.unpack_from("<31I", raw, 4)
    height, width = header[2], header[3]
    pf_flags, fourcc, bit_count = header[19], header[20], header[21]
    offset = 4 + 124
    layout = ""
    if fourcc == int.from_bytes(b"DX10", "little"):
        dxgi = struct.unpack_from("<I", raw, offset)[0]
        offset += 20
        if dxgi not in _DXGI:
            raise ValueError(f"{path.name}: DXGI format {dxgi} is not handled")
        dtype, channels = _DXGI[dxgi]
        layout = _PACKED_10_10_10_2 if dxgi == 24 else f"dxgi-{dxgi}"
    elif fourcc == _GLI1:
        offset += 20
        if bit_count != 32 or set(header[22:25]) != _TEN_BIT_MASKS:
            raise ValueError(f"{path.name}: gli format {struct.unpack_from('<I', raw, 128)[0]} is not handled")
        dtype, channels, layout = "u4", 1, _PACKED_10_10_10_2
    elif pf_flags & 0x4 and fourcc in _D3DFMT:  # DDPF_FOURCC
        dtype, channels = _D3DFMT[fourcc]
        layout = f"d3dfmt-{fourcc}"
    elif bit_count in (8, 16, 32) and not pf_flags & 0x4:
        dtype, channels = {8: ("u1", 1), 16: ("u2", 1), 32: ("u1", 4)}[bit_count]
        layout = f"masked-{bit_count}"
    else:
        raise ValueError(
            f"{path.name}: unhandled pixel format (flags {pf_flags:#x}, fourcc {fourcc:#x}, bits {bit_count})"
        )
    count = width * height * channels
    data = np.frombuffer(raw, dtype=np.dtype(dtype).newbyteorder("<"), count=count, offset=offset)
    return DdsImage(data.reshape(height, width, channels), layout)


def _unpack_10_10_10_2(image: DdsImage) -> np.ndarray:
    packed = image.data[..., 0].astype(np.uint32)
    low = (packed & 0x3FF).astype(np.float32) / 1023.0
    mid = ((packed >> 10) & 0x3FF).astype(np.float32) / 1023.0
    high = ((packed >> 20) & 0x3FF).astype(np.float32) / 1023.0
    return np.stack((low, mid, high), axis=-1)


def _srgb(linear: np.ndarray) -> np.ndarray:
    linear = np.clip(linear, 0.0, 1.0)
    return np.where(linear <= 0.0031308, linear * 12.92, 1.055 * np.power(linear, 1 / 2.4) - 0.055)


def _finite(values: np.ndarray) -> np.ndarray:
    return np.nan_to_num(values.astype(np.float32), nan=0.0, posinf=0.0, neginf=0.0)


def _rgb(image: DdsImage) -> np.ndarray:
    if image.layout.startswith(_PACKED_10_10_10_2):
        return _unpack_10_10_10_2(image)
    data = image.data
    values = data.astype(np.float32) / 255.0 if data.dtype.kind == "u" else _finite(data)
    if values.shape[-1] == 1:
        return np.repeat(values, 3, axis=-1)
    if values.shape[-1] == 2:
        return np.concatenate([values, np.zeros_like(values[..., :1])], axis=-1)
    return values[..., :3]


def _decode_normal(image: DdsImage) -> np.ndarray:
    """Signed octahedral normal packed as two 16-bit signed normalized values, as the runtime stores it."""
    packed = image.data[..., 0].astype(np.uint32)
    x = np.clip((packed & 0xFFFF).astype(np.uint16).astype(np.int16).astype(np.float32) / 32767.0, -1.0, 1.0)
    y = np.clip((packed >> 16).astype(np.uint16).astype(np.int16).astype(np.float32) / 32767.0, -1.0, 1.0)
    z = 1.0 - np.abs(x) - np.abs(y)
    fold = np.clip(-z, 0.0, 1.0)
    x = x + np.where(x >= 0.0, -fold, fold)
    y = y + np.where(y >= 0.0, -fold, fold)
    normal = np.stack([x, y, z], axis=-1)
    length = np.linalg.norm(normal, axis=-1, keepdims=True)
    return normal / np.maximum(length, 1e-6)


# Each decoder returns the display image in 0..1 that the previews show and the temporal statistics are taken over,
# so "0.02 of variation" means the same thing in every channel.
def _display(channel: str, image: DdsImage) -> np.ndarray:
    if channel == "normal":
        return _decode_normal(image) * 0.5 + 0.5
    if channel in ("beauty", "debugView"):
        # Already display referred: the runtime dumps these after its sRGB conversion.
        return np.clip(_rgb(image), 0.0, 1.0)
    if channel == "composite":
        hdr = np.maximum(_rgb(image), 0.0)
        return _srgb(hdr / (1.0 + hdr))
    if channel == "albedo":
        return _srgb(_rgb(image))
    if channel == "linearZ":
        # View distance in blocks, compressed so that near geometry keeps contrast; the sky reads as black.
        depth = np.abs(_finite(image.data[..., :1]))
        return np.repeat(1.0 / (1.0 + depth / 16.0), 3, axis=-1)
    if channel == "motion":
        # Screen-space motion in pixels: no motion is mid grey, 8 pixels saturates.
        motion = _finite(image.data[..., :2])
        scaled = np.clip(motion / 16.0 + 0.5, 0.0, 1.0)
        return np.concatenate([scaled, np.full_like(scaled[..., :1], 0.5)], axis=-1)
    return np.clip(_rgb(image), 0.0, 1.0)


def _deviation(stack: np.ndarray, settled: np.ndarray | None = None) -> np.ndarray:
    """Per pixel, the root mean square over the frames of its distance from the settled image.

    The settled image is the per-pixel median over the burst. A frame's pixel is measured against the nearest of
    the nine settled values around it, so a surface edge that lands one pixel over this frame counts as no change,
    while a value its neighbourhood never settles on counts in full.
    """
    settled = np.median(stack, axis=0) if settled is None else settled
    padded = _pad(settled)
    total = np.zeros(stack.shape[1:3], np.float32)
    for nearest in _parallel(lambda frame: _nearest_difference(frame, settled, padded), stack):
        total += nearest * nearest
    return np.sqrt(total / len(stack))


def _parallel(function, items) -> list:
    """`function` over `items` on a few threads, in order. The array work releases the interpreter lock."""
    items = list(items)
    if len(items) < 2:
        return [function(item) for item in items]
    with ThreadPoolExecutor(max_workers=min(_WORKERS, len(items))) as pool:
        return list(pool.map(function, items))


def _pad(image: np.ndarray) -> np.ndarray:
    return np.pad(image, ((1, 1), (1, 1), (0, 0)), mode="edge")


def _nearest_difference(image: np.ndarray, other: np.ndarray, padded: np.ndarray | None = None) -> np.ndarray:
    """For each pixel of `image`, its distance from the nearest of the nine pixels of `other` around it.

    `padded` is `other` with its border repeated one pixel out, for a caller that compares many images with it.
    """
    height, width, channels = image.shape
    padded = _pad(other) if padded is None else padded
    nearest = np.full((height, width), np.inf, np.float32)
    scratch = np.empty_like(image)
    distance = np.empty((height, width), image.dtype)
    for dy in range(3):
        for dx in range(3):
            np.subtract(image, padded[dy : dy + height, dx : dx + width], out=scratch)
            np.abs(scratch, out=scratch)
            # The largest of the channels, taken pairwise: reducing over a three-long axis is several times slower.
            np.copyto(distance, scratch[..., 0])
            for channel in range(1, channels):
                np.maximum(distance, scratch[..., channel], out=distance)
            np.minimum(nearest, distance, out=nearest)
    return nearest


def _difference(first: np.ndarray, second: np.ndarray) -> np.ndarray:
    """How far apart two images are at each pixel, forgiving an edge that sits one pixel over.

    Taken in both directions, so a thin feature that only one of the images has still counts.
    """
    return np.maximum(_nearest_difference(first, second), _nearest_difference(second, first))


def _spread(amount: np.ndarray, radius: int = 2) -> np.ndarray:
    """Each pixel's largest value within `radius` pixels, so noise seen at one pixel excuses its neighbours too."""
    height, width = amount.shape
    padded = np.pad(amount, radius, mode="edge")
    widest = np.zeros_like(amount)
    for dy in range(2 * radius + 1):
        for dx in range(2 * radius + 1):
            widest = np.maximum(widest, padded[dy : dy + height, dx : dx + width])
    return widest


def _heat(amount: np.ndarray) -> np.ndarray:
    """Black through red and yellow to white at HEAT_FULL_SCALE."""
    t = np.clip(amount / HEAT_FULL_SCALE, 0.0, 1.0)
    return np.stack([np.clip(t * 3.0, 0, 1), np.clip(t * 3.0 - 1.0, 0, 1), np.clip(t * 3.0 - 2.0, 0, 1)], axis=-1)


def _to_image(display: np.ndarray) -> Image.Image:
    return Image.fromarray((np.clip(display, 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8), "RGB")


def _sheet(tiles: list[tuple[str, Image.Image]], columns: int, tile_width: int) -> Image.Image:
    scaled = []
    for label, tile in tiles:
        height = max(1, round(tile.height * tile_width / tile.width))
        resized = tile.resize((tile_width, height), Image.Resampling.BILINEAR)
        ImageDraw.Draw(resized).rectangle((0, 0, 8 + 7 * len(label), 16), fill=(0, 0, 0))
        ImageDraw.Draw(resized).text((4, 2), label, fill=(255, 255, 255))
        scaled.append(resized)
    rows = -(-len(scaled) // columns)
    row_height = max(tile.height for tile in scaled)
    sheet = Image.new("RGB", (columns * tile_width, rows * row_height), (24, 24, 24))
    for index, tile in enumerate(scaled):
        sheet.paste(tile, ((index % columns) * tile_width, (index // columns) * row_height))
    return sheet


Region = tuple[float, float, float, float]


def parse_region(text: str) -> Region:
    """`left,top,right,bottom` as fractions of the image, so one region fits channels of different sizes."""
    try:
        left, top, right, bottom = (float(part) for part in text.split(","))
    except ValueError:
        raise ValueError(f"'{text}' is not left,top,right,bottom") from None
    if not (0.0 <= left < right <= 1.0 and 0.0 <= top < bottom <= 1.0):
        raise ValueError(f"'{text}' is not a region inside the image: each of 0 to 1, left of right, top above bottom")
    return left, top, right, bottom


def _crop(image: np.ndarray, region: Region | None) -> np.ndarray:
    """The part of a per-pixel map that a region covers, at least one pixel; the whole map with no region."""
    if region is None:
        return image
    height, width = image.shape[:2]
    left, top, right, bottom = region
    x0, y0 = min(int(left * width), width - 1), min(int(top * height), height - 1)
    return image[y0 : max(y0 + 1, round(bottom * height)), x0 : max(x0 + 1, round(right * width))]


def _hot_cells(std: np.ndarray, count: int = 3) -> list[dict]:
    height, width = std.shape
    cells = []
    for row in range(GRID):
        for column in range(GRID):
            y0, y1 = row * height // GRID, (row + 1) * height // GRID
            x0, x1 = column * width // GRID, (column + 1) * width // GRID
            cells.append((float(std[y0:y1, x0:x1].mean()), row, column))
    cells.sort(reverse=True)
    return [{"row": row, "column": column, "meanDeviation": round(value, 5)} for value, row, column in cells[:count]]


def _read_frames_file(burst: Path) -> list[dict]:
    path = burst / "frames.txt"
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8", errors="replace").split("\n")
    names = lines[0].split()
    rows = []
    for line in lines[1:]:
        parts = line.split()
        if len(parts) == len(names):
            values = [float(part) if "." in part else int(part) for part in parts]
            rows.append(dict(zip(names, values, strict=True)))
    return rows


_CHANNEL_ORDER = ["beauty", "composite", "albedo", "normal", "roughness", "linearZ", "motion", "debugView"]


def _ordered(channels) -> list[str]:
    return [name for name in _CHANNEL_ORDER if name in channels] + sorted(set(channels) - set(_CHANNEL_ORDER))


def _stack(files: dict[int, Path], channel: str) -> np.ndarray:
    """A channel's display images, one per frame in frame order."""
    images = _parallel(lambda index: _display(channel, read_dds(files[index])), sorted(files))
    return np.stack(images).astype(np.float32, copy=False)


def _settle(files: dict[int, Path], channel: str) -> tuple[np.ndarray, np.ndarray]:
    """A channel's settled image, the per-pixel median over its burst, and each pixel's deviation from it."""
    stack = _stack(files, channel)
    settled = np.median(stack, axis=0)
    return settled, _deviation(stack, settled)


def _frame_files(burst: Path) -> dict[str, dict[int, Path]]:
    """The burst's images by channel and frame index.

    `frames.txt` lists the frames of the latest burst written to the folder. Images with a higher index are left
    from an earlier, longer burst under the same id, and are not part of this one.
    """
    listed = len(_read_frames_file(burst))
    frames: dict[str, dict[int, Path]] = {}
    if burst.is_dir():
        for path in sorted(burst.iterdir()):
            match = _FRAME_FILE.match(path.name)
            if match and (not listed or int(match.group(1)) < listed):
                frames.setdefault(match.group(2), {})[int(match.group(1))] = path
    return frames


def wait_complete(burst: Path, timeout: float, frames: int | None = None, poll: float = 0.5) -> None:
    """Waits until the runtime has finished writing a burst.

    The game replies when a burst starts. The runtime then records each frame in `frames.txt` as it renders it and
    writes that frame's images from another thread, so a burst is complete once `frames.txt` lists the expected
    frames (or, with no count given, has stopped growing), every channel has one file per listed frame, and no
    file has changed size since the last look.
    """
    deadline = time.monotonic() + timeout
    previous: tuple | None = None
    while True:
        listed = len(_read_frames_file(burst))
        files = _frame_files(burst)
        sizes = tuple(sorted((path.name, path.stat().st_size) for group in files.values() for path in group.values()))
        whole = listed > 0 and files and all(len(group) == listed for group in files.values())
        if whole and (frames is None or listed >= frames) and (listed, sizes) == previous:
            return
        if time.monotonic() >= deadline:
            counts = ", ".join(f"{name} {len(group)}" for name, group in files.items()) or "no images"
            wanted = f" of {frames}" if frames is not None else ""
            raise SystemExit(
                f"Burst in {burst} was not complete after {timeout:.0f} s: "
                f"frames.txt lists {listed}{wanted} frames; {counts}"
            )
        previous = (listed, sizes)
        time.sleep(poll)


_BURST_FOLDER = re.compile(r"^burst_(\d+)$")


def list_bursts(screenshots: Path) -> list[dict]:
    """The bursts in a game directory's Screenshots folder, oldest first, with what each holds and its size."""
    found = []
    if not screenshots.is_dir():
        return found
    for folder in screenshots.iterdir():
        match = _BURST_FOLDER.match(folder.name)
        if not match or not folder.is_dir():
            continue
        files = _frame_files(folder)
        size = sum(path.stat().st_size for path in folder.rglob("*") if path.is_file())
        # When the runtime wrote it; the folder's own time moves whenever an analysis is added.
        listing = folder / "frames.txt"
        found.append(
            {
                "id": int(match.group(1)),
                "folder": str(folder),
                "frames": max((len(group) for group in files.values()), default=0),
                "channels": _ordered(files),
                "megabytes": round(size / 1e6, 1),
                "written": (listing if listing.exists() else folder).stat().st_mtime,
                "analyzed": (folder / "analysis" / "summary.json").exists(),
                "comparedWith": sorted(
                    path.name.removeprefix("compare_") for path in folder.glob("compare_*") if path.is_dir()
                ),
            }
        )
    return sorted(found, key=lambda entry: (entry["written"], entry["id"]))


def format_bursts(bursts: list[dict]) -> str:
    if not bursts:
        return "no bursts"
    lines = [f"{'id':>12} {'frames':>6} {'MB':>8}  {'written':<19}  channels"]
    for entry in bursts:
        written = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(entry["written"]))
        notes = ("  analyzed" if entry["analyzed"] else "") + "".join(
            f"  compared with {name}" for name in entry["comparedWith"]
        )
        lines.append(
            f"{entry['id']:>12} {entry['frames']:>6} {entry['megabytes']:>8.1f}  {written}  "
            f"{' '.join(entry['channels'])}{notes}"
        )
    lines.append(f"{len(bursts)} bursts, {sum(entry['megabytes'] for entry in bursts):.1f} MB")
    return "\n".join(lines)


def remove(folder: Path) -> float:
    """Deletes one burst folder and returns the megabytes it held. Only a folder named `burst_<id>` is removed."""
    if not _BURST_FOLDER.match(folder.name) or not folder.is_dir():
        raise SystemExit(f"{folder} is not a burst folder")
    size = sum(path.stat().st_size for path in folder.rglob("*") if path.is_file())
    shutil.rmtree(folder)
    return size / 1e6


def analyze(burst: Path, region: Region | None = None) -> dict:
    """Decode a burst folder, write `analysis/`, and return the summary that is also written as summary.json.

    With a region, the numbers describe that part of each channel; the images and the hottest cells stay whole.
    """
    frames = _frame_files(burst)
    if not frames:
        raise SystemExit(f"No burst frames (NNN_<channel>.dds) in {burst}")

    out = burst / "analysis"
    out.mkdir(exist_ok=True)
    channels = _ordered(frames)

    summary: dict = {
        "burst": burst.name,
        "heatFullScale": HEAT_FULL_SCALE,
        "changedDeviation": CHANGED_DEVIATION,
        "grid": GRID,
        "region": None if region is None else list(region),
        "frames": _read_frames_file(burst),
        "channels": {},
    }
    first_tiles: list[tuple[str, Image.Image]] = []
    heat_tiles: list[tuple[str, Image.Image]] = []
    for channel in channels:
        indices = sorted(frames[channel])
        stack = _stack(frames[channel], channel)
        height, width = stack.shape[1:3]
        deviation = _deviation(stack)
        raw_std = stack.std(axis=0).max(axis=-1)
        steps = np.abs(np.diff(stack, axis=0)).mean(axis=(1, 2, 3)) if len(indices) > 1 else np.zeros(0)

        first = _to_image(stack[0])
        heat = _to_image(_heat(deviation))
        first.save(out / f"{channel}_first.png")
        heat.save(out / f"{channel}_variation.png")
        _to_image(_heat(raw_std)).save(out / f"{channel}_variation_raw.png")
        scope, raw_scope = _crop(deviation, region), _crop(raw_std, region)
        changed = float((scope > CHANGED_DEVIATION).mean())
        first_tiles.append((f"{channel} {width}x{height}", first))
        heat_tiles.append((f"{channel} changed {changed:.1%} p99 {np.percentile(scope, 99):.3f}", heat))

        summary["channels"][channel] = {
            "frames": len(indices),
            "width": width,
            "height": height,
            "meanLevel": round(float(_crop(stack.mean(axis=0), region).mean()), 5),
            "meanDeviation": round(float(scope.mean()), 5),
            "p99Deviation": round(float(np.percentile(scope, 99)), 5),
            "maxDeviation": round(float(scope.max()), 5),
            "changedPixelFraction": round(changed, 5),
            "rawMeanStd": round(float(raw_scope.mean()), 5),
            "rawP99Std": round(float(np.percentile(raw_scope, 99)), 5),
            "frameToFrameMeanAbsDiff": [round(float(step), 5) for step in steps],
            "hottestCells": _hot_cells(deviation),
        }

    columns = 2 if len(channels) <= 4 else 4
    _sheet(first_tiles, columns, 640).save(out / "overview.png")
    _sheet(heat_tiles, columns, 640).save(out / "variation.png")
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


def compare(
    before: Path,
    after: Path,
    floor: Path | None = None,
    out: Path | None = None,
    region: Region | None = None,
) -> dict:
    """Compare two bursts of the same pose and scene, and write what changed between them.

    Two captures never match pixel for pixel: the path tracer's noise differs on every run, and whatever moves in
    the scene is somewhere else. So each channel is compared through its settled image (the per-pixel median over
    its burst), with an edge one pixel over forgiven, and a pixel counts as changed only where the difference
    exceeds the noise known at that pixel:

    - twice the larger of the two bursts' own deviations there, which excuses what flickers or moves inside a
      burst, such as a flame;
    - with `floor`, a second capture of the `before` revision from another launch, the difference between the two
      `before` captures near that pixel, which excuses what differs between any two runs of one revision.

    Without a floor the final image shows a few percent of pixels changed when nothing changed. With a region,
    the numbers describe that part of each channel; the images and the hottest cells stay whole.
    """
    files_before, files_after = _frame_files(before), _frame_files(after)
    files_floor = _frame_files(floor) if floor is not None else {}
    for folder, files in ((before, files_before), (after, files_after)):
        if not files:
            raise SystemExit(f"No burst frames (NNN_<channel>.dds) in {folder}")
    if floor is not None and not files_floor:
        raise SystemExit(f"No burst frames (NNN_<channel>.dds) in {floor}")

    out = after / f"compare_{before.name}" if out is None else out
    out.mkdir(parents=True, exist_ok=True)
    summary: dict = {
        "before": str(before),
        "after": str(after),
        "floor": None if floor is None else str(floor),
        "heatFullScale": HEAT_FULL_SCALE,
        "changedDeviation": CHANGED_DEVIATION,
        "grid": GRID,
        "region": None if region is None else list(region),
        "channels": {},
        "skipped": {},
    }
    tiles: list[tuple[str, Image.Image]] = []
    for channel in _ordered(set(files_before) | set(files_after)):
        if channel not in files_before or channel not in files_after:
            summary["skipped"][channel] = "only in one of the bursts"
            continue
        settled_before, deviation_before = _settle(files_before[channel], channel)
        settled_after, deviation_after = _settle(files_after[channel], channel)
        if settled_before.shape != settled_after.shape:
            height_b, width_b = settled_before.shape[:2]
            height_a, width_a = settled_after.shape[:2]
            summary["skipped"][channel] = f"sizes differ: {width_b}x{height_b} before, {width_a}x{height_a} after"
            continue

        difference = _difference(settled_before, settled_after)
        noise = 2.0 * np.maximum(deviation_before, deviation_after)
        floor_changed = None
        if channel in files_floor:
            settled_floor, deviation_floor = _settle(files_floor[channel], channel)
            if settled_floor.shape == settled_before.shape:
                floor_difference = _difference(settled_before, settled_floor)
                floor_changed = round(float((_crop(floor_difference, region) > CHANGED_DEVIATION).mean()), 5)
                noise = np.maximum(noise, _spread(np.maximum(floor_difference, 2.0 * deviation_floor)))
        excess = np.maximum(difference - noise, 0.0)
        scope = _crop(excess, region)
        changed = float((scope > CHANGED_DEVIATION).mean())

        height, width = excess.shape
        image_before, image_after, heat = _to_image(settled_before), _to_image(settled_after), _to_image(_heat(excess))
        image_before.save(out / f"{channel}_before.png")
        image_after.save(out / f"{channel}_after.png")
        heat.save(out / f"{channel}_change.png")
        tiles += [
            (f"{channel} before", image_before),
            (f"{channel} after", image_after),
            (f"{channel} changed {changed:.1%}", heat),
        ]
        summary["channels"][channel] = {
            "width": width,
            "height": height,
            "changedPixelFraction": round(changed, 5),
            "rawChangedPixelFraction": round(float((_crop(difference, region) > CHANGED_DEVIATION).mean()), 5),
            "floorChangedPixelFraction": floor_changed,
            "p99Excess": round(float(np.percentile(scope, 99)), 5),
            "meanAbsDifference": round(float(_crop(np.abs(settled_before - settled_after), region).mean()), 5),
            "meanLevelBefore": round(float(_crop(settled_before, region).mean()), 5),
            "meanLevelAfter": round(float(_crop(settled_after, region).mean()), 5),
            "hottestCells": _hot_cells(excess),
        }

    if not summary["channels"]:
        raise SystemExit(f"{before} and {after} have no channel of the same size in common")
    _sheet(tiles, 3, 426).save(out / "comparison.png")
    (out / "comparison.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    summary["out"] = str(out)
    return summary


def format_comparison(summary: dict) -> str:
    floor = "no noise floor given" if summary["floor"] is None else f"floor {Path(summary['floor']).name}"
    lines = [f"{Path(summary['before']).name} -> {Path(summary['after']).name} ({floor})"]
    lines.append(
        f"{'channel':<10} {'size':>10} {'changed':>8} {'raw':>7} {'floor':>7} {'p99':>7} {'level':>13}  hottest cell"
    )
    for name, channel in summary["channels"].items():
        cell = channel["hottestCells"][0]
        floor_changed = channel["floorChangedPixelFraction"]
        level = f"{channel['meanLevelBefore']:.3f}>{channel['meanLevelAfter']:.3f}"
        lines.append(
            f"{name:<10} {channel['width']:>5}x{channel['height']:<4} {channel['changedPixelFraction']:>7.1%} "
            f"{channel['rawChangedPixelFraction']:>6.1%} "
            f"{'-' if floor_changed is None else format(floor_changed, '.1%'):>7} {channel['p99Excess']:>7.4f}"
            f" {level:>13}  row {cell['row']} col {cell['column']} ({cell['meanDeviation']:.4f})"
        )
    for name, reason in summary["skipped"].items():
        lines.append(f"{name:<10} skipped: {reason}")
    if "composite" in summary["channels"]:
        lines.append(_COMPOSITE_NOTE)
    lines += _region_note(summary)
    return "\n".join(lines)


_COMPOSITE_NOTE = (
    "composite is only partly shaded each frame under sparse rendering: it varies inside a burst by design, "
    "and a comparison excuses nearly all of it"
)


def _region_note(summary: dict) -> list[str]:
    if not summary.get("region"):
        return []
    left, top, right, bottom = summary["region"]
    return [
        f"numbers are for the region {left:g},{top:g},{right:g},{bottom:g} (left,top,right,bottom as fractions); "
        "the hottest cell is of the whole image"
    ]


def format_summary(summary: dict) -> str:
    lines = [f"{summary['burst']}: {len(summary['frames'])} frames recorded by the runtime"]
    lines.append(
        f"{'channel':<10} {'size':>10} {'frames':>6} {'changed':>8} {'p99 dev':>8} {'raw std':>8} {'level':>6}"
        "  hottest cell"
    )
    for name, channel in summary["channels"].items():
        cell = channel["hottestCells"][0]
        lines.append(
            f"{name:<10} {channel['width']:>5}x{channel['height']:<4} {channel['frames']:>6} "
            f"{channel['changedPixelFraction']:>7.1%} {channel['p99Deviation']:>8.4f} {channel['rawMeanStd']:>8.4f}"
            f" {channel['meanLevel']:>6.3f}  row {cell['row']} col {cell['column']} ({cell['meanDeviation']:.4f})"
        )
    if "composite" in summary["channels"]:
        lines.append(_COMPOSITE_NOTE)
    lines += _region_note(summary)
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Decode a Remix burst capture and write its analysis.")
    parser.add_argument("burst", type=Path, help="a Screenshots/burst_<id> folder")
    args = parser.parse_args(argv)
    summary = analyze(args.burst)
    print(format_summary(summary))
    print(f"wrote {args.burst / 'analysis'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
