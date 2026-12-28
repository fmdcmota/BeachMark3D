"""What inputs and failures are called. The app, the printed report and the text all ask here,
so that one thing has one name."""

from __future__ import annotations

import math
import re

from .loadcase import LABELS

_WHOLE = {
    "duty.ambient": "room temperature",
    "duty.life": "running time wanted",
    "drive.effort": "motor torque or force",
    "drive.motor_torque": "motor torque",
    "drive.motor_force": "motor force",
    "drive.motor_speed": "motor speed with no load",
    "drive.motor_travel": "servo travel",
    "drive.static_friction": "starting friction factor",
    "drive.continuous_share": "continuous torque share",
    "drive.warm_up": "motor warm-up time",
    "drive.speed": "speed of the drive",
    "drive.stroke_time": "time for one stroke",
}
_MATERIAL = {
    "E": "stiffness",
    "nu": "Poisson's ratio",
    "ultimate": "breaking strength",
    "yield_strength": "yield strength",
    "fatigue_1e6": "fatigue strength at a million cycles",
    "fatigue_slope": "slope of the fatigue curve",
    "layer_ratio": "strength across printed layers",
    "max_temp": "highest service temperature",
    "pv_limit": "limit on pressure × speed",
    "pressure_limit": "pressure limit",
    "speed_limit": "speed limit",
    "conductivity": "heat conductivity",
}


def plain(name: str) -> str:
    """A name from a design as a person would write it. Copies count from 1, so that
    `planet_pin[0]` is "planet pin 1"."""
    name = re.sub(r"\[(\d+)\]", lambda m: f" {int(m[1]) + 1}", name)
    return name.replace("_", " ")


def percent(share: float) -> str:
    """A share of the samples, the same everywhere (and in text.js). What happened at all is
    never 0%, and 100% means every time. Halves go up."""
    if 0 < share < 0.005:
        return "<1%"
    if 0.995 <= share < 1:
        return ">99%"
    return f"{math.floor(100 * share + 0.5)}%"


def cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def _quantity(name: str) -> str:
    if name in _MATERIAL:
        return _MATERIAL[name]
    if name not in LABELS:
        return plain(name)
    label = re.sub(r" \([^)]*\)$", "", LABELS[name])  # what is in brackets explains the field
    return label[:1].lower() + label[1:]


def of_input(key: str) -> str:
    """An input as the setup calls it: "Rod, width across the pin hole boss"."""
    if key in _WHOLE:
        return cap(_WHOLE[key])
    where, _, what = key.rpartition(".")
    if where in ("", "load"):
        return cap(plain(what))
    if where.startswith(("joint.", "gear.", "belt.", "part.", "contact.")):
        where = where.partition(".")[2]
    return cap(f"{plain(where)}, {_quantity(what)}")


def of_failure(where: str, title: str, mode: str = "") -> str:
    """A failure with its place, each word said once: "Crank pin overheats"."""
    if mode.startswith("drive.") and mode != "drive.jam":
        return cap(title)
    # A title may hold the name as the design writes it, as in "rear_axle_r cracks".
    title = re.sub(rf"(?<![\w\[]){re.escape(where)}(?![\w\[])", lambda _: plain(where), title)
    place, what = plain(where).split(), title.removeprefix("bearing surface ").split()
    copy = [place.pop()] if len(place) > 1 and place[-1].isdigit() and "[" in where else []
    same = min(len(place), len(what))
    while same and [w.lower() for w in place[-same:]] != [w.lower() for w in what[:same]]:
        same -= 1
    return cap(" ".join(place + copy + what[same:]))


_CHECK_NAMES = {
    "drive.stall": "Motor strength",
    "drive.start": "Starting",
    "drive.speed": "Motor speed",
    "drive.travel": "Motor travel",
    "drive.gearbox": "Motor's gearbox",
    "drive.jam": "Friction lock",
    "motion.range": "Range of motion",
    "motion.output": "Output",
}
_CHECK_KINDS = {"mesh": "{} teeth", "fit": "{} play", "drives_back": "{} holding"}


def of_check(where: str, title: str, mode: str) -> str:
    """What is looked at, for the list of whether it works, whichever way it came out."""
    if mode in _CHECK_NAMES:
        return _CHECK_NAMES[mode]
    kind = mode.rsplit(".", 1)[-1]
    if kind in _CHECK_KINDS:
        return cap(_CHECK_KINDS[kind].format(plain(where)))
    return of_failure(where, title, mode)
