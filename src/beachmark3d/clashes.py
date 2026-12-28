"""Parts that run into each other, as the app's solids found them.

The search needs solids, which only the app builds. Here what it found is checked like any
other input and turned into reasons why the mechanism does not work.
"""

from __future__ import annotations

import math

import numpy as np

from . import names
from .model import Mechanism
from .results import Mode, NotAssessed, Suggestion

# Two printed parts each hold about 0.2 mm, so up to 0.4 mm of overlap between them can be
# the drawing or the printer. Deeper than this it is in the design.
LIMIT = 0.5  # mm
TITLE = "whether parts hit each other"
_UNTESTED = {
    "not_drawn": "it has no drawn shape",
    "open_mesh": "its mesh is not closed",
    "incomplete": "not all of its shape can be drawn",
    "too_long": "the search took too long, so whether it hits {} is not known",
}
_SCOPE = (
    "Parts were tested against each other as drawn, over one cycle. Not tested: parts fixed "
    "straight to each other, bending, play in the joints, and whatever is no part of the "
    "design, such as wires, tools or a wall."
)
KINDS = ("moving", "drawn", "fixed")


def judge(
    mech: Mechanism, data, samples: int = 1
) -> tuple[list[Mode], list[NotAssessed], list[str]]:
    """The clashes, what was not tested, and remarks, from the app's `clashes`: {found,
    untested, meshed}. None means that nothing tested the parts."""
    if data is None or (isinstance(data, dict) and data.get("failed") is True):
        # A search that was to be made and failed leaves the answer open. The command line
        # never searches, and says so beside its answer.
        why, unseen = (
            ("the search for parts that hit each other failed", "the app could not check")
            if data
            else (
                "the command line has no solids of the parts; open the design in the app",
                "only the app checks",
            )
        )
        gap = NotAssessed("parts", TITLE, why, works=True, minor=not data, unseen=unseen)
        return [], [gap], []
    try:
        found = [_record(mech, r) for r in _list(data["found"])]
        untested = [_unlooked(mech, r) for r in _list(data["untested"])]
        meshed = int(data["meshed"])
    except (KeyError, TypeError, ValueError, OverflowError) as error:
        raise ValueError(f"the clashes sent with the test cannot be read ({error!r})") from None
    # A pair that was given up counts against the verdict; a part with no shape is a remark.
    missed = [
        NotAssessed(part, TITLE, why, works=True, minor=not late) for part, why, late in untested
    ]
    notes = [_SCOPE]
    if meshed:
        notes.append("Teeth that mesh were not tested against each other for how they fit.")
    modes = []
    for records in _alike(mech, found):
        r = records[0]
        if r["kind"] != "fixed" and r["excess"] > LIMIT:
            modes.append(_mode(mech, r, len(records) - 1, samples))
        else:
            notes.append(_remark(mech, r, len(records) - 1))
    modes.sort(key=lambda m: (m.meet["drawn"], -m.figures["depth"][0]))
    return modes, missed, notes


def _list(value) -> list:
    if not isinstance(value, list) or len(value) > 2000:
        raise ValueError("a list was expected")
    return value


def _part(mech: Mechanism, name) -> str:
    if name not in mech.bodies:
        raise ValueError(f"there is no part {name}")
    return name


def _unlooked(mech: Mechanism, r: dict) -> tuple[str, str, bool]:
    """(part, why, whether it was one pair given up) for what the search did not look at."""
    late = r["why"] == "too_long"
    why = _UNTESTED[r["why"]]
    return _part(mech, r["part"]), why.format(_part(mech, r["other"])) if late else why, late


def _number(value) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise ValueError("a number was expected")
    return float(value)


def _point(value) -> np.ndarray:
    if len(_list(value)) != 3:
        raise ValueError("a point needs x, y and z")
    return np.array([_number(v) for v in value])


def _record(mech: Mechanism, r: dict) -> dict:
    if r["kind"] not in KINDS:
        raise ValueError(f"unknown kind {r['kind']}")
    depth, fit = _number(r["depth_mm"]), _number(r["fit_mm"])
    share = _number(r["share"])
    if depth <= 0 or fit < 0 or not 0 <= share < 1:
        raise ValueError("a depth or a place in the cycle is out of range")
    return {
        "a": _part(mech, r["a"]),
        "b": _part(mech, r["b"]),
        "kind": r["kind"],
        "always": bool(r["always"]),
        "depth": depth,
        # An overlap that the parts have all along does not count, only what comes on top.
        "excess": depth - fit,
        "share": share,
        "at": _number(r["at_value"]),
        "points": (_point(r["point_a"]), _point(r["point_b"])),
        "world": _point(r["world"]),
    }


def _alike(mech: Mechanism, found: list[dict]) -> list[list[dict]]:
    """Copies of a part that meet copies of another in the same way are said once."""
    groups: dict = {}
    for r in found:
        sources = sorted(mech.bodies[r[k]].source.split(":")[0] or r[k] for k in ("a", "b"))
        groups.setdefault((*sources, r["kind"], round(r["depth"], 1)), []).append(r)
    return [sorted(g, key=lambda r: r["share"]) for g in groups.values()]


def _moment(mech: Mechanism, r: dict) -> str:
    if r["always"]:
        return "all through the cycle"
    slides = mech.joints[mech.drive.joint].kind == "prismatic"
    unit = "mm" if slides else "deg"
    return f"at {r['at']:.0f} {unit}, {names.percent(r['share'])} into the cycle"


def _sentence(mech: Mechanism, r: dict, more: int, verb: str) -> str:
    a, b = names.plain(r["a"]), names.plain(r["b"])
    if r["kind"] == "moving":
        said = f"{names.cap(a)} {verb} {b} {_moment(mech, r)}, {_depth(r['depth'])} deep"
    else:
        said = f"{names.cap(a)} overlaps {b} in the drawn position, {_depth(r['depth'])} deep"
    if more:
        said += f" (and {more} more like it among the copies)"
    return said


def _depth(mm: float) -> str:
    return f"{mm:.1f} mm" if mm >= 0.095 else f"{mm:.2f} mm"


def _remark(mech: Mechanism, r: dict, more: int) -> str:
    said = _sentence(mech, r, more, "touches")
    if r["kind"] == "fixed":
        return f"{said}. They are held to each other, so this does not stop the motion."
    return f"{said}: within the {LIMIT} mm that drawing and printing give. Check the clearance."


def _mode(mech: Mechanism, r: dict, more: int, samples: int) -> Mode:
    a, b = r["a"], r["b"]
    moving = r["kind"] == "moving"
    slides = mech.joints[mech.drive.joint].kind == "prismatic"
    unit = "mm" if slides else "deg"
    where = "near x {:.0f}, y {:.0f}, z {:.0f} mm".format(*(r["world"] + 0.0))
    if moving:
        room = math.ceil((r["excess"] + LIMIT) * 2) / 2
        help_ = (
            f"Move {names.plain(a)} or {names.plain(b)} aside, or cut at least {room:g} mm of "
            "clearance into one of them where they meet"
        )
        if mech.drive.mode != "continuous" and not r["always"]:
            help_ += ", or end the sweep before they touch"
    else:
        help_ = "If this is not meant, the parts cannot be put together as drawn: move or trim one"
    title = f"hits {names.plain(b)}" if moving else f"overlaps {names.plain(b)} as drawn"
    found = _sentence(mech, r, more, "hits")
    return Mode(
        id=f"{a}|{b}.{r['kind']}.clash",
        where=a,
        part=a,
        kind="works",
        title=title,
        reserve=np.zeros(samples),
        cycles=np.zeros(samples),
        method="The solids of the parts as drawn, tested against each other over the motion.",
        figures={"depth": (r["depth"] / 1000, "mm")},
        say=found[0].lower() + found[1:],
        at=(r["at"] / 1000 if slides else math.radians(r["at"]), unit, mech.drive.joint)
        if moving and not r["always"]
        else None,
        fixes=[Suggestion(a, "move", None, None, "", help_)],
        said=f"{found}, {where}. {help_}.",
        meet={
            "drawn": not moving,
            "t": r["share"],
            "parts": [(a, r["points"][0] / 1000), (b, r["points"][1] / 1000)],
        },
    )
