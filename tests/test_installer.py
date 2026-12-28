"""The Windows installer. It is run with every place it writes to pointed at a test folder,
and with a file in place of the registry."""

import base64
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
spec = importlib.util.spec_from_file_location("installer_build", ROOT / "installer" / "build.py")
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)


def test_the_wheel_lists_its_files_and_their_hashes(tmp_path):
    with zipfile.ZipFile(build.our_wheel(tmp_path)) as wheel:
        names = wheel.namelist()
        record = next(n for n in names if n.endswith("/RECORD"))
        listed = [line.split(",") for line in wheel.read(record).decode().splitlines()]
        assert sorted(names) == sorted(line[0] for line in listed)
        for name, digest, size in listed:
            if name != record:
                data = wheel.read(name)
                wanted = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=")
                assert digest == f"sha256={wanted.decode()}" and int(size) == len(data)
        points = wheel.read(record.replace("RECORD", "entry_points.txt")).decode()
    assert "BeachMark3D = beachmark3d.desktop:main" in points
    assert "beachmark3d/web/static/index.html" in names


def test_a_folder_that_holds_something_is_left_alone(tmp_path):
    (tmp_path / "mine.txt").write_text("mine")
    with pytest.raises(SystemExit, match="not empty"):
        build.build(tmp_path)


# It makes an environment and installs into it, which takes some minutes.
@pytest.mark.skipif(
    sys.platform != "win32" or not os.environ.get("BEACHMARK3D_TRY_INSTALLER"),
    reason="set BEACHMARK3D_TRY_INSTALLER=1 to install and remove for real, in a test folder",
)
def test_it_installs_and_removes_itself(tmp_path):
    build.build(tmp_path / "setup", numpy=True)
    at = {n: tmp_path / n for n in ("prog dir", "menu", "desk", "data", "reg.json")}
    others = {
        "Software\\Classes\\.step\\OpenWithProgids": {"SomeCad.step": ""},
        "Software\\Classes\\.beach": {"(default)": "SomethingElse"},
    }
    at["reg.json"].write_text(json.dumps(others), encoding="utf-8")

    def run(script, *arguments):
        command = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script]
        places = ["-Dir", at["prog dir"], "-Data", at["data"], "-RegistryFile", at["reg.json"]]
        done = subprocess.run(
            [*command, *places, *arguments], capture_output=True, text=True, timeout=500
        )
        assert done.returncode == 0, done.stdout + done.stderr
        return json.loads(at["reg.json"].read_text(encoding="utf-8-sig"))

    entries = run(
        tmp_path / "setup" / "install.ps1", "-Offline", "-Desktop", "-Python",
        sys._base_executable, "-MenuDir", at["menu"], "-DesktopDir", at["desk"],
    )  # fmt: skip
    # Over itself, as an update.
    run(
        tmp_path / "setup" / "install.ps1", "-Offline", "-Python",
        sys._base_executable, "-MenuDir", at["menu"], "-DesktopDir", at["desk"],
    )  # fmt: skip
    assert not (at["prog dir"] / "python.old").exists()
    links = [at["menu"] / "BeachMark3D.lnk", at["desk"] / "BeachMark3D.lnk"]
    assert all(link.is_file() for link in links)
    command = entries["Software\\Classes\\BeachMark3D.beach\\shell\\open\\command"]["(default)"]
    program = Path(command.split('"')[1])
    assert program.is_file() and command.endswith('"%1"')
    # What another program had is still its own.
    assert entries["Software\\Classes\\.beach"]["(default)"] == "SomethingElse"
    assert set(entries["Software\\Classes\\.step\\OpenWithProgids"]) == {
        "SomeCad.step",
        "BeachMark3D.step",
    }
    apps = "Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\BeachMark3D"
    assert entries[apps]["DisplayName"] == "BeachMark3D" and entries[apps]["DisplayVersion"]

    assert run(at["prog dir"] / "install.ps1", "-Remove") == others
    assert not at["prog dir"].exists() and not any(link.exists() for link in links)
    assert at["data"].is_dir()  # the settings stay unless -Everything is given


RECORD = '{"word": "BeachMark3D install", "shortcuts": []}'


def remove(folder, lab):
    """Run the remover on `folder`, with everything else it may touch below `lab`."""
    script = ROOT / "installer" / "install.ps1"
    command = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script]
    places = ["-Remove", "-Dir", folder, "-RegistryFile", lab / "reg.json", "-Data", lab / "data"]
    return subprocess.run([*command, *places], capture_output=True, text=True, timeout=200)


def files_in(folder):
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())


@pytest.mark.skipif(sys.platform != "win32", reason="it runs the Windows remover")
@pytest.mark.parametrize("record", ['{"name": "some other program"}', '{"shortcuts": []}', "x"])
def test_a_folder_with_another_programs_record_is_not_touched(tmp_path, record):
    folder = tmp_path / "Other program"
    (folder / "python").mkdir(parents=True)
    for name in ("python/work.txt", "gearbox.beach", "install.ps1"):
        (folder / name).write_text("not ours", encoding="utf-8")
    (folder / "installed.json").write_text(record, encoding="utf-8")
    before = files_in(folder)
    done = remove(folder, tmp_path)
    assert done.returncode == 1 and "not installed" in done.stdout, done.stdout + done.stderr
    assert files_in(folder) == before and not (tmp_path / "reg.json").exists()


@pytest.mark.skipif(sys.platform != "win32", reason="it runs the Windows remover")
def test_removing_leaves_what_a_person_put_in_the_folder_and_names_it(tmp_path):
    folder = tmp_path / "BeachMark3D"
    (folder / "python" / "Lib").mkdir(parents=True)
    (folder / "my designs").mkdir()
    for name in ("python/Lib/a.py", "install.ps1", "icon.ico", "gearbox.beach", "my designs/b"):
        (folder / name).write_text("x", encoding="utf-8")
    (folder / "installed.json").write_text(RECORD, encoding="utf-8")
    done = remove(folder, tmp_path)
    assert done.returncode == 0, done.stdout + done.stderr
    assert files_in(folder) == ["gearbox.beach", "my designs/b"]
    assert "gearbox.beach" in done.stdout and "my designs" in done.stdout


@pytest.mark.skipif(sys.platform != "win32", reason="it runs the Windows remover")
def test_removing_a_folder_named_from_here_leaves_others_of_that_name_alone(tmp_path):
    """It moved to TEMP and then deleted whatever had the same name there."""
    ours, theirs = tmp_path / "here" / "My App", tmp_path / "temp" / "My App"
    for folder in (ours, theirs):
        folder.mkdir(parents=True)
    (ours / "installed.json").write_text(RECORD, encoding="utf-8")
    (theirs / "mine.txt").write_text("mine", encoding="utf-8")
    script = Path(__file__).parents[1] / "installer" / "install.ps1"
    command = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script]
    places = ["-Remove", "-Dir", "My App\\", "-RegistryFile", tmp_path / "reg.json"]
    done = subprocess.run(
        [*command, *places, "-Data", tmp_path / "data"],
        cwd=ours.parent,
        env={**os.environ, "TEMP": str(theirs.parent), "TMP": str(theirs.parent)},
        capture_output=True,
        text=True,
        timeout=200,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert (theirs / "mine.txt").is_file() and not ours.exists()


@pytest.mark.skipif(sys.platform != "win32", reason="it runs the Windows installer")
def test_an_update_that_fails_leaves_the_version_that_worked(tmp_path):
    setup, folder = tmp_path / "setup", tmp_path / "BeachMark3D"
    (setup / "python").mkdir(parents=True)
    shutil.copy2(ROOT / "installer" / "install.ps1", setup)
    (setup / "python" / "python.exe").write_text("not a program", encoding="utf-8")
    (folder / "python").mkdir(parents=True)
    (folder / "python" / "worked.txt").write_text("x", encoding="utf-8")
    (folder / "installed.json").write_text(RECORD, encoding="utf-8")
    command = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File"]
    places = ["-Dir", folder, "-RegistryFile", tmp_path / "reg.json", "-Data", tmp_path / "data"]
    menus = ["-MenuDir", tmp_path / "menu", "-DesktopDir", tmp_path / "desk"]
    done = subprocess.run(
        [*command, setup / "install.ps1", *places, *menus],
        capture_output=True,
        text=True,
        timeout=200,
    )
    assert done.returncode != 0, done.stdout
    assert files_in(folder / "python") == ["worked.txt"]
    assert not (folder / "python.old").exists()


def test_python_is_found_in_a_folder_with_letters_outside_the_code_page():
    script = (ROOT / "installer" / "install.ps1").read_text(encoding="utf-8")
    code = re.search(r'\$code = "(import sys,struct.*)"', script).group(1)
    named = "import sys; sys.base_prefix = 'D:/people/' + chr(0x141) + 'ukasz'; " + code
    done = subprocess.run(
        [sys.executable, "-c", named],
        env={**os.environ, "PYTHONIOENCODING": "cp1252"},
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr
