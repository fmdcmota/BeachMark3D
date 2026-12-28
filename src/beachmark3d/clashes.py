"""Parts that run into each other, as the app's solids found them.

The search needs solids, which only the app builds. Here what it found is checked like any
other input and turned into failures of their own kind.
"""

from __future__ import annotations

import math

import numpy as np

from . import names
from .model import Mechanism
from .results import Mode, NotAssessed, Ranking, Standing

# Two printed parts each hold about 0.2 mm, so up to 0.4 mm of overlap between them can be
# the drawing or the printer. Deeper than this it is in the design.
LIMIT = 0.5  # mm
TITLE = "whether parts hit each other"
_UNTESTED = {
    "not_drawn": "it has no drawn shape",
    "open_mesh": "its mesh is not closed",
    "incomplete": "not all of its shape can be drawn",
}
_SCOPE = (
    "Parts were tested against each other as drawn, over one cycle. Not tested: parts fixed "
    "straight to each other, bending, play in the joints, and whatever is no part of the "
    "design, such as wires, tools or a wall."
)
KINDS = ("moving", "drawn", "fixed")


def judge(mech: Mechanism, data) -> tuple[list[Mode], list[NotAssessed], list[str]]:
    """The failures, what was not tested, and remarks, from the app's `clashes`: {found,
    untested, meshed}. None means that nothing tested the parts."""
    if data is None or (isinstance(data, dict) and data.get("failed") is True):
        why = (
            "the search for them failed in the app"
            if data
            else "the command line has no solids of the parts; open the design in the app"
        )
        return [], [NotAssessed("parts", TITLE, why)], []
    try:
        found = [_record(mech, r) for r in _list(data["found"])]
        untested = [(_part(mech, r["part"]), _UNTESTED[r["why"]]) for r in _list(data["untested"])]
        meshed = int(data["meshed"])
    except (KeyError, TypeError, ValueError, OverflowError) as error:
        raise ValueError(f"the clashes sent with the test cannot be read ({error!r})") from None
    missed = [NotAssessed(part, TITLE, why) for part, why in untested]
    notes = [_SCOPE]
    if meshed:
        notes.append("Teeth that mesh were not tested against each other for how they fit.")
    modes = []
    for records in _alike(mech, found):
        r = records[0]
        if r["kind"] != "fixed" and r["excess"] > LIMIT:
            modes.append(_mode(mech, r, len(records) - 1))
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


def _mode(mech: Mechanism, r: dict, more: int) -> Mode:
    a, b = r["a"], r["b"]
    moving = r["kind"] == "moving"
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
    return Mode(
        id=f"{a}|{b}.{r['kind']}.clash",
        where=a,
        part=a,
        kind="clash",
        title=title,
        reserve=np.zeros(1),
        cycles=np.zeros(1),
        method="The solids of the parts as drawn, tested against each other over the motion.",
        figures={"depth": (r["depth"] / 1000, "mm")},
        said=f"{_sentence(mech, r, more, 'hits')}, {where}. {help_}.",
        meet={
            "drawn": not moving,
            "t": r["share"],
            "parts": [(a, r["points"][0] / 1000), (b, r["points"][1] / 1000)],
        },
    )


def put_first(ranking: Ranking, modes: list[Mode]) -> None:
    """A mechanism whose parts run into each other does not work, whatever wears or breaks."""
    if not modes:
        return
    ranking.standings[:0] = [
        Standing(m, lead_share=1.0, fail_share=1.0, reserve=(0, 0, 0), life=(0, 0, 0))
        for m in modes
    ]
    first = modes[0].said.split(", near ")[0]
    if modes[0].meet["drawn"]:
        verdict = f"Check the drawing first: {first[0].lower()}{first[1:]}. If that is not meant, "
        verdict += "it will not work."
    else:
        verdict = f"It will not work: {first[0].lower()}{first[1:]}."
    if len(modes) > 1:
        verdict += f" {len(modes) - 1} more like this."
    ranking.verdict = f"{verdict} With that put right: {ranking.verdict}"
    ranking.confidence = "clear"
    ranking.first_after = None
    ranking.close = False
