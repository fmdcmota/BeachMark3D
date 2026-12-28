"""The download is meant to stay small."""

import io
import zipfile
from pathlib import Path

import beachmark3d

MOST = 3_000_000  # bytes, packed as a wheel packs them


def test_the_package_stays_small():
    root = Path(beachmark3d.__file__).parent
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as out:
        for file in root.rglob("*"):
            if file.is_file() and "__pycache__" not in file.parts:
                out.write(file, file.relative_to(root))
    size = packed.getbuffer().nbytes
    assert size < MOST, f"the package is {size / 1e6:.2f} MB packed"
