"""Everything the app asks for, as one function. Only the tests under way are kept (see jobs.py).

The files of a design come in as text, are written to a temporary folder and read by the
same readers as the command line uses. Every answer is a JSON-ready dict.
"""

from __future__ import annotations

import base64
import binascii
import io
import json
import math
import platform
import re
import sys
import tempfile
import tomllib
import traceback
import zipfile
from contextlib import contextmanager
from functools import partial
from pathlib import Path

import numpy

from .. import (
    __version__,
    broke,
    build,
    crash,
    dynamics_run,
    experiments,
    measure,
    motors,
    numbers,
    partdown,
    play,
    project,
    report,
    shifting,
    standard,
    sweep,
)
from .. import loadcase as loadcases
from ..api import (
    InputError,
    SizeError,
    analyse_mechanism,
    check_sizes,
    judge_motors,
    read_design,
    shape_mark,
    size_params,
    sized,
)
from ..cad import design as cad
from ..cad import update
from ..checks import jam
from ..kinematics import SolveError
from ..library import Library
from ..model import Gap, Mechanism
from ..sampling import NameClash
from . import jobs, kept, scene, stress
from .edits import edits, place

SAMPLES = Path(__file__).parent / "samples"
_TITLES = {
    "skateboard": (
        "Skateboard",
        "A rider stands, carves, pumps and lands: eight 608 bearings, two trucks and a deck.",
    ),
    "automatic_gearbox": (
        "Automatic gearbox",
        "A car's three speed automatic: two planetary sets, three clutch packs and a band.",
    ),
    "walking_leg": (
        "Walking leg",
        "A crank swings six links, and the foot draws a long flat step.",
    ),
    "planetary_gearbox": (
        "Planetary gearbox",
        "A small gear motor turns three printed planets, 3 to 1, against a load.",
    ),
    "scissor_lift": (
        "Scissor lift",
        "A lead screw folds two stages of arms and lifts 3 kg of parts.",
    ),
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
# What a mechanism is shown at before a speed is typed. The places are the same at any speed.
_LOOK_SPEED, _LOOK_STROKE = "15 rpm", "4 s"
_LOOK_MOST = 40  # moving joints: more take too long to follow just to look at
_MOST_FILES = 500
_MOST_TEXT = 32 * 1024 * 1024  # characters, all files of one design
_DESIGN_FILE = re.compile(r"\.(asm|part)(\.txt)?$|\.(json|toml|mesh)$", re.IGNORECASE)
_ASSEMBLY = re.compile(r"\.asm(\.txt)?$", re.IGNORECASE)
_RESERVED = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"}
_RESERVED |= {f"{p}{i}" for p in ("COM", "LPT") for i in "0123456789¹²³"}
_LOADCASE_KEYS = frozenset(
    (
        "drive duty load no_external_load gravity joint gear contact spring part size "
        "measured pair case clutch shift target"
    ).split()
)


def _own_materials() -> object:
    """The materials of one's own that this computer keeps."""
    from ..desktop import state  # it starts the server, which needs this module

    return kept.get(state.data_folder(), "materials")


def handle(action: str, payload: dict) -> dict:
    """Do one thing that the app asks. Never raises: a failure is an answer too."""
    try:
        todo = _ACTIONS.get(action)
        if todo is None:
            raise InputError(f"there is no action '{action}'")
        if not isinstance(payload, dict):
            raise InputError("the request must be an object {...}")
        if isinstance(payload.get("loadcase"), dict):
            own = standard.with_own(payload["loadcase"], _own_materials())
            payload = {**payload, "loadcase": own}
        return {"ok": True, **todo(payload)}
    except jobs.Stopped:
        return {**_refusal("the test was stopped"), "stopped": True}
    except loadcases.LoadCaseError as error:
        return _refusal(str(error).split(":\n")[0], error.errors)
    except experiments.Refused as error:
        return _refusal(str(error))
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
        lines = crash.lines_of(error)
        crash.note(lines, [action])
        return {
            **_refusal("Something went wrong inside BeachMark3D. Your setup is kept."),
            "crash": {**crash.about(), "lines": lines},
        }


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
    return read_design(folder / main, shapes, params)


@contextmanager
def _design(payload: dict, shapes: bool = False):
    """(mechanism, folder, main, mains) for the files in `payload`."""
    files = _files(payload)
    main, mains = _main(files, payload.get("main"))
    params = _params(payload)
    with _folder(files) as folder:
        mech = _read(folder, main, params, shapes)
        check_sizes(mech, params, lambda: partdown.read(folder / main, shapes=False))
        yield mech, folder, main, mains


# The draft load case


def _is_loadcase(text: str) -> bool:
    """Whether a .toml file is meant as a load case. One that cannot be read may be."""
    try:
        return not _LOADCASE_KEYS.isdisjoint(tomllib.loads(text.removeprefix("\ufeff")))
    except (tomllib.TOMLDecodeError, RecursionError):
        return True


def _given_loadcase(folder: Path, main: str) -> tuple[Path | None, str]:
    """The load case file among those given, and what to say about the choice: why none of
    several was taken, or which one a saved setup was taken over."""
    tomls = [
        p
        for p in sorted(folder.rglob("*.toml"))
        if _is_loadcase(p.read_text(encoding="utf-8", errors="replace"))
    ]
    if len(tomls) <= 1:
        return next(iter(tomls), None), ""
    beside = (folder / main).parent
    # A setup saved from the app is newer work than the load case it may lie beside.
    saved = [p for p in tomls if p.parent == beside and p.stem.endswith(" setup")]
    if len(saved) == 1:
        older = beside / "loadcase.toml"
        if older not in tomls:
            return saved[0], ""
        said = f"{older.relative_to(folder).as_posix()} was not used: the setup saved from the "
        return saved[0], said + f"app, {saved[0].name}, lies beside it and was taken instead."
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


def _file_sizes(folder: Path, main: str) -> tuple[dict, list[str]]:
    """The sizes that the load case file changes, or why they cannot be used."""
    given, _ = _given_loadcase(folder, main)
    if not given:
        return {}, []
    try:
        table = loadcases.read(given).get("size")
    except loadcases.LoadCaseError:
        return {}, []  # the draft says so
    if table is None or table == {}:
        return {}, []
    try:
        if not _ASSEMBLY.search(main):
            raise InputError(f"[size]: the parameters of {main} cannot be changed")
        return size_params(sized(folder / main, table), table), []
    except InputError as error:
        name = given.relative_to(folder).as_posix()
        return {}, [f"{name}: the sizes were not used: {why}" for why in error.problems or [error]]


def _draft(mech: Mechanism, folder: Path, main: str) -> tuple[dict, list, list, list[str]]:
    """The load case to start from, notes on where it comes from, what to ask, and what
    was wrong with the load case files given."""
    given, problem = _given_loadcase(folder, main)
    problems = [problem] if problem else []
    if given:
        try:
            table = loadcases.read(given)
            # The sizes are kept with the design (see `_file_sizes`), and the app weighs
            # the drawn parts itself.
            table.pop("size", None)
            table.pop("measured", None)
            return scene.clean(table), [], [], problems
        except loadcases.LoadCaseError as error:
            name = given.relative_to(folder).as_posix()
            problems = [f"{name} was not used: {why}" for why in error.errors]
    try:
        found = measure.suggest(mech)
        return found.loadcase, found.notes, found.asks, problems
    except Exception as error:  # a guess that fails leaves the questions
        traceback.print_exc(file=sys.stderr)
        crash.note(crash.lines_of(error), ["draft the setup"])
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


def _motion(mech: Mechanism, table, steps: int = _PREVIEW_STEPS) -> dict:
    mech.drive = loadcases.drive_from(mech, table)
    motion, turns = scene.kinematics(mech, steps)
    return scene.motion_json(mech, motion, turns)


def _preview(mech: Mechanism, draft: dict) -> dict | None:
    table = draft.get("drive")
    if not isinstance(table, dict) or "joint" not in table:
        return None
    if "speed" not in table and not ("sweep" in table and "stroke_time" in table):
        return _look(mech, table)
    try:
        return _motion(mech, table)
    except (loadcases.LoadCaseError, SolveError) as error:
        why = "; ".join(getattr(error, "errors", [str(error)]))
        mech.gaps.append(Gap("motion", why, "there is no preview of the motion"))
        return None


def _look(mech: Mechanism, table: dict) -> dict | None:
    """The motion at a stand-in speed, to look at before a speed has been typed.

    The places of the parts do not depend on the speed. It is marked "looking", and the
    mechanism is left without a drive, so that nothing else takes the speed for given.
    """
    joint = mech.joints.get(table["joint"]) if isinstance(table["joint"], str) else None
    if joint is None or joint.kind == "fixed":
        return None
    if sum(j.kind != "fixed" for j in mech.joints.values()) > _LOOK_MOST:
        return None  # opening a large assembly must not wait for it
    given, sweep = mech.drive, table.get("sweep")
    if sweep is None and joint.limit is not None:
        unit, scale = ("mm", 1e-3) if joint.kind == "prismatic" else ("deg", math.pi / 180)
        sweep = [f"{v / scale} {unit}" for v in joint.limit]
    if sweep is not None:
        stand_in = {"sweep": sweep, "stroke_time": _LOOK_STROKE}
    elif joint.kind == "revolute":
        stand_in = {"speed": _LOOK_SPEED}
    else:
        return None
    try:
        return _motion(mech, {"joint": joint.name} | stand_in) | {"looking": True}
    except (loadcases.LoadCaseError, SolveError):
        return None  # a stand-in need not suit every mechanism
    finally:
        mech.drive = given


# Actions


def _open(payload: dict) -> dict:
    with _design(payload, shapes=True) as (mech, folder, main, mains):
        draft, notes, asks, problems = _draft(mech, folder, main)
        mech.gears.update(loadcases.gear_meshes(mech, draft))
        design = scene.design(mech, main, mains, Library.load())
        shifting.engage_from(mech, draft, draft.get("drive"))  # after the joints are listed
        motion = _preview(mech, draft)
        if mech.imported:
            design.update(scene.imported(mech))
        design["motion"] = motion
        design["missing"] = _missing(mech, main)
        sizes = loadcases.joint_sizes(mech, draft)
        for joint in design["joints"]:
            joint["measured"] = sizes.get(joint["name"])
        # Asked for when files are opened; after that the app says which sizes it wants.
        asked = {}
        if payload.get("sizes"):
            asked["sizes"], unused = _file_sizes(folder, main)
            problems = problems + unused
    return scene.clean(
        {
            "design": design,
            "draft": draft,
            "draft_notes": notes,
            "asks": asks,
            "schema": loadcases.schema(),
            "problems": problems,
            **asked,
        }
    )


def _missing(mech: Mechanism, main: str) -> list[dict]:
    """The files the design asks for and was not given, with what cannot be had without each."""
    ending = ".txt" if main.lower().endswith(".txt") else ""
    out = []
    for name, bodies in mech.missing.items():
        joints = [
            n
            for n, joint in mech.joints.items()
            if joint.kind != "fixed" and not {joint.parent, joint.child}.isdisjoint(bodies)
        ]
        file = name if name.lower().endswith(".txt") else name + ending
        out.append({"file": file, "parts": bodies, "joints": joints})
    return out


def _move(payload: dict) -> dict:
    table = payload.get("drive")
    if not isinstance(table, dict):
        raise InputError("give the drive: a joint, and a speed or a sweep with a stroke_time")
    # The search for clashes asks for finer steps than the picture needs.
    steps = payload.get("steps", _PREVIEW_STEPS)
    if type(steps) is not int or not _PREVIEW_STEPS <= steps <= 720:
        raise InputError(f"steps must be a whole number from {_PREVIEW_STEPS} to 720")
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
        shifting.engage_from(mech, data, data.get("drive"))
        motion = _motion(mech, table, steps)
    return scene.clean({"motion": motion})


def _analysed(payload: dict, job: jobs.Job | None = None):
    loadcase = payload.get("loadcase")
    if not isinstance(loadcase, dict):
        raise InputError("there is no load case to test with; fill in the form first")
    samples = payload.get("samples", 400)
    if type(samples) is not int or not 100 <= samples <= 5000:
        raise InputError("samples must be a whole number from 100 to 5000")
    masses = payload.get("masses") or {}
    if not isinstance(masses, dict):
        raise InputError("masses must be an object {part: {...}}")
    if job:
        job.tell(0, "Reading the design")
    with _design(payload) as (mech, folder, main, _):
        return analyse_mechanism(
            mech,
            loadcase,
            samples=samples,
            steps=_STEPS,
            folder=folder,
            masses=masses,
            shapes=lambda: _read(folder, main, _params(payload), True),
            clashes=job.clashes if job and payload.get("clashes_later") else payload.get("clashes"),
            tell=job.tell if job else None,
        )


def _jam(payload: dict) -> dict:
    """What happens if something blocks the output (see checks/jam.py)."""
    data, masses = _given_setup(payload), payload.get("masses") or {}
    if not isinstance(masses, dict):
        raise InputError("masses must be an object {part: {...}}")
    with _design(payload) as (mech, folder, main, _):
        found = jam.look(
            mech,
            data,
            folder=folder,
            masses=masses,
            shapes=lambda: _read(folder, main, _params(payload), True),
        )
    return {"jam": scene.clean(found)}


def _broke(payload: dict, ask: bool = True) -> dict:
    """What the test has to say to something that broke (see broke.py)."""
    data, masses = _given_setup(payload), payload.get("masses") or {}
    if not isinstance(masses, dict):
        raise InputError("masses must be an object {part: {...}}")
    with _design(payload) as (mech, folder, main, _):
        if not ask:
            return broke.form(mech, data)
        low = payload.get("low")
        if not isinstance(low, int | float):
            raise InputError("say how long it had run when it broke")
        found = broke.ask(
            mech,
            data,
            str(payload.get("where")),
            str(payload.get("how")),
            float(low),
            folder=folder,
            masses=masses,
            shapes=lambda: _read(folder, main, _params(payload), True),
        )
    return {"broke": scene.clean(found)}


def _play(payload: dict) -> dict:
    """How loose the output is, new and worn (see play.py)."""
    data, masses = _given_setup(payload), payload.get("masses") or {}
    if not isinstance(masses, dict):
        raise InputError("masses must be an object {part: {...}}")
    hours = payload.get("hours")
    if hours is not None and not isinstance(hours, int | float):
        raise InputError("hours must be a number")
    with _design(payload) as (mech, folder, main, _):
        found = play.look(
            mech,
            data,
            hours,
            folder=folder,
            masses=masses,
            shapes=lambda: _read(folder, main, _params(payload), True),
        )
    return {"play": scene.clean(found)}


def _motors(payload: dict) -> dict:
    """The table of motors, each judged on this machine where the setup allows it."""
    loadcase = payload.get("loadcase")
    masses = payload.get("masses") or {}
    if not isinstance(masses, dict):
        raise InputError("masses must be an object {part: {...}}")
    found = {"rows": motors.listed(), "why": "Open a design to see how each would do on it."}
    if isinstance(loadcase, dict):
        try:
            with _design(payload) as (mech, folder, _, _):
                found = judge_motors(mech, loadcase, folder=folder, masses=masses)
        except InputError as error:
            problems = error.problems or [str(error)]
            found |= {"why": "Fill in the setup first.", "problems": problems[:3]}
    return scene.clean(found)


def _dynamics(payload: dict) -> dict:
    """The machine followed through time: a run-up, or something landing on it."""
    loadcase, asked = payload.get("loadcase"), payload.get("dynamics")
    if not isinstance(loadcase, dict) or not isinstance(asked, dict):
        raise InputError("fill in the setup first")
    masses = payload.get("masses") or {}
    if not isinstance(masses, dict):
        raise InputError("masses must be an object {part: {...}}")
    name = _named(payload)
    job = jobs.job(name) if name else None
    try:
        with _design(payload) as (mech, folder, main, _):
            found = dynamics_run.run(
                mech,
                loadcase,
                asked,
                folder=folder,
                masses=masses,
                shapes=lambda: _read(folder, main, _params(payload), True),
                tell=job.tell if job else None,
            )
    finally:
        if job:
            jobs.done(name)
    return _strict(found)


def _parts_table(payload: dict) -> dict:
    return {"parts": standard.listed()}


def _parts_search(payload: dict) -> dict:
    """Which bearings of the parts table last long enough at a joint of this design."""
    loadcase, joint = _given_setup(payload), payload.get("joint")
    hours, bore = payload.get("hours"), payload.get("bore")
    masses = payload.get("masses") or {}
    if not isinstance(joint, str) or not isinstance(masses, dict):
        raise InputError("name the joint")
    if not isinstance(hours, int | float) or not isinstance(bore, int | float | None):
        raise InputError("give the hours and the bore as numbers")
    with _design(payload) as (mech, folder, _, _):
        found = standard.search(
            mech, loadcase, joint, hours, bore=bore, folder=folder, masses=masses
        )
    return scene.clean(found)


def _materials(payload: dict) -> dict:
    own = payload.get("own")
    if own is None:
        own = _own_materials()
    if not isinstance(own, list | None):
        raise InputError("materials of your own must be a list")
    return standard.materials(own)


def _gauge(payload: dict) -> dict:
    return standard.gauge()


def _named(payload: dict) -> str | None:
    """The page's word for a test."""
    name = payload.get("job")
    return name if isinstance(name, str) and 0 < len(name) <= 64 else None


def _run(payload: dict) -> dict:
    name = _named(payload)
    if name is None:
        return _tested(payload, None)
    try:
        return _tested(payload, jobs.job(name))
    finally:
        jobs.done(name)


def _progress(payload: dict) -> dict:
    job = jobs.known(_named(payload) or "")
    return job.ask() if job else {"share": None, "words": ""}


def _stop(payload: dict) -> dict:
    name = _named(payload)
    if name:
        jobs.job(name).stopped = True  # kept for a test that has not arrived yet
    return {}


def _found(payload: dict) -> dict:
    name = _named(payload)
    if name:
        jobs.job(name).found(payload.get("clashes"))
    return {}


def _tested(payload: dict, job: jobs.Job | None) -> dict:
    ctx, ranking = _analysed(payload, job)
    if job:
        job.tell(1.0, "Writing the report")
    mech, motion = ctx.mech, ctx.motion
    turns = max(1, round(motion.period / mech.drive.period))
    modes = [m for c in ranking.works.checks for m in (c.mode, *c.also)]
    modes += [s.mode for s in ranking.standings]
    found = report.to_dict(ctx, ranking)
    result = _strict(found)
    return {
        "report": result,
        # Written now, so that the saved report is this test and not another one.
        "html": report.to_html(found),
        "page": report.one_page(found),
        "edits": [edits(c, payload["loadcase"], mech) for c in result["changes"]],
        **scene.clean(
            {
                "motion": scene.motion_json(mech, motion, turns),
                "loads": scene.loads_json(mech, motion),
                "places": scene.places(mech, motion, modes),
            }
        ),
    }


def _stress(payload: dict) -> dict:
    """The stresses of one part under the loads of one moment."""
    name = _named(payload)
    job = jobs.job(name) if name else None
    try:
        with _design(payload) as (mech, folder, _, _):
            return stress.stresses(
                mech, folder, payload, job.tell if job else lambda share, words: None
            )
    finally:
        if name:
            jobs.done(name)


def _gears(payload: dict) -> dict:
    """Every gear of the shift table, tested one after another (see `shifting.every_gear`)."""
    data, masses = _given_setup(payload), payload.get("masses") or {}
    if not isinstance(masses, dict):
        raise InputError("masses must be an object {part: {...}}")
    name = _named(payload)
    job = jobs.job(name) if name else None
    try:
        with _design(payload) as (mech, folder, main, _):
            rows = shifting.every_gear(
                mech,
                data,
                folder=folder,
                masses=masses,
                shapes=lambda: _read(folder, main, _params(payload), True),
                tell=job.tell if job else None,
            )
    finally:
        if name:
            jobs.done(name)
    return scene.clean({"rows": rows})


def _sweep_vars(payload: dict) -> dict:
    """What can be changed over a range in the design and setup given."""
    data = _given_setup(payload)
    with _design(payload) as (mech, *_):
        return {"variables": sweep.variables(mech, data)}


def _sweep_shapes(payload: dict) -> dict:
    """The drawn shape of every part at other sizes, for the page to weigh. Much quicker than
    opening the design, which also measures a setup and moves the mechanism."""
    with _design(payload, shapes=True) as (mech, _, main, mains):
        bodies = scene.design(mech, main, mains, Library.load())["bodies"]
    keep = ("name", "part", "shape", "shape_complete", "placement")
    return scene.clean({"bodies": [{k: b[k] for k in keep} for b in bodies]})


def _given_setup(payload: dict) -> dict:
    data = payload.get("loadcase")
    if not isinstance(data, dict):
        raise InputError("there is no load case to test with; fill in the form first")
    return data


def _numbers(given) -> dict:
    if not isinstance(given, dict) or len(given) > 2:
        raise InputError('at must look like {"rod.thick": 12}')
    if not all(isinstance(v, int | float) and math.isfinite(v) for v in given.values()):
        raise InputError("the values to test must be numbers")
    return {str(k): float(v) for k, v in given.items()}


def _sweep_point(payload: dict) -> dict:
    """One point of a sweep: the machine tested at typical values with `at` put in."""
    data, at = _given_setup(payload), _numbers(payload.get("at"))
    masses = payload.get("masses") or {}
    if not isinstance(masses, dict):
        raise InputError("masses must be an object {part: {...}}")
    files = _files(payload)
    main, _ = _main(files, payload.get("main"))
    params = _params(payload)
    with _folder(files) as folder:

        def design(sizes: dict, shapes: bool):
            return _read(folder, main, sizes, shapes)

        listed = sweep.variables(design(params, False), data)
        found = sweep.point(
            design, data, at, listed, params=params, folder=folder, masses=masses, steps=_STEPS
        )
    return {"point": found}


def _number_ends(payload: dict) -> dict:
    """The lowest reserve with one input at each end of its range."""
    data, key = _given_setup(payload), str(payload.get("key", ""))
    masses = payload.get("masses") or {}
    if not isinstance(masses, dict):
        raise InputError("masses must be an object {part: {...}}")
    files = _files(payload)
    main, _ = _main(files, payload.get("main"))
    params = _params(payload)
    with _folder(files) as folder:
        given = {"steps": _STEPS, "folder": folder, "masses": masses}
        return numbers.ends(
            lambda: _read(folder, main, params, False),
            data,
            key,
            shapes=lambda: _read(folder, main, params, True),
            **given,
        )


def _sweep_read(payload: dict) -> dict:
    """What the points of a sweep or a map say: nothing is tested here."""
    points = payload.get("points")
    variable = payload.get("variable")
    try:
        if payload.get("materials"):
            return sweep.compare(points, str(payload["materials"]))
        if payload.get("up"):
            across, up = payload["across"], payload["up"]
            return {"sentence": sweep.map_sentence(points, across, up)}
        points = [p for p in points if variable["key"] in p["at"]]
        out = sweep.summary(points, variable)
        out["table"] = sweep.table(points, variable)
        out["csv"] = sweep.to_csv(out["table"])
        search = payload.get("search")
        if search:
            low, high = float(search["low"]), float(search["high"])
            goal = float(search.get("goal", sweep.GOAL))
            if not (low < high and goal > 0):
                raise InputError("give two limits, the lower first, and a reserve above zero")
            want = "largest" if search.get("want") == "largest" else "smallest"
            only = search.get("only") or None
            key = variable["key"]
            out["next"] = sweep.nearer(points, key, low, high, goal, want, only)
            if out["next"] is None:
                out["answer"] = sweep.best(points, variable, low, high, goal, want, only)
    except (KeyError, TypeError, ValueError) as error:
        raise InputError(f"the points of the sweep cannot be read ({error})") from error
    return out


def _strict(result: dict) -> dict:
    """The report as it is, with null for any number that JSON cannot hold."""
    return json.loads(json.dumps(result), parse_constant=lambda _: None)


def _toml(payload: dict) -> dict:
    loadcase = payload.get("loadcase")
    if not isinstance(loadcase, dict):
        raise InputError("there is no load case to write")
    sizes = _params({"params": payload.get("sizes")})
    measured = payload.get("measured") or {}
    if measured and payload.get("files"):
        measured = _marked(payload, measured)
    data = {**loadcase, **({"size": sizes} if sizes else {})}
    data |= {"measured": measured} if measured else {}
    try:
        text = loadcases.to_toml(data)
    except ValueError as error:
        raise InputError(str(error)) from error
    return {"text": _heading(payload.get("run"), bool(measured)) + text}


def _marked(payload: dict, measured: dict) -> dict:
    """Each weight with a mark of the shape it was taken from (see `api.shape_mark`)."""
    with _design(payload, shapes=True) as (mech, *_):
        marks = {name: shape_mark(mech.bodies.get(name)) for name in measured}
    return {n: {**t, "shape": marks[n]} if marks[n] else t for n, t in measured.items()}


def _heading(run, measured: bool) -> str:
    """Comment lines that say how to run a saved setup outside the app."""
    if not isinstance(run, dict):
        return ""
    design, setup = (re.sub(r"[\x00-\x1f\x7f]", " ", str(run.get(k, ""))) for k in ("main", "name"))
    lines = [
        "The same test from the command line, in the folder of the design:",
        f'  beachmark run "{design}" "{setup}" --samples {int(run.get("samples", 1000))}',
    ]
    if measured:
        lines.append("[measured] is what the drawn parts weigh at these sizes. A part whose shape")
        lines.append("is changed afterwards is not weighed from it, and the run says so.")
    return "".join(f"# {line}\n" for line in lines) + "\n"


def _changed_parts(payload: dict) -> dict:
    """A zip of the design files with the changed sizes written into their source."""
    files = _files(payload)
    main, _ = _main(files, payload.get("main"))
    params = _params(payload)
    if not params:
        raise InputError("no sizes of the parts have been changed")
    if not _ASSEMBLY.search(main):
        raise InputError(f"the parameters of {main} cannot be changed")
    new = place(files, main, params)
    # The files are only handed out if, read on their own, they give the same design.
    with _folder(files) as before, _folder(new) as after:
        want = _drawn(_read(before, main, params, True), main)
        got = _drawn(_read(after, main, {}, True), main)
    if want != got:
        other = {b["name"] for b in want["bodies"] if b not in got["bodies"]}
        why = f" ({', '.join(sorted(other))} would come out differently)" if other else ""
        raise InputError(
            "The new values cannot be put into the files without changing something else"
            f"{why}. Change them by hand."
        )
    # A setup that changes sizes would change them a second time.
    kept = {n: t for n, t in new.items() if not (n.lower().endswith(".toml") and _sets_sizes(t))}
    return {"data": _zipped(kept)}


def _drawn(mech: Mechanism, main: str) -> dict:
    design = scene.clean(scene.design(mech, main, [main], Library.load()))
    # How the sizes got there is not part of what the design is.
    bodies = [{k: v for k, v in b.items() if k != "resized"} for b in design["bodies"]]
    return {"bodies": bodies, "joints": design["joints"]}


def _sets_sizes(text: str) -> bool:
    try:
        return "size" in tomllib.loads(text.removeprefix("\ufeff"))
    except (tomllib.TOMLDecodeError, RecursionError):
        return False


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
            if path.stat().st_size <= (16 if path.suffix == ".mesh" else 2) * 1024 * 1024:
                # Line ends are kept, so that changed parts differ only in their values.
                files[path.relative_to(root).as_posix()] = path.read_bytes().decode("utf-8-sig")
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


def _text(payload: dict) -> tuple[str, str]:
    name, text = payload.get("name"), payload.get("text")
    if not isinstance(name, str) or not name:
        raise InputError("give the name of the file")
    if name.lower().endswith(cad.NATIVE):
        raise InputError(cad.SAVE_AS)
    if not isinstance(text, str) or not text:
        raise InputError(f"{name} is empty")
    return name, text


def _mates(payload: dict) -> tuple[str, str] | None:
    """The (name, text) of the file the SolidWorks macro wrote, where one was given."""
    given = payload.get("mates")
    if given is None:
        return None
    if not isinstance(given, dict) or not all(
        isinstance(given.get(k), str) for k in ("name", "text")
    ):
        raise InputError("mates must be the mates file: {name, text}")
    if len(given["text"]) > _MOST_TEXT:
        raise InputError("the mates file is too large")
    return given["name"], given["text"]


def _macro(payload: dict) -> dict:
    path = Path(__file__).resolve().parents[1] / "solidworks" / "beachmark3d-mates.swb"
    # SolidWorks' editor expects the line ends of Windows, however this copy was installed.
    text = path.read_text(encoding="ascii")
    return {"name": path.name, "text": text.replace("\n", "\r\n")}


def _import_list(payload: dict) -> dict:
    return scene.clean(cad.list_step(*_text(payload)))


def _import(payload: dict) -> dict:
    name, text = _text(payload)
    leave_out = payload.get("leave_out") or []
    if not isinstance(leave_out, list) or not all(isinstance(n, str) for n in leave_out):
        raise InputError("leave_out must be a list of the names of parts")
    job = _named(payload)
    try:
        mech, files, parts = cad.read_step(
            name, text, leave_out, jobs.job(job).tell if job else None, mates=_mates(payload)
        )
    finally:
        if job:
            jobs.done(job)
    if len(files) > _MOST_FILES or sum(map(len, files.values())) > _MOST_TEXT:
        raise InputError("the assembly is too large; leave out parts that do not matter")
    return {
        "files": files,
        "main": next(iter(files)),
        "notes": mech.imported["remarks"],
        "parts": parts,
    }


def _decide(payload: dict) -> dict:
    files = _files(payload)
    main, _ = _main(files, payload.get("main"))
    ground = payload.get("ground") or ""
    if not isinstance(ground, str):
        raise InputError("ground must be the name of a part")
    with _folder(files) as folder:
        mech = read_design(folder / main)
    if not mech.imported:
        raise InputError(f"{main} was not imported from a STEP file")
    gone = payload.get("leave_out") or []
    if not isinstance(gone, list) or not all(isinstance(n, str) for n in gone):
        raise InputError("leave_out must be a list of the names of parts")
    drawn = {b.drawing for b in mech.bodies.values()}
    if gone:
        cad.leave_out(mech, gone)
        ground = "" if ground in gone else ground
    cad.settle(mech, ground, payload.get("answers") or {})
    # The mesh files that only the left-out parts used go with them.
    unused = drawn - {b.drawing for b in mech.bodies.values()}
    folder = main.rpartition("/")[0]
    unused = {f"{folder}/{n}" if folder else n for n in unused if n}
    files = {n: t for n, t in files.items() if n not in unused}
    return {"files": {**files, main: cad.to_text(mech)}, "loose": cad.loose(mech)}


def _reimport(payload: dict) -> dict:
    """A newer STEP file over an imported design: what the person did is kept."""
    name, text = _text(payload)
    files = _files({"files": payload.get("files")})
    main, _ = _main(files, payload.get("main"))
    leave_out = payload.get("leave_out")
    matches = payload.get("matches") or {}
    if leave_out is not None and (
        not isinstance(leave_out, list) or not all(isinstance(n, str) for n in leave_out)
    ):
        raise InputError("leave_out must be a list of the names of parts")
    if not isinstance(matches, dict) or not all(isinstance(v, str) for v in matches.values()):
        raise InputError("matches must be an object {old name: new name}")
    case = payload.get("loadcase")
    job = _named(payload)
    try:
        with _folder(files) as folder:
            saved, _ = _given_loadcase(folder, main)
            if not isinstance(case, dict):
                case = loadcases.read(saved) if saved else {}
            new, made, found = update.update(
                folder / main, name, text, case, leave_out, matches,
                jobs.job(job).tell if job else None, _mates(payload),
            )  # fmt: skip
            saved = saved and saved.relative_to(folder).as_posix()
    finally:
        if job:
            jobs.done(job)
    beside = main.rpartition("/")[0]
    made = {f"{beside}/{n}" if beside else n: t for n, t in made.items()}
    # The setup file that lay with the design says the same under the new names.
    if saved:
        made[saved] = loadcases.to_toml(found["loadcase"])
    if len(made) > _MOST_FILES or sum(map(len, made.values())) > _MOST_TEXT:
        raise InputError("the assembly is too large; leave out parts that do not matter")
    return scene.clean(
        {
            "files": made,
            "main": main,
            **found,
            "notes": new.imported["remarks"],
            "loose": cad.loose(new),
        }
    )


def _design_zip(payload: dict) -> dict:
    return {"data": _zipped(_files(payload))}


def _zipped(files: dict[str, str]) -> str:
    held = io.BytesIO()
    with zipfile.ZipFile(held, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in files.items():
            archive.writestr(name, text.encode("utf-8"))
    return base64.b64encode(held.getvalue()).decode("ascii")


def _project_save(payload: dict) -> dict:
    try:
        data = project.save(payload, _files(payload))
    except project.ProjectError as error:
        raise InputError(str(error)) from error
    return {"data": base64.b64encode(data).decode("ascii")}


def _project_open(payload: dict) -> dict:
    try:
        held, files = project.unpack(project.from_base64(payload.get("data")), _safe)
    except project.ProjectError as error:
        raise InputError(str(error)) from error
    return {"project": held, "files": _files({"files": files})}


def _experiment(payload: dict) -> dict:
    """What the readings of an experiment at home say (see experiments.py)."""
    kind, readings = payload.get("kind"), payload.get("readings")
    a, b = payload.get("a"), payload.get("b")
    if kind not in ("friction", "wear") or not isinstance(readings, dict):
        raise InputError("give the kind of experiment, friction or wear, and its readings")
    if not isinstance(a, str) or not isinstance(b, str):
        raise InputError("give the two materials")
    return experiments.evaluate(kind, a, b, readings, Library.load())


def _about(payload: dict) -> dict:
    return {
        "version": __version__,
        "python": platform.python_version(),
        "numpy": numpy.__version__,
    }


_ACTIONS = {
    "build": build.web_write,
    "build_motion": build.web_motion,
    "build_reopen": build.web_reopen,
    "build_starters": build.web_starters,
    "about": _about,
    "solidworks_macro": _macro,
    "import_list": _import_list,
    "import": _import,
    "decide": _decide,
    "reimport": _reimport,
    "design_zip": _design_zip,
    "project_save": _project_save,
    "project_open": _project_open,
    "samples": _samples,
    "unpack": _unpack,
    "open": _open,
    "move": _move,
    "run": _run,
    "gears": _gears,
    "motors": _motors,
    "play": _play,
    "broke": _broke,
    "broke_places": partial(_broke, ask=False),
    "dynamics": _dynamics,
    "jam": _jam,
    "parts_table": _parts_table,
    "parts_search": _parts_search,
    "materials": _materials,
    "gauge": _gauge,
    "progress": _progress,
    "stop": _stop,
    "clashes": _found,
    "toml": _toml,
    "experiment": _experiment,
    "changed_parts": _changed_parts,
    "sweep_vars": _sweep_vars,
    "sweep_shapes": _sweep_shapes,
    "sweep_point": _sweep_point,
    "number_ends": _number_ends,
    "sweep_read": _sweep_read,
    "stress": _stress,
}
