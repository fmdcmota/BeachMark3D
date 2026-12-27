"""Everything the app asks for, as one function with no state.

The files of a design come in as text, are written to a temporary folder and read by the
same readers as the command line uses. Every answer is a JSON-ready dict.
"""

from __future__ import annotations

import base64
import binascii
import io
import json
import re
import sys
import tempfile
import tomllib
import traceback
import zipfile
from contextlib import contextmanager
from pathlib import Path

from .. import loadcase as loadcases
from .. import measure, partdown, report
from ..api import InputError, analyse_mechanism, read_design
from ..kinematics import SolveError
from ..library import Library
from ..model import Gap, Mechanism
from ..sampling import NameClash
from . import scene
from .edits import edits

SAMPLES = Path(__file__).parent / "samples"
_TITLES = {
    "slider_crank": (
        "Slider crank press",
        "A crank and rod push a ram against a load. A good first look.",
    ),
    "hinged_lid": (
        "Hinged lid",
        "A printed lid on two pins, swung open and shut by a motor while a cord drags on it.",
    ),
    "geared_winch": (
        "Geared winch",
        "A motor turns a small gear and a big one, which wind a cord that lifts 3 kg.",
    ),
}
_STEPS = 72
_PREVIEW_STEPS = 64  # positions only; fewer would need two solver strides for each step
_MOST_FILES = 500
_MOST_TEXT = 32 * 1024 * 1024  # characters, all files of one design
_DESIGN_FILE = re.compile(r"\.(asm|part)(\.txt)?$|\.(json|toml)$", re.IGNORECASE)
_ASSEMBLY = re.compile(r"\.asm(\.txt)?$", re.IGNORECASE)
_RESERVED = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"}
_RESERVED |= {f"{p}{i}" for p in ("COM", "LPT") for i in "0123456789¹²³"}
_LOADCASE_KEYS = frozenset(
    "drive duty load no_external_load gravity joint gear contact part".split()
)


def handle(action: str, payload: dict) -> dict:
    """Do one thing that the app asks. Never raises: a failure is an answer too."""
    try:
        todo = _ACTIONS.get(action)
        if todo is None:
            raise InputError(f"there is no action '{action}'")
        if not isinstance(payload, dict):
            raise InputError("the request must be an object {...}")
        return {"ok": True, **todo(payload)}
    except loadcases.LoadCaseError as error:
        return _refusal(str(error).split(":\n")[0], error.errors)
    except SizeError as error:
        return {**_refusal(str(error)), "field": error.field}
    except InputError as error:
        message = str(error)
        return _refusal(message.split(":\n")[0] if error.problems else message, error.problems)
    except (partdown.PartdownError, NameClash) as error:
        return _refusal(str(error))
    except SolveError as error:
        return _refusal(f"the mechanism cannot be solved: {error}")
    except Exception as error:
        traceback.print_exc(file=sys.stderr)
        return _refusal(
            f"Something went wrong inside BeachMark3D ({type(error).__name__}). "
            "The details are in the window that runs it."
        )


class SizeError(InputError):
    """A size that no part can have. `field` says which one."""

    def __init__(self, message: str, part: str, param: str):
        super().__init__(message)
        self.field = {"part": part, "param": param}


def _refusal(message: str, problems: list[str] | None = None) -> dict:
    return {"ok": False, "error": message, "problems": list(problems or [])}


# Files


def _safe(name) -> str:
    """A file name that stays inside the folder it is written to, with '/' between folders."""
    if not isinstance(name, str):
        raise InputError("a file name must be text")
    slashed = name.replace("\\", "/")
    parts = [p for p in slashed.split("/") if p not in ("", ".")]
    bad = not parts or slashed.startswith("/") or ".." in parts
    bad = bad or any(
        re.search(r'[<>:"|?*\x00-\x1f]', p)
        or p.rstrip(" .") != p
        or p.split(".")[0].rstrip(" ").upper() in _RESERVED
        for p in parts
    )
    if bad:
        raise InputError(
            f"the file name {name!r} cannot be used; use a plain name such as 'main.asm.txt' "
            "or 'parts/arm.part.txt'"
        )
    return "/".join(parts)


def _files(payload: dict) -> dict[str, str]:
    given = payload.get("files")
    if not isinstance(given, dict) or not given:
        raise InputError("no files were given; add the .asm.txt file and its parts")
    if len(given) > _MOST_FILES:
        raise InputError(f"that is more than {_MOST_FILES} files; give only the design")
    out, taken = {}, set()
    for name, text in given.items():
        safe = _safe(name)
        if not isinstance(text, str):
            raise InputError(f"{safe} must be given as text")
        if safe.lower() in taken:
            raise InputError(f"two files are called {safe}; rename one of them")
        taken.add(safe.lower())
        out[safe] = text
    if sum(map(len, out.values())) > _MOST_TEXT:
        raise InputError("the files are too large to be a design")
    return out


@contextmanager
def _folder(files: dict[str, str]):
    """The files on disk for as long as they are read. Errors name them, not the folder."""
    with tempfile.TemporaryDirectory(prefix="beachmark-") as temp:
        root = Path(temp).resolve()
        for name, text in files.items():
            try:
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).write_text(text, encoding="utf-8", newline="")
            except (OSError, UnicodeError) as error:
                raise InputError(f"the file {name} cannot be used; rename it") from error
        try:
            yield root
        except (InputError, partdown.PartdownError) as error:
            message = str(error)
            for shown in (str(root), temp):
                message = message.replace(f"{shown}\\", "").replace(f"{shown}/", "")
                message = message.replace(shown, "the upload")
            if message == str(error):
                raise
            raise InputError(message, getattr(error, "problems", None)) from error


def _mains(files: dict[str, str]) -> list[str]:
    found = [n for n in files if _ASSEMBLY.search(n)]
    return found or [n for n in files if n.lower().endswith(".json")]


def _main(files: dict[str, str], asked) -> tuple[str, list[str]]:
    mains = _mains(files)
    if asked:
        name = _safe(asked)
        if name not in files:
            raise InputError(f"there is no file called {name} among those given")
        return name, mains
    if not mains:
        raise InputError("none of the files is an assembly; add the .asm.txt file")
    if len(mains) == 1:
        return mains[0], mains
    # An assembly that another one uses is not the whole design.
    used = set()
    for name in mains:
        folder = name.rpartition("/")[0]
        for inner in re.findall(r'assembly\(\s*"([^"]+)"', files[name]):
            path = f"{folder}/{inner}" if folder else inner
            used |= {path, f"{path}.txt"}
    whole = [n for n in mains if n not in used]
    if len(whole) == 1:
        return whole[0], mains
    raise InputError("there are several assemblies; say which one to open", mains)


def _params(payload: dict) -> dict:
    given = payload.get("params") or {}
    if not isinstance(given, dict) or not all(isinstance(v, dict) for v in given.values()):
        raise InputError('params must look like {"crank": {"throw": "19 mm"}}')
    out: dict = {}
    for use, changes in given.items():
        # A copy such as bolt[1] is changed through the use that made it.
        out.setdefault(re.sub(r"\[\d+\]$", "", use), {}).update(changes)
    return {use: changes for use, changes in out.items() if changes}


def _read(folder: Path, main: str, params: dict, shapes: bool) -> Mechanism:
    if _ASSEMBLY.search(main):
        return partdown.read(folder / main, params=params, shapes=shapes)
    if params:
        raise InputError(f"the parameters of {main} cannot be changed")
    return read_design(folder / main)


@contextmanager
def _design(payload: dict, shapes: bool = False):
    """(mechanism, folder, main, mains) for the files in `payload`."""
    files = _files(payload)
    main, mains = _main(files, payload.get("main"))
    params = _params(payload)
    with _folder(files) as folder:
        mech = _read(folder, main, params, shapes)
        _check_sizes(mech, folder, main, params)
        yield mech, folder, main, mains


def _check_sizes(mech: Mechanism, folder: Path, main: str, params: dict) -> None:
    """Refuse a changed size at or below zero where the design has one above it. Angles,
    and sizes whose stated range reaches down to the value, are left alone."""
    low = []
    for use, changes in params.items():
        body = mech.bodies.get(use)
        for name in changes if body else ():
            value = body.params.get(name)
            if value is None or value.unit == "deg" or value.nominal > 0:
                continue
            label, least, _ = body.param_info.get(name, ("", None, None))
            if least is None or least > 0 or value.nominal < least:
                low.append((use, name, label or name))
    if not low:
        return
    designed = partdown.read(folder / main, shapes=False).bodies
    for use, name, label in low:
        value = designed[use].params.get(name)
        if value is not None and value.nominal > 0:
            raise SizeError(f"{label} of {use.replace('_', ' ')} must be above zero", use, name)


# The draft load case


def _is_loadcase(text: str) -> bool:
    """Whether a .toml file is meant as a load case. One that cannot be read may be."""
    try:
        return not _LOADCASE_KEYS.isdisjoint(tomllib.loads(text.removeprefix("\ufeff")))
    except (tomllib.TOMLDecodeError, RecursionError):
        return True


def _given_loadcase(folder: Path, main: str) -> tuple[Path | None, str]:
    """The load case file among those given, or why none of several was taken."""
    tomls = [
        p
        for p in sorted(folder.rglob("*.toml"))
        if _is_loadcase(p.read_text(encoding="utf-8", errors="replace"))
    ]
    if len(tomls) <= 1:
        return next(iter(tomls), None), ""
    beside = (folder / main).parent
    named = [p for p in tomls if "loadcase" in re.sub(r"[\W_]", "", p.stem.lower())]
    near = [p for p in named if p.parent == beside]
    for choice in ([p for p in near if p.name == "loadcase.toml"], near, named):
        if len(choice) == 1:
            return choice[0], ""
    names = ", ".join(p.relative_to(folder).as_posix() for p in tomls)
    return None, (
        f"There are several .toml files ({names}), so none was used. Keep one, or name one "
        "loadcase.toml."
    )


def _draft(mech: Mechanism, folder: Path, main: str) -> tuple[dict, list, list, list[str]]:
    """The load case to start from, notes on where it comes from, what to ask, and what
    was wrong with the load case files given."""
    given, problem = _given_loadcase(folder, main)
    problems = [problem] if problem else []
    if given:
        try:
            return scene.clean(loadcases.read(given)), [], [], []
        except loadcases.LoadCaseError as error:
            name = given.relative_to(folder).as_posix()
            problems = [f"{name} was not used: {why}" for why in error.errors]
    try:
        found = measure.suggest(mech)
        return found.loadcase, found.notes, found.asks, problems
    except Exception:  # a guess that fails leaves the questions
        traceback.print_exc(file=sys.stderr)
    return {}, [], _asks(mech), problems


def _asks(mech: Mechanism) -> list[dict]:
    asks = [
        ("drive.joint", "Which joint does the motor drive?"),
        ("drive.speed", "How fast does it run?"),
        ("duty.life", "How many hours should it last?"),
        ("load", "What pushes or pulls on it? Add a load, or say that there is none."),
    ]
    asks += [
        (f"joint.{name}.type", f"What is at {name}: a pin, a slide, a bearing or something else?")
        for name, joint in mech.joints.items()
        if joint.kind != "fixed"
    ]
    return [{"path": path, "question": question} for path, question in asks]


def _motion(mech: Mechanism, table) -> dict:
    mech.drive = loadcases.drive_from(mech, table)
    motion, turns = scene.kinematics(mech, _PREVIEW_STEPS)
    return scene.motion_json(mech, motion, turns)


def _preview(mech: Mechanism, draft: dict) -> dict | None:
    table = draft.get("drive")
    if not isinstance(table, dict) or "joint" not in table:
        return None
    if "speed" not in table and not ("sweep" in table and "stroke_time" in table):
        return None
    try:
        return _motion(mech, table)
    except (loadcases.LoadCaseError, SolveError) as error:
        why = "; ".join(getattr(error, "errors", [str(error)]))
        mech.gaps.append(Gap("motion", why, "there is no preview of the motion"))
        return None


# Actions


def _open(payload: dict) -> dict:
    with _design(payload, shapes=True) as (mech, folder, main, mains):
        draft, notes, asks, problems = _draft(mech, folder, main)
        mech.gears.update(loadcases.gear_meshes(mech, draft))
        motion = _preview(mech, draft)
        design = scene.design(mech, main, mains, Library.load())
        design["motion"] = motion
        sizes = loadcases.joint_sizes(mech, draft)
        for joint in design["joints"]:
            joint["measured"] = sizes.get(joint["name"])
    return scene.clean(
        {
            "design": design,
            "draft": draft,
            "draft_notes": notes,
            "asks": asks,
            "schema": loadcases.schema(),
            "problems": problems,
        }
    )


def _move(payload: dict) -> dict:
    table = payload.get("drive")
    if not isinstance(table, dict):
        raise InputError("give the drive: a joint, and a speed or a sweep with a stroke_time")
    data = payload.get("loadcase")
    # Without a load case the gears are guessed, and guessing needs the shapes.
    files = payload.get("files")
    guess = not isinstance(data, dict) and isinstance(files, dict)
    guess = guess and not any(
        str(n).lower().endswith(".toml") and _is_loadcase(str(text)) for n, text in files.items()
    )
    with _design(payload, shapes=guess) as (mech, folder, main, _):
        data = data if isinstance(data, dict) else _draft(mech, folder, main)[0]
        mech.gears.update(loadcases.gear_meshes(mech, data))
        motion = _motion(mech, table)
    return scene.clean({"motion": motion})


def _analysed(payload: dict):
    loadcase = payload.get("loadcase")
    if not isinstance(loadcase, dict):
        raise InputError("there is no load case to test with; fill in the form first")
    samples = payload.get("samples", 400)
    if type(samples) is not int or not 100 <= samples <= 5000:
        raise InputError("samples must be a whole number from 100 to 5000")
    masses = payload.get("masses") or {}
    if not isinstance(masses, dict):
        raise InputError("masses must be an object {part: {...}}")
    with _design(payload) as (mech, folder, _, _):
        return analyse_mechanism(
            mech, loadcase, samples=samples, steps=_STEPS, folder=folder, masses=masses
        )


def _run(payload: dict) -> dict:
    ctx, ranking = _analysed(payload)
    mech, motion = ctx.mech, ctx.motion
    turns = max(1, round(motion.period / mech.drive.period))
    modes = [s.mode for s in ranking.standings]
    found = report.to_dict(ctx, ranking)
    result = _strict(found)
    return {
        "report": result,
        # Written now, so that the saved report is this test and not another one.
        "html": report.to_html(found),
        "edits": [edits(c, payload["loadcase"], mech) for c in result["changes"]],
        **scene.clean(
            {
                "motion": scene.motion_json(mech, motion, turns),
                "loads": scene.loads_json(mech, motion),
                "places": scene.places(mech, motion, modes),
            }
        ),
    }


def _strict(result: dict) -> dict:
    """The report as it is, with null for any number that JSON cannot hold."""
    return json.loads(json.dumps(result), parse_constant=lambda _: None)


def _toml(payload: dict) -> dict:
    loadcase = payload.get("loadcase")
    if not isinstance(loadcase, dict):
        raise InputError("there is no load case to write")
    try:
        return {"text": loadcases.to_toml(loadcase)}
    except ValueError as error:
        raise InputError(str(error)) from error


def folder_files(design: Path) -> tuple[dict[str, str], str]:
    """The design files in the folder of `design` and below, and its name among them."""
    design = Path(design).resolve()
    if not design.is_file():
        raise InputError(f"there is no file {design}")
    root = design.parent
    found = [design]
    for path in sorted(root.rglob("*")):
        hidden = any(p.startswith(".") for p in path.relative_to(root).parts)
        if path != design and not hidden and _DESIGN_FILE.search(path.name) and path.is_file():
            found.append(path)
        if len(found) == _MOST_FILES:
            break
    files = {}
    for path in found:
        try:
            if path.stat().st_size <= 2 * 1024 * 1024:
                files[path.relative_to(root).as_posix()] = path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError) as error:
            if path == design:
                raise InputError(f"cannot read {design.name}: {error}") from error
    if design.name not in files:
        raise InputError(f"{design.name} is too large to be a design")
    return files, design.name


def _samples(payload: dict) -> dict:
    out = []
    for ident, (title, blurb) in _TITLES.items():
        files, main = folder_files(SAMPLES / ident / "main.asm.txt")
        out.append(
            {
                "id": ident,
                "title": title,
                "blurb": blurb,
                "files": files,
                "main": main,
                "loadcase": loadcases.read(SAMPLES / ident / "loadcase.toml"),
            }
        )
    return {"samples": out}


def _unpack(payload: dict) -> dict:
    name, data = payload.get("name") or "the zip", payload.get("data")
    try:
        archive = zipfile.ZipFile(io.BytesIO(base64.b64decode(data, validate=True)))
    except (TypeError, ValueError, binascii.Error, zipfile.BadZipFile) as error:
        raise InputError(f"{name} is not a zip file that can be opened") from error
    files, total = {}, 0
    with archive:
        for entry in archive.infolist():
            # Other files are passed over before their names are judged.
            if entry.is_dir() or not _DESIGN_FILE.search(entry.filename):
                continue
            folders = entry.filename.replace("\\", "/").split("/")
            if any(p not in (".", "..") and p.startswith((".", "__MACOSX")) for p in folders):
                continue
            safe = _safe(entry.filename)
            total += entry.file_size
            if total > _MOST_TEXT or len(files) >= _MOST_FILES:
                raise InputError(f"{name} holds too much to be a design")
            try:
                files[safe] = archive.read(entry).decode("utf-8-sig")
            except UnicodeDecodeError as error:
                raise InputError(f"{safe} is not UTF-8 text; save it again as UTF-8") from error
            except (RuntimeError, NotImplementedError, zipfile.BadZipFile, OSError) as error:
                raise InputError(f"{safe} in {name} cannot be unpacked") from error
    if not files:
        raise InputError(f"there are no .asm or .part files in {name}")
    return {"files": files}


_ACTIONS = {
    "samples": _samples,
    "unpack": _unpack,
    "open": _open,
    "move": _move,
    "run": _run,
    "toml": _toml,
}
