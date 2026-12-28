"""Makes the folder that is handed to somebody to install BeachMark3D on Windows.

python installer/build.py -o OUT                  needs Python 3.11 on the other computer
python installer/build.py -o OUT --numpy          ... and no network there
python installer/build.py -o OUT --python FOLDER  carries its own Python: needs nothing

Nothing is downloaded. numpy is taken from the Python that runs this script (or --site), and
FOLDER is a python.org installation of the same version as that numpy was built for.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import shutil
import sys
import sysconfig
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Parts of Python that BeachMark3D never uses.
UNUSED = {"__pycache__", "test", "tests", "tkinter", "idlelib", "turtledemo", "ensurepip",
          "site-packages", "lib2to3", "pydoc_data", "venv"}  # fmt: skip


NOTES = {"RECORD", "INSTALLER", "REQUESTED"}  # of one installation, not of the wheel


def package_files() -> dict[str, bytes]:
    src = ROOT / "src"
    return {
        path.relative_to(src).as_posix(): path.read_bytes()
        for path in sorted((src / "beachmark3d").rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts
    }


def write_wheel(out: Path, name: str, tag: str, files: dict[str, bytes], info: str) -> Path:
    """A wheel is a zip with a list of its own files and their hashes."""
    wheel = out / f"{name}-{tag}.whl"
    listed = []
    with zipfile.ZipFile(wheel, "w", zipfile.ZIP_DEFLATED) as packed:
        for path, data in files.items():
            packed.writestr(path, data)
            digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=")
            listed.append(f"{path},sha256={digest.decode()},{len(data)}")
        record = f"{info}/RECORD"
        packed.writestr(record, "\n".join([*listed, f"{record},,", ""]))
    return wheel


def our_files() -> tuple[dict[str, bytes], str, str]:
    """BeachMark3D as the files of its wheel, its name with its version, and the dist-info."""
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    name, version = project["name"], project["version"]
    info = f"{name}-{version}.dist-info"
    needs = "".join(f"Requires-Dist: {d}\n" for d in project["dependencies"])
    scripts = "".join(
        f"[{group}]\n" + "".join(f"{n} = {to}\n" for n, to in project[key].items())
        for group, key in (("console_scripts", "scripts"), ("gui_scripts", "gui-scripts"))
    )
    said = {
        "METADATA": f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n"
        f"Requires-Python: {project['requires-python']}\n{needs}",
        "WHEEL": "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        "entry_points.txt": scripts,
    }
    files = package_files() | {f"{info}/{n}": text.encode() for n, text in said.items()}
    files[f"{info}/LICENSE"] = (ROOT / "LICENSE").read_bytes()
    return files, f"{name}-{version}", info


def our_wheel(out: Path) -> Path:
    files, name, info = our_files()
    return write_wheel(out, name, "py3-none-any", files, info)


def numpy_files(site: Path) -> tuple[dict[str, bytes], str, str]:
    """An installed numpy as the files of its wheel, its dist-info folder and its tag."""
    found = sorted(site.glob("numpy-*.dist-info"))
    if not found:
        raise SystemExit(f"there is no numpy in {site}")
    info = found[-1].name
    files = {}
    for line in (found[-1] / "RECORD").read_text(encoding="utf-8").splitlines():
        path = line.rsplit(",", 2)[0].strip('"')
        leaf = path.rsplit("/", 1)[-1]
        if (
            path.startswith("..")
            or "__pycache__" in path
            or leaf in ("RECORD", "INSTALLER", "REQUESTED")
        ):
            continue  # programs that pip makes again, and notes of this installation
        if (site / path).is_file():
            files[path] = (site / path).read_bytes()
    tags = (found[-1] / "WHEEL").read_text(encoding="utf-8")
    tag = next(line.split()[1] for line in tags.splitlines() if line.startswith("Tag:"))
    return files, info, tag


def numpy_wheel(out: Path, site: Path) -> Path:
    files, info, tag = numpy_files(site)
    return write_wheel(out, info.removesuffix(".dist-info"), tag, files, info)


def carried_python(out: Path, python: Path, site: Path) -> None:
    """Put a Python of our own, with numpy and BeachMark3D in it, into out/python."""
    dll = next((p for p in python.glob("python3?*.dll")), None)
    files, info, tag = numpy_files(site)
    if dll is None or not (python / "pythonw.exe").is_file():
        raise SystemExit(f"{python} is not a Python as python.org installs it")
    if f"cp{dll.stem.removeprefix('python')}" != tag.split("-")[0]:
        raise SystemExit(f"the numpy in {site} is for {tag}, not for {dll.stem}")
    to = out / "python"
    to.mkdir()
    for path in [python / "python.exe", python / "pythonw.exe", *python.glob("*.dll")]:
        shutil.copy2(path, to)
    skip = shutil.ignore_patterns(*UNUSED, "tcl*", "tk*", "_tkinter*", "_test*", "*.ico")
    for folder in ("DLLs", "Lib"):
        shutil.copytree(python / folder, to / folder, ignore=skip)
    packages = to / "Lib" / "site-packages"
    files = {p: d for p, d in files.items() if "/tests/" not in p and not p.endswith(".pyi")}
    for path, data in (files | our_files()[0]).items():
        (packages / path).parent.mkdir(parents=True, exist_ok=True)
        (packages / path).write_bytes(data)
    # With this file Python looks nowhere else, whatever the other computer has set.
    (to / f"{dll.stem}._pth").write_text("Lib\nDLLs\nLib\\site-packages\n", encoding="ascii")
    licences = out / "licences"
    licences.mkdir()
    shutil.copy2(python / "LICENSE.txt", licences / "Python.txt")
    shutil.copy2(ROOT / "LICENSE", licences / "BeachMark3D.txt")
    for path, data in files.items():
        name = path.removeprefix(f"{info}/")
        if name != path and ("LICENSE" in name.upper() or "licenses/" in name):
            target = licences / "numpy" / name.removeprefix("licenses/")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    (out / "BeachMark3D.cmd").write_bytes(
        b'@echo off\r\nstart "" "%~dp0python\\pythonw.exe" -m beachmark3d.desktop %*\r\n'
    )


def build(out: Path, *, numpy: bool = False, python: Path | None = None, site: Path | None = None):
    site = site or Path(sysconfig.get_path("purelib"))
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"{out} is not empty")
    out.mkdir(parents=True, exist_ok=True)
    for name in ("install.ps1", "Install.cmd"):
        shutil.copy2(ROOT / "installer" / name, out)
    if python:
        carried_python(out, python, site)
    else:
        our_wheel(out)
        if numpy:
            numpy_wheel(out, site)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("-o", "--output", type=Path, required=True, help="a new or empty folder")
    kind = parser.add_mutually_exclusive_group()
    kind.add_argument("--numpy", action="store_true", help="put numpy beside the installer")
    kind.add_argument("--python", type=Path, help="carry the Python of this folder")
    parser.add_argument("--site", type=Path, help="where numpy is installed")
    args = parser.parse_args()
    build(args.output, numpy=args.numpy, python=args.python, site=args.site)
    size = sum(p.stat().st_size for p in args.output.rglob("*") if p.is_file())
    print(f"{args.output}: {size / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
