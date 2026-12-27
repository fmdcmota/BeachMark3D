"""The program's icon, drawn here from the shapes of web/static/icon.svg."""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

import numpy as np

SIZES = (16, 20, 24, 32, 40, 48, 64, 256)
_DISC, _LINE, _DOT = (0xC9, 0xCE, 0xD4), (0x23, 0x27, 0x2C), (0xDE, 0x2D, 0x26)
# Each beach mark as radius, half the chord and the height of its ends, on a 32 unit grid.
_MARKS = ((9, 7.5, 28.9), (13.6, 11.6, 25.5), (18, 14.1, 21.3), (23, 15, 15.6))


def draw(size: int) -> np.ndarray:
    """size x size RGBA."""
    fine = 4  # samples each way in a pixel
    at = (np.arange(size * fine) + 0.5) * 32 / (size * fine)
    x, y = np.meshgrid(at, at)
    disc = np.hypot(x - 16, y - 16) <= 15
    colour = np.zeros((*x.shape, 4))
    colour[disc] = (*_DISC, 255)
    # A line of 1.8 units is under a pixel at 16, too faint without some help.
    width = max(1.8, 1.15 * 32 / size)
    for radius, half, end in _MARKS:
        centre = end + np.sqrt(radius**2 - half**2)
        on = np.abs(np.hypot(x - 16, y - centre) - radius) <= width / 2
        colour[on & (y <= end) & disc] = (*_LINE, 255)
    colour[np.hypot(x - 16, y - 30.2) <= 2.4] = (*_DOT, 255)
    blocks = colour.reshape(size, fine, size, fine, 4)
    alpha = blocks[..., 3].mean(axis=(1, 3))
    weighted = (blocks[..., :3] * blocks[..., 3:]).sum(axis=(1, 3))
    rgb = weighted / np.maximum(blocks[..., 3].sum(axis=(1, 3)), 1)[..., None]
    return np.dstack([rgb, alpha]).round().astype(np.uint8)


def png(pixels: np.ndarray) -> bytes:
    height, width = pixels.shape[:2]
    rows = b"".join(b"\0" + row.tobytes() for row in pixels)

    def chunk(kind: bytes, body: bytes) -> bytes:
        return (
            struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
        )

    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(rows, 9))
        + chunk(b"IEND", b"")
    )


def ico(sizes: tuple[int, ...] = SIZES) -> bytes:
    images = [png(draw(size)) for size in sizes]
    where = 6 + 16 * len(sizes)
    head = struct.pack("<HHH", 0, 1, len(sizes))
    for size, image in zip(sizes, images, strict=True):
        side = size % 256  # 0 stands for 256
        head += struct.pack("<BBBBHHII", side, side, 0, 0, 1, 32, len(image), where)
        where += len(image)
    return head + b"".join(images)


def write(folder: Path, name: str = "icon.ico") -> Path:
    """The icon as a file in `folder`, as .ico or .png by its name."""
    path = folder / name
    data = ico() if path.suffix == ".ico" else png(draw(256))
    if not path.is_file() or path.read_bytes() != data:
        folder.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return path
