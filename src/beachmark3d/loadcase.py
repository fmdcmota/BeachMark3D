"""Reads the load case: the TOML file that says what the CAD source cannot know.

The tables `INTERFACES`, `MEMBERS`, `GEAR_SIZES` and `CONTACT_SIZES` below list every
size and option a joint, part, gear or contact accepts. All of them are optional here;
a check that needs a missing one says so.

Two more tables say which design the rest belongs to. `[size.<part>]` changes parameters of
a part, as `thick = "10 mm"`, before anything is read from the design (see `api.sized`).
`[measured.<part>]` holds the volume, centre of mass and inertia of a drawn shape, which
the app writes so that the command line weighs the parts as the app did.

Every problem in the file is collected and reported at once. Nothing is added to the
mechanism unless the whole file is good.
"""

from __future__ import annotations

import copy
import difflib
import json
import math
import re
import tomllib
from dataclasses import replace
from pathlib import Path

import numpy as np

from . import experiments, shifting, standard, targets, units
from .checks import belt, spring
from .kinematics import CORE_PITCHES, design_lead, own_nuts, screw_lead
from .library import Library
from .model import (
    GROUND,
    Contact,
    Drive,
    Duty,
    Gap,
    GearMesh,
    Interface,
    Load,
    Mechanism,
    Member,
    Origin,
    Output,
    Value,
)


class LoadCaseError(ValueError):
    """The load case cannot be used. `errors` lists every problem found."""

    def __init__(self, path, errors: list[str]):
        self.errors = errors
        count = f"{len(errors)} problem{'s' if len(errors) != 1 else ''}"
        super().__init__(f"{count} in {path}:\n" + "\n".join(f"  - {e}" for e in errors))


_L, _F, _N = units.LENGTH, units.FORCE, units.NONE
_WEAR_RATE = units.parse_unit("mm3/N/m")[1]
_H = units.parse_unit("W/m2/K")[1]
_INERTIA = units.parse_unit("kg*m2")[1]
_SPEEDS = {True: units.SPIN, False: units.SPEED}  # keyed by "the drive turns"
_ACCELERATION = (1, 0, -2, 0, 0)

# A size is name: (dimensions, sign, meaning). Sign is "+", "0+" (zero allowed), "1+" (1 or more)
# or "any".
# An option is name: allowed words, or None for any word.
_WEAR_LIMIT = (_L, "+", "wear depth at which it has failed")
_FRICTION = {"friction": (_N, "0+", "friction coefficient, if you know better than the table")}
_RUBBING = _FRICTION | {
    "wear_rate": (_WEAR_RATE, "0+", "wear rate, such as '2e-5 mm3/N/m'"),
    "wear_limit": _WEAR_LIMIT,
}
_COOL = (_H, "+", "heat lost to the air, such as '10 W/m2/K'")
_PRINT_LOSS = (_L, "0+", "what printing takes off the drawn clearance")
_MEASURED_ON = ("drawing", "parts")  # where the clearance was taken from

INTERFACES = {
    "plain_pin": {
        "sizes": {
            "d": (_L, "+", "pin diameter"),
            "length": (_L, "+", "length of the bush that the pin bears on"),
            "thrust_od": (_L, "+", "outside diameter of the face that takes the thrust"),
            "thrust_id": (_L, "0+", "inside diameter of that face"),
            "clearance": (_L, "0+", "diametral clearance"),
            "print_loss": _PRINT_LOSS,
            "side": (_L, "+", "width of each side of a double support"),
            "gap": (_L, "0+", "gap between the bush and each support"),
            "h": _COOL,
        },
        "roles": ("pin", "bush"),
        "options": {
            "support": ("single", "double"),
            "pin_fixed_to": ("parent", "child"),
            "clearance_of": _MEASURED_ON,
        },
    },
    "slider": {
        "sizes": {
            "width": (_L, "+", "width of the sliding faces"),
            "length": (_L, "+", "guided length"),
            "clearance": (_L, "0+", "play across the guide, both sides together"),
            "print_loss": _PRINT_LOSS,
            "h": _COOL,
        },
        "roles": ("runner", "rail"),
        "options": {"clearance_of": _MEASURED_ON},
    },
    "rolling_bearing": {
        "sizes": {
            "C": (_F, "+", "dynamic load rating from the catalogue"),
            "C0": (_F, "+", "static load rating from the catalogue"),
            "f0": (_N, "+", "bearing geometry factor f0 from the catalogue"),
            "d": (_L, "+", "bore diameter"),
        },
        "roles": (),
        "options": {"element": ("ball", "roller")},
    },
    "power_screw": {
        "sizes": {
            "d": (_L, "+", "thread outside diameter"),
            "lead": (_L, "+", "travel per turn"),
            "pitch": (_L, "+", "thread pitch"),
            "length": (_L, "+", "engaged length of the nut"),
            "free_length": (_L, "+", "unsupported length of the screw"),
            "end_factor": (_N, "+", "buckling end condition factor"),
            "imperfection": (_N, "0+", "Eurocode 3 imperfection factor: how far from straight"),
        },
        "roles": ("screw", "nut"),
        "options": {"must_hold": ("yes", "no")},
    },
    "screw": {
        "sizes": {
            "d": (_L, "+", "thread diameter"),
            "pitch": (_L, "+", "thread pitch"),
            "length": (_L, "+", "engaged length of thread"),
            "preload": (_F, "0+", "tightening force in each screw"),
            "count": (_N, "+", "number of screws"),
            "thread_factor": (_N, "1+", "fatigue stress factor of the thread"),
            "thread_friction": (_N, "+", "friction in the threads while tightening"),
            "clamp_friction": (_N, "+", "friction between the clamped parts"),
        },
        "roles": ("screw", "nut"),
        "options": {"pull": ("positive", "negative")},
    },
    "ball_joint": {
        "sizes": {
            "d": (_L, "+", "ball diameter"),
            "swing": (units.ANGLE, "+", "largest tilt of the stem the socket allows"),
            "pull_out": (_F, "+", "force that pulls the ball out of the socket"),
            "wear_rate": _RUBBING["wear_rate"],
            "wear_limit": _WEAR_LIMIT,
        },
        "roles": ("ball", "socket"),
        "options": {"lubrication": None},
    },
    "press_fit": {
        "sizes": {
            "d": (_L, "+", "shaft diameter"),
            "hub_od": (_L, "+", "outside diameter of the hub"),
            "length": (_L, "+", "length of the fit"),
            "interference": (_L, "0+", "diametral interference"),
            "relaxation": (_N, "+", "share of the grip kept after creep, 1 for none lost"),
            "roughness_shaft": (_L, "0+", "roughness depth Rz of the shaft"),
            "roughness_hub": (_L, "0+", "roughness depth Rz of the bore of the hub"),
        },
        "roles": ("shaft", "hub"),
        "options": {},
    },
}
# Each kind takes only what its checks or the solver read.
for _kind in ("plain_pin", "slider", "power_screw"):
    INTERFACES[_kind]["sizes"] |= _RUBBING
for _kind in ("rolling_bearing", "press_fit"):
    INTERFACES[_kind]["sizes"] |= _FRICTION
for _kind in ("plain_pin", "slider", "power_screw", "press_fit"):
    INTERFACES[_kind]["options"]["lubrication"] = None

# The joint kinds each interface type can sit on. A cam contact ("rides") is not limited:
# it is reported as not assessed.
_TURNS = ("revolute", "cylindrical", "ball", "pin_slot")
_FITS = {
    "plain_pin": (_TURNS, "a joint that turns"),
    "rolling_bearing": (_TURNS, "a joint that turns"),
    "slider": (("prismatic", "cylindrical", "pin_slot"), "a joint that slides"),
    "ball_joint": (("ball",), "a ball joint"),
    "power_screw": (("revolute", "cylindrical", "prismatic"), "a joint that turns or slides"),
    "screw": (("fixed",), "a fixed joint"),
    "press_fit": (("fixed",), "a fixed joint"),
}
_MOTION = {
    "fixed": "is fixed",
    "revolute": "only turns",
    "prismatic": "only slides",
    "cylindrical": "turns and slides",
    "ball": "only turns",
    "pin_slot": "turns and slides",
}
_USE = {
    "fixed": ("press_fit", "screw"),
    "revolute": ("plain_pin", "rolling_bearing"),
    "prismatic": ("slider",),
    "cylindrical": ("plain_pin", "slider"),
    "ball": ("plain_pin",),
    "pin_slot": ("plain_pin", "slider"),
}

# "type" already says what kind of interface it is, so the bearing's kind is written
# "element" and stored under "type", the name the bearing check reads.
_STORED_AS = {"element": "type"}
_SURFACE = (_N, "+", "fatigue strength factor for the surface finish")
_FINISH = ("ground", "machined", "hot_rolled")
_PLUS_MINUS = re.compile(r"\+/-|\+-|±")
_LAYER_FACTOR = (_N, "+", "strength across the printed layers over strength along them")

# A printed part that is not solid (see `infill.py`).
_INFILL = {
    "infill": (_N, "0+", "share of the inside that is filled, such as 20%; left out: solid"),
    "walls": (_N, "+", "number of walls round a part that is not solid"),
    "line_width": (_L, "+", "width of one wall line"),
}
MEMBERS = {
    "link": {
        "sizes": {
            "width": (_L, "+", "width of the bar"),
            "thickness": (_L, "+", "thickness of the bar"),
            "d": (_L, "+", "diameter, for a round bar"),
            "eye_width": (_L, "+", "width across the eye around a pin hole"),
            "edge": (_L, "+", "material between the pin hole and the end of the part"),
            "k_across": (_N, "+", "buckling length factor out of the plane"),
            "imperfection": (_N, "0+", "Eurocode 3 imperfection factor: how far from straight"),
            "eye_stress_factor": (_N, "1+", "stress concentration at the pin hole"),
            "surface_factor": _SURFACE,
            "layer_factor": _LAYER_FACTOR,
            **_INFILL,
        },
        "options": {"finish": _FINISH},
    },
    "shaft": {
        "sizes": {
            "d": (_L, "+", "shaft diameter"),
            "stress_factor": (_N, "1+", "stress concentration factor"),
            "surface_factor": _SURFACE,
            "layer_factor": _LAYER_FACTOR,
            **_INFILL,
        },
        "options": {"finish": _FINISH},
    },
    "shape": {
        "sizes": {
            "thickness": (_L, "+", "thickness of the eyes"),
            "eye_width": (_L, "+", "width across the eye around a pin hole"),
            "edge": (_L, "+", "material between the pin hole and the end of the part"),
            "eye_stress_factor": (_N, "1+", "stress concentration at the pin hole"),
            "imperfection": (_N, "0+", "Eurocode 3 imperfection factor: how far from straight"),
            "bend_factor": (_N, "1+", "raises the stress at bends and steps"),
            "hole_factor": (_N, "1+", "raises the stress at a hole, for cracking"),
            "surface_factor": _SURFACE,
            "layer_factor": _LAYER_FACTOR,
            **_INFILL,
        },
        "options": {"finish": _FINISH},
    },
}
GEAR_OPTIONS = {"hand": ("right", "left"), "must_hold": ("yes", "no")}
GEAR_SIZES = {
    "teeth_a": (_N, "+", "teeth on the gear at joint_a"),
    "teeth_b": (_N, "+", "teeth on the gear at joint_b"),
    "module": (_L, "+", "gear module"),
    "pressure_angle": (units.ANGLE, "+", "pressure angle"),
    "face_width": (_L, "+", "face width"),
    "helix_angle": (units.ANGLE, "any", "helix of gear a: 0 spur, + right hand, - left hand"),
    "worm_diameter": (_L, "+", "pitch diameter of the worm, which makes gear a a worm"),
    "backlash": (_L, "0+", "how much thinner than standard the two teeth are together"),
    "fillet_factor": (_N, "1+", "stress concentration at the tooth root"),
    "h": _COOL,
} | _RUBBING
CONTACT_SIZES = {
    "force": (_F, "+", "force between cam and follower"),
    "r1": (_L, "+", "radius of the cam at the contact"),
    "r2": (_L, "any", "radius of the follower, negative if hollow"),
    "width": (_L, "+", "width of the contact"),
    "cycles_per_turn": (_N, "+", "contacts per cycle"),
}


_SERVO_SPEED = re.compile(r"\s*(\d*\.?\d+)\s*s(?:ec)?\s*/\s*60\s*(?:deg|°)\s*")
MOST_FORCE = 1e9  # N, or N m for a moment; far past any machine, and the sums overflow later


def _key(name: str) -> str:
    return name if re.fullmatch(r"[A-Za-z0-9_-]+", name) else f'"{name}"'


def _any_key(kinds: dict, *more: str) -> list[str]:
    """Every key that a table of some kind may hold, for one whose kind is not said."""
    groups = ("sizes", "options", *more)
    found = (key for spec in kinds.values() for group in groups for key in spec[group])
    return ["type", *dict.fromkeys(found)]


class _Reader:
    def __init__(self, mech: Mechanism):
        self.mech = mech
        self.errors: list[str] = []
        self.gaps: list[Gap] = []  # assumptions for the report
        self.load_names: list[tuple[str, str]] = []  # (where, name)
        self.checked: set[str] = set()  # joints the load case gives a table
        self.open_joints: list[str] = []  # tables whose type is still to be chosen
        self.open_parts: list[str] = []

    def error(self, where: str, text: str) -> None:
        self.errors.append(f"{where}: {text}")

    def known(self, name, valid, where: str, what: str) -> bool:
        valid = [str(v) for v in valid]
        if name in valid:
            return True
        close = difflib.get_close_matches(str(name), valid, n=1)
        hint = f" Did you mean {close[0]!r}?" if close else ""
        choices = ", ".join(valid) or "none"
        self.error(where, f"unknown {what} {name!r}.{hint} Valid: {choices}")
        return False

    def keys(self, table: dict, valid, where: str) -> None:
        for key in table:
            self.known(key, valid, where, "key")

    def table(self, raw, where: str) -> dict:
        if isinstance(raw, dict):
            return raw
        self.error(where, "must be a table")
        return {}

    def words(self, data: dict, name: str) -> dict[str, str]:
        """A table of the person's own words, [why] or [report]. No check reads them."""
        table = self.table(data.get(name, {}), f"[{name}]")
        for key, value in table.items():
            if not isinstance(value, str) or len(value) > 200:
                self.error(f"[{name}] {key}", "must be text in quotes, of 200 characters at most")
        return {k: v for k, v in table.items() if isinstance(v, str)}

    def text(self, table: dict, key: str, where: str) -> str | None:
        raw = table.get(key)
        if raw is None or (isinstance(raw, str) and raw):
            return raw
        self.error(f"{where}.{key}", "must be a piece of text in quotes")
        return None

    def options(self, table: dict, spec: dict, where: str) -> dict[str, str]:
        out = {}
        for name, choices in spec.items():
            raw = table.get(name)
            if choices and raw is not None and not (isinstance(raw, str) and raw):
                self.error(f"{where}.{name}", "write " + " or ".join(f'"{c}"' for c in choices))
                continue
            text = self.text(table, name, where)
            if text and (not choices or self.known(text, choices, f"{where}.{name}", name)):
                out[name] = text
        return out

    # Quantities

    def _quantity(self, raw, where: str, dims, delta: bool = False) -> tuple[float, str] | None:
        """(SI number, unit) of a plain quantity. `delta` reads a difference of temperatures."""
        if isinstance(raw, bool) or not isinstance(raw, str | int | float):
            self.error(where, "must be a quantity such as '5 mm'")
            return None
        try:
            q = units.parse(str(raw), dims, where)
        except units.UnitError as exc:
            self.errors.append(str(exc))
            return None
        unit = re.sub(r"^\s*[-+\d./]+(?:[eE][+-]?\d+)?\s*", "", str(raw)).strip()
        si = q.si
        if delta and unit in ("degC", "degF"):
            si -= units.parse(f"0 {unit}").si
        return si, unit

    def _param(self, ref: str, where: str, dims) -> Value | None:
        bodies = self.mech.bodies
        body = next((b for b in bodies if ref.startswith(b + ".")), None)
        written = body
        if body is None:  # copies share their parameters, so `planet` stands for `planet[0]`
            first = (b for b in bodies if b.endswith("[0]") and ref.startswith(b[:-3] + "."))
            body = next(first, None)
            written = body and body[:-3]
        if body is None:
            self.known(ref.split(".")[0], bodies, where, "body in a '=body.param' reference")
            return None
        name = ref[len(written) + 1 :]
        params = bodies[body].params
        if not self.known(name, params, where, f"parameter of {body}"):
            return None
        value = params[name]
        if value.unit == "degC":
            have = units.TEMPERATURE
        else:
            have = units.parse_unit(value.unit)[1] if value.unit else units.NONE
        if have != dims:
            self.error(where, f"={ref} has the wrong kind of unit ({value.unit or 'none'})")
            return None
        return value

    def value(self, raw, where: str, dims, sign: str = "+") -> Value | None:
        low = high = None
        if isinstance(raw, dict):
            self.keys(raw, ("value", "low", "high"), where)
            if "value" not in raw:
                self.error(where, "needs a 'value'")
                return None
            low, high = raw.get("low"), raw.get("high")
            raw = raw["value"]
        parts = _PLUS_MINUS.split(raw) if isinstance(raw, str) else [raw]
        plus_minus = None
        if len(parts) == 2:
            raw, plus_minus = parts[0].strip(), parts[1].strip()

        if isinstance(raw, str) and raw.startswith("="):
            out = self._param(raw[1:].strip(), where, dims)
        else:
            read = self._quantity(raw, where, dims)
            out = None if read is None else Value(*read, Origin.USER, f"load case {where}")
        if out is None:
            return None
        if plus_minus is not None:
            # A percentage is a share of the value, whatever the value's unit.
            relative = plus_minus.endswith("%")
            if relative and dims == units.TEMPERATURE:
                self.error(where, "give the spread of a temperature in degrees, such as +/- 5 degC")
                return None
            read = self._quantity(plus_minus, where, _N if relative else dims, delta=True)
            if read is None:
                return None
            half = abs(read[0] * out.nominal if relative else read[0])
            out = replace(out, low=out.nominal - half, high=out.nominal + half)
        for side, given in (("low", low), ("high", high)):
            if given is not None:
                read = self._quantity(given, f"{where}.{side}", dims)
                if read is None:
                    return None
                out = replace(out, **{side: read[0]})
        largest = max(abs(out.nominal), abs(out.high or 0.0))
        if dims in (units.FORCE, units.TORQUE) and largest > MOST_FORCE:
            unit = "N" if dims == units.FORCE else "N*m"
            why = f"is too large: the largest that can be used is {MOST_FORCE:g} {unit}"
            self.error(where, why)
            return None
        return self._checked(out, where, sign)

    def _checked(self, v: Value, where: str, sign: str) -> Value | None:
        if (sign == "+" and v.nominal <= 0) or (sign == "0+" and v.nominal < 0):
            self.error(where, "must be above zero" if sign == "+" else "must not be negative")
            return None
        low = v.nominal if v.low is None else v.low
        high = v.nominal if v.high is None else v.high
        if sign == "1+" and min(v.nominal, low) < 1:
            self.error(where, "must be 1 or more: a stress factor cannot lower the stress")
            return None
        if not low <= v.nominal <= high or (v.nominal > 0 and low <= 0):
            self.error(where, "the range must hold the value and stay above zero")
            return None
        return v

    def sizes(self, table: dict, spec: dict, where: str) -> dict[str, Value]:
        out = {}
        for name, (dims, sign, _) in spec.items():
            if name in table:
                value = self.value(table[name], f"{where}.{name}", dims, sign)
                if value is not None:
                    out[name] = value
        return out

    @staticmethod
    def spread(raw) -> bool:
        if isinstance(raw, dict):
            return "low" in raw or "high" in raw or _Reader.spread(raw.get("value"))
        return isinstance(raw, str) and bool(_PLUS_MINUS.search(raw))

    def load_value(self, raw, where: str, dims, percent: int) -> Value | None:
        """A load or motor limit. Without a spread, one is assumed and said so."""
        out = self.value(raw, where, dims)
        if out is None or out.low is not None or out.high is not None:
            return out
        f = percent / 100
        note = f"spread assumed: ±{percent}%"
        return replace(out, low=out.nominal * (1 - f), high=out.nominal * (1 + f), note=note)

    def vector(self, raw, where: str, dims=units.NONE) -> np.ndarray | None:
        if not isinstance(raw, list) or len(raw) != 3:
            self.error(where, "must be a list of three numbers [x, y, z]")
            return None
        read = [self._quantity(x, where, dims) for x in raw]
        return None if None in read else np.array([r[0] for r in read])

    def unit_vector(self, raw, where: str) -> np.ndarray | None:
        v = self.vector(raw, where)
        if v is None:
            return None
        length = np.linalg.norm(v)
        if length == 0:
            self.error(where, "must not be all zeros")
            return None
        return v / length

    # Tables

    def drive(self, raw) -> Drive | None:
        where = "[drive]"
        if raw is None:
            self.error(where, "is missing: give the driven joint and its speed or sweep")
            return None
        t = self.table(raw, where)
        keys = ("joint", "at", "speed", "sweep", "stroke_time", "motor_torque", "motor_force")
        keys += ("motor_speed", "motor_travel", "static_friction", "continuous_share", "warm_up")
        keys += ("motor", "motor_source", "gearbox_steady", "gearbox_peak", "gear")
        self.keys(t, keys, where)
        joints = self.mech.joints
        movable = [
            n for n, j in joints.items() if j.kind in ("revolute", "cylindrical", "prismatic")
        ]
        name = self.text(t, "joint", where)
        if name is None:
            self.error(where, f"joint is missing. Valid: {', '.join(movable)}")
        if ("speed" in t) == ("sweep" in t):
            self.error(where, "give either speed, or sweep with stroke_time (not both)")
        if name is None or not self.known(name, movable, f"{where}.joint", "drive joint"):
            return None
        turns = joints[name].kind != "prismatic"
        out = Drive(name)
        span = units.ANGLE if turns else units.LENGTH
        once = "the motion is worked out once, so {} takes one value without a spread; run the "
        once += "lowest and highest as two cases"
        if "speed" in t and self.spread(t["speed"]):
            self.error(f"{where}.speed", once.format("the speed"))
        elif "speed" in t:
            read = self._quantity(t["speed"], f"{where}.speed", _SPEEDS[turns])
            if read and read[0] == 0:
                self.error(f"{where}.speed", "must not be zero")
            elif read:
                out.speed = read[0]
        elif "sweep" in t:
            ends = t["sweep"]
            if not isinstance(ends, list) or len(ends) != 2:
                self.error(f"{where}.sweep", "must be [start, stop], such as ['0 deg', '90 deg']")
            else:
                read = [self._quantity(x, f"{where}.sweep", span) for x in ends]
                if None not in read:
                    out.mode, out.start, out.stop = "sweep", read[0][0], read[1][0]
                    if out.start == out.stop:
                        self.error(f"{where}.sweep", "start and stop must differ")
            if "stroke_time" not in t:
                self.error(where, "stroke_time is missing (time for one stroke, such as '1 s')")
            else:
                time = self.value(t["stroke_time"], f"{where}.stroke_time", units.TIME)
                out.stroke_time = time.nominal if time else 0.0
                if time and self.spread(t["stroke_time"]):
                    self.error(f"{where}.stroke_time", once.format("the stroke time"))
        if "speed" in t and "sweep" not in t and "stroke_time" in t:
            self.error(f"{where}.stroke_time", "give speed, or sweep with stroke_time, not both")
        right, wrong = ("motor_torque", "motor_force") if turns else ("motor_force", "motor_torque")
        if wrong in t:
            self.error(f"{where}.{wrong}", f"{name} is a {joints[name].kind} joint: use {right}")
        if right in t:
            dims = units.TORQUE if turns else units.FORCE
            out.effort = self.load_value(t[right], f"{where}.{right}", dims, 10)
        self._motor(t, out, turns)
        self._push(t, out, turns)
        return out

    def _push(self, t: dict, out: Drive, turns: bool) -> None:
        """Where a sliding drive pushes, on the part that it moves."""
        joint = self.mech.joints[out.joint]
        body = joint.parent if joint.child in self.grounded() else joint.child
        at = t.get("at")
        if turns:
            if at is not None:
                self.error(
                    "[drive].at",
                    f"only a sliding drive pushes somewhere: remove at, as {joint.name} turns",
                )
        elif at is None:
            why = f"no `at`, so the drive is taken to push {body} on the axis of {joint.name}"
            self.gaps.append(Gap("drive", why))
        elif isinstance(at, str):
            frames = self.mech.bodies[body].frames
            if self.known(at, frames, "[drive].at", f"frame of {body}"):
                out.at = frames[at].origin.copy()
        else:
            out.at = self.vector(at, "[drive].at", units.LENGTH)

    def _motor(self, t: dict, out: Drive, turns: bool) -> None:
        """What is known of the motor or servo beyond its torque."""
        joint = self.mech.joints[out.joint]
        out.servo = "motor_travel" in t or "servo" in f"{joint.name} {joint.child}".lower()
        if "motor_speed" in t:
            raw = t["motor_speed"]
            # A servo's speed is given as the time it takes to turn 60 degrees.
            timed = _SERVO_SPEED.fullmatch(raw) if turns and isinstance(raw, str) else None
            if timed and float(timed[1]) > 0:
                out.servo, raw = True, f"{10 / float(timed[1]):.10g} rpm"
            dims = _SPEEDS[turns]
            out.no_load = self.load_value(raw, "[drive].motor_speed", dims, 10)
        if "motor_travel" in t:
            dims = units.ANGLE if turns else units.LENGTH
            travel = self.value(t["motor_travel"], "[drive].motor_travel", dims)
            out.travel = travel.nominal if travel else None
        if "warm_up" in t:
            out.warm_up = self.value(t["warm_up"], "[drive].warm_up", units.TIME) or out.warm_up
        out.motor = str(t.get("motor") or "")
        for key in ("gearbox_steady", "gearbox_peak"):
            if key in t:
                limit = self.value(t[key], f"[drive].{key}", units.TORQUE)
                setattr(out, key, limit)
        for key, field, low, high, why in (
            ("static_friction", "static", 1, math.inf, "must be 1 or more"),
            ("continuous_share", "share", 0, 1, "must be above 0 and at most 1"),
        ):
            if key not in t:
                continue
            value = self.value(t[key], f"[drive].{key}", units.NONE)
            if value is None:
                continue
            if low <= min(value.nominal, value.low or value.nominal) and value.nominal <= high:
                setattr(out, field, value)
            else:
                self.error(f"[drive].{key}", why)

    def output(self, raw) -> Output | None:
        if raw is None:
            return None
        t = self.table(raw, "[output]")
        self.keys(t, ("joint", "travel"), "[output]")
        joints = self.mech.joints
        movable = [n for n, j in joints.items() if j.kind not in ("fixed", "ball", "rides")]
        name = t.get("joint")
        if not isinstance(name, str):
            self.error("[output].joint", "give the joint whose motion the machine is for")
            return None
        if not self.known(name, movable, "[output].joint", "turning or sliding joint"):
            return None
        travel = None
        if "travel" in t:
            dims = units.LENGTH if joints[name].kind == "prismatic" else units.ANGLE
            given = self.value(t["travel"], "[output].travel", dims)
            travel = given.nominal if given else None
            if travel == 0:
                self.error("[output].travel", "must be above zero")
        return Output(name, travel)

    def duty(self, raw) -> Duty | None:
        t = self.table({} if raw is None else raw, "[duty]")
        self.keys(t, ("life", "ambient", "runs_for", "rests_for", "starts"), "[duty]")
        life = None
        if "life" in t:
            life = self.value(t["life"], "[duty].life", units.TIME)
            if life and (life.low is not None or life.high is not None):
                why = "life is a target and takes one value, such as '200 h', without a spread"
                self.error("[duty].life", why)
        else:
            self.error("[duty]", "life is missing (running time wanted, such as '200 h')")
        if "ambient" in t:
            ambient = self.value(t["ambient"], "[duty].ambient", units.TEMPERATURE)
        else:
            why = "an ordinary room, 15 to 35 °C"
            ambient = Value(298.15, "degC", Origin.DEFAULT, why, 288.15, 308.15)
        runs, rests = self.runs(t, life)
        implied = 3600 / runs if runs else 0  # each run starts once and stops once
        starts = t.get("starts", implied)
        number = isinstance(starts, int | float) and not isinstance(starts, bool)
        if not number or not 0 <= starts <= 3600:
            self.error("[duty].starts", "is the number of starts in an hour of running, 0 to 3600")
            starts = 0
        elif starts < implied * (1 - 1e-9):
            why = f"is {starts:g}, but each run starts once, which is {implied:.3g} in an hour of "
            self.error("[duty].starts", why + "running. Give that or more, or leave it out")
        return Duty(life, ambient, runs, rests, starts) if life and ambient else None

    def runs(self, t: dict, life: Value | None) -> tuple[float | None, float | None]:
        """How long each run and each rest are, s, where the machine stands between runs."""
        found = {}
        for key in ("runs_for", "rests_for"):
            if key not in t:
                continue
            value = self.value(t[key], f"[duty].{key}", units.TIME)
            if not value:
                continue
            if value.low is not None or value.high is not None:
                self.error(f"[duty].{key}", "takes one value, without a spread")
            elif not value.nominal > 0:
                self.error(f"[duty].{key}", "must be above zero")
            else:
                found[key] = value.nominal
        if ("runs_for" in t) != ("rests_for" in t):
            missing = "rests_for" if "runs_for" in t else "runs_for"
            self.error("[duty]", f"{missing} is missing: give both runs_for and rests_for")
        return found.get("runs_for"), found.get("rests_for")

    def runs_fit(self, duty: Duty | None, drive: Drive | None) -> None:
        if not duty or not duty.runs_for:
            return
        if drive and drive.period > duty.runs_for * (1 + 1e-9):
            why = f"a run must hold at least one cycle, which takes {drive.period:.3g} s"
            self.error("[duty].runs_for", why)
        if duty.runs_for > duty.life.nominal:
            self.error("[duty].runs_for", "is longer than life, the running time wanted")

    def loads(self, raw) -> list[Load]:
        if not isinstance(raw, list):
            self.error("[[load]]", "write each load as [[load]] with double brackets")
            return []
        out = []
        keys = ("name", "body", "at", "force", "moment", "direction", "schedule", "pull_of", "gear")
        given = {
            e.get("name") for e in raw if isinstance(e, dict) and isinstance(e.get("name"), str)
        }
        still = self.grounded()
        spare = 0
        for i, entry in enumerate(raw, 1):
            where = f"[[load]] {i}"
            t = self.table(entry, where)
            name = self.text(t, "name", where)
            if not name:
                spare = max(spare + 1, i)
                while f"load {spare}" in given:
                    spare += 1
                name = f"load {spare}"
            where = f"[[load]] {i} ({name})"
            self.load_names.append((where, name))
            self.keys(t, keys, where)
            body = self.text(t, "body", where)
            if body is None:
                self.error(where, f"body is missing. Valid: {', '.join(self.mech.bodies)}")
            elif not self.known(body, self.mech.bodies, f"{where}.body", "body"):
                body = None
            elif body in still:
                why = "the base cannot move" if body == still[0] else "it is fixed to the ground"
                self.error(f"{where}.body", f"a load on {body} does nothing: {why}")

            point = np.zeros(3)
            at = t.get("at")
            if isinstance(at, str) and body:
                frames = self.mech.bodies[body].frames
                if self.known(at, frames, f"{where}.at", f"frame of {body}"):
                    point = frames[at].origin.copy()
            elif at is not None and not isinstance(at, str):
                found = self.vector(at, f"{where}.at", units.LENGTH)
                point = point if found is None else found

            size, kind = None, "moment" if "moment" in t else "force"
            if ("force" in t) == ("moment" in t):
                self.error(where, "give exactly one of force or moment")
            else:
                dims = units.FORCE if kind == "force" else units.TORQUE
                size = self.load_value(t[kind], f"{where}.{kind}", dims, 20)

            direction, vector = t.get("direction"), None
            if direction == "against_motion":
                pass
            elif isinstance(direction, list):
                direction, vector = "with_world", self.unit_vector(direction, f"{where}.direction")
            elif isinstance(direction, dict) and list(direction) == ["part"]:
                vector = self.unit_vector(direction["part"], f"{where}.direction.part")
                direction = "with_body"
            else:
                self.error(
                    f"{where}.direction",
                    "must be 'against_motion', [x, y, z] in world axes, or {part = [x, y, z]}",
                )

            schedule = t.get("schedule")
            if schedule is not None:
                schedule = self.schedule(schedule, f"{where}.schedule")
            if body and size and at is None and kind == "force":
                why = f"no `at`, so it is taken to act at the origin of {body}"
                self.gaps.append(Gap(f"load '{name}'", why))
            pull_of = self.text(t, "pull_of", where)
            tied = [n for n, j in self.mech.joints.items() if j.follows]
            if pull_of:
                self.known(pull_of, tied, f"{where}.pull_of", "joint that follows another")
            if body and size:
                load = Load(name, body, size, point, kind, direction, vector, schedule, where)
                load.pull_of = pull_of or ""
                load.at = at if isinstance(at, str) else ""
                out.append(load)
        return out

    def grounded(self) -> list[str]:
        """Parts that cannot move and pass no load through a joint that is checked.

        The first is the base, the part fixed straight to the ground.
        """
        checked = self.checked | set(self.mech.interfaces)
        fixed = [j for j in self.mech.joints.values() if j.kind == "fixed"]
        found = [GROUND]
        for here in found:
            for joint in fixed:
                if joint.name in checked or here not in (joint.parent, joint.child):
                    continue
                other = joint.child if here == joint.parent else joint.parent
                if other not in found:
                    found.append(other)
        # A load on a screwed or pressed part goes through that joint, so it counts.
        loaded = {end for j in fixed if j.name in checked for end in (j.parent, j.child)}
        return [b for b in found if b != GROUND and b not in loaded]

    def clashes(self, data: dict) -> None:
        """Inputs are keyed "<name>.<size>", so two things with one name would share values."""
        taken = dict.fromkeys(self.mech.bodies, "a part") | dict.fromkeys(
            self.mech.joints, "a joint"
        )
        for group in ("gear", "contact"):
            tables = data.get(group)
            for name in tables if isinstance(tables, dict) else ():
                if name in taken:
                    self.error(
                        f"[{group}.{_key(name)}]",
                        f"{taken[name]} is already called {name}; pick another name for this "
                        f"{group}, such as [{group}.{_key(name + _OTHER[group])}]",
                    )
                taken.setdefault(name, f"a {group}")
        seen = set()
        for where, name in self.load_names:
            if name in seen:
                self.error(where, f"two loads are called {name}; give each load its own name")
            elif name in taken:
                self.error(where, f"{taken[name]} is already called {name}; rename this load")
            seen.add(name)
        joints, parts = data.get("joint"), data.get("part")
        if isinstance(joints, dict) and isinstance(parts, dict):
            for name, part in parts.items():
                if name in joints and isinstance(part, dict) and "type" in part:
                    self.error(
                        f"[part.{_key(name)}]",
                        f"the joint and the part are both called {name}; rename one of them "
                        "in the design",
                    )

    def screws(self, interfaces: dict) -> None:
        """Threads that cannot be cut, and leads that the design contradicts."""
        threads = {n: i for n, i in interfaces.items() if i and i.kind == "power_screw"}
        for name, item in interfaces.items():
            if item and item.kind in ("screw", "power_screw"):
                self.pitch(name, item)
        for name, item in threads.items():
            lead, joint = item.dims.get("lead"), self.mech.joints.get(name)
            if lead is None or joint is None:
                continue
            # On a nut's own joint it is that nut's lead. A screw that turns may carry two
            # threads, of which it can only be given one.
            nuts = [name]
            if joint.kind != "prismatic":
                nuts = own_nuts(self.mech, name, threads, item)
            tied = [(nut, design_lead(self.mech, nut)) for nut in nuts]
            tied = [(nut, found[0]) for nut, found in tied if found]
            if tied and all(abs(lead.nominal - travel) > 0.01 * travel for _, travel in tied):
                nut, travel = tied[0]
                self.error(
                    f"[joint.{name}].lead",
                    f"is {lead.nominal * 1000:.4g} mm, but the design moves {nut} "
                    f"{travel * 1000:.4g} mm a turn; change one of them",
                )

    def pitch(self, name: str, item: Interface) -> None:
        pitch, d = item.dims.get("pitch"), item.dims.get("d")
        where = f"[joint.{name}].pitch"
        if pitch is None:
            return
        mm = f"{pitch.nominal * 1000:.4g} mm"
        if d is not None and CORE_PITCHES * pitch.nominal >= d.nominal:
            wide = f"{d.nominal * 1000:.4g} mm"
            self.error(where, f"is {mm}, which leaves no core in a screw of {wide}; check both")
        if item.kind != "power_screw":
            return
        lead = screw_lead(self.mech, name, item)
        if lead is not None and pitch.nominal > 1.01 * lead.nominal:
            self.error(
                where,
                f"is {mm}, but a thread cannot advance less than that in a turn, and the lead "
                f"is {lead.nominal * 1000:.4g} mm; change one of them",
            )

    def schedule(self, raw, where: str) -> list[tuple[float, float]] | None:
        try:
            pairs = [(float(a), float(b)) for a, b in raw]
            times = [a for a, _ in pairs]
            if not all(math.isfinite(x) for pair in pairs for x in pair):
                self.error(where, "every number must be finite")
                return None
            if pairs and times == sorted(times) and 0 <= times[0] and times[-1] <= 1:
                return pairs
        except (TypeError, ValueError):
            pass
        self.error(where, "must be pairs [fraction of the cycle 0 to 1, scale] in rising order")
        return None

    def materials(self, t: dict, roles, where: str) -> dict[str, str]:
        return {r: m for r in roles if (m := self.text(t, r, where))}

    def interface(self, joint: str, raw) -> Interface | None:
        where = f"[joint.{joint}]"
        t = self.table(raw, where)
        if not self.known(joint, self.mech.joints, where, "joint"):
            return None
        if "type" not in t:  # a draft whose guess nobody has agreed to
            self.keys(t, _any_key(INTERFACES, "roles"), where)
            self.open_joints.append(joint)
            return None
        kind = self.text(t, "type", where)
        if kind is None:
            return None
        if not self.known(kind, INTERFACES, f"{where}.type", "interface type"):
            return None
        spec = INTERFACES[kind]
        self.fits(joint, kind, where)
        accepted = ["type", "standard", *spec["sizes"], *spec["roles"], *spec["options"]]
        unused = [k for k in t if k in (*_RUBBING, "lubrication") and k not in accepted]
        for key in unused:
            self.error(f"{where}.{key}", f"is not used for a {kind}; remove it")
        self.keys({k: v for k, v in t.items() if k not in unused}, accepted, where)
        ends = {self.mech.joints[joint].parent: "parent", self.mech.joints[joint].child: "child"}
        fixed_to = t.get("pin_fixed_to")
        if isinstance(fixed_to, str) and fixed_to in ends:  # a part's name is easier to get right
            t = t | {"pin_fixed_to": ends[fixed_to]}
        options = self.options(t, spec["options"], where)
        sizes = self.sizes(t, spec["sizes"], where)
        self.thrust_face(sizes, where)
        self.standard(t, kind, sizes, where)
        return Interface(
            joint,
            kind,
            sizes,
            self.materials(t, spec["roles"], where),
            {_STORED_AS.get(k, k): v for k, v in options.items()},
            f"load case {where}",
        )

    def standard(self, t: dict, kind: str, sizes: dict, where: str) -> None:
        """Name the parts table as the source of each size that is still the table's."""
        name = self.text(t, "standard", where)
        if name is None:
            return
        part = standard.find(name)
        if part is None:
            self.error(f"{where}.standard", f"there is no part {name!r} in the parts table")
            return
        for key, value in sizes.items():
            source = standard.source_of(part, kind, key, value)
            if source:
                sizes[key] = replace(value, origin=Origin.TABLE, source=source)

    def printer(self, raw) -> dict[str, Value]:
        """[printer]: what this printer's gauge showed to be lost from a drawn clearance."""
        t = self.table(raw, "[printer]")
        self.keys(t, ("one_side", "both_sides"), "[printer]")
        found = {
            side: self.value(t[side], f"printer.{side}", _L)
            for side in ("one_side", "both_sides")
            if side in t
        }
        return {side: value for side, value in found.items() if value is not None}

    def thrust_face(self, sizes: dict, where: str) -> None:
        outer = sizes.get("thrust_od")
        if "thrust_id" in sizes and outer is None:
            self.error(f"{where}.thrust_id", "give thrust_od as well")
        if outer is None:
            return
        for key in ("thrust_id", "d"):
            if key in sizes and sizes[key].nominal >= outer.nominal:
                self.error(f"{where}.thrust_od", f"must be larger than {key}")

    def fits(self, joint: str, kind: str, where: str) -> None:
        has = self.mech.joints[joint].kind
        kinds, wanted = _FITS[kind]
        if has in kinds or has not in _MOTION:
            return
        use = " or ".join(f'type = "{k}"' for k in _USE[has])
        why = f"a {kind} needs {wanted}, but {joint} {_MOTION[has]}; use {use}"
        self.error(where, why)

    def gear(self, name: str, raw) -> GearMesh:
        where = f"[gear.{name}]"
        t = self.table(raw, where)
        sides = ["joint_a", "joint_b", "part_a", "part_b", "a", "b"]
        self.keys(t, [*sides, "internal", *GEAR_OPTIONS, *GEAR_SIZES], where)
        options = {}
        for key, choices in GEAR_OPTIONS.items():
            if key in t and self.known(t[key], choices, f"{where}.{key}", key):
                options[key] = t[key]
        joints, parts = {}, {}
        for side in ("a", "b"):
            joint = self.text(t, f"joint_{side}", where)
            if joint is None:
                self.error(where, f"joint_{side} is missing")
            elif self.known(joint, self.mech.joints, f"{where}.joint_{side}", "joint"):
                joints[side] = joint
        internal = t.get("internal", False)
        if not isinstance(internal, bool):
            self.error(f"{where}.internal", "must be true or false")
        dims = self.sizes(t, GEAR_SIZES, where)
        for side, joint in joints.items():
            # The gear may be the joint's own part, or fixed to it as on a shaft.
            turning = self.mech.joints[joint].child
            group = [turning, *self.mech.fixed_to(turning)]
            gears = [b for b in group if "gear.teeth" in self.mech.bodies[b].params]
            part = self.text(t, f"part_{side}", where)
            if part is not None:
                if not self.known(part, group, f"{where}.part_{side}", f"part that {joint} turns"):
                    continue
            elif len(gears) > 1:
                self.error(where, f"part_{side} is missing: which of {', '.join(gears)} is it?")
                continue
            else:
                part = gears[0] if gears else turning
            parts[side] = part
            params = self.mech.bodies[part].params
            for key in ("teeth", "module", "pressure_angle"):
                found = params.get(f"gear.{key}")
                target = f"teeth_{side}" if key == "teeth" else key
                if found is None or target in t:
                    continue
                if target in dims and not np.isclose(dims[target].nominal, found.nominal):
                    self.error(where, f"the two gears have different {key}")
                dims[target] = found
        for side in ("a", "b"):
            teeth = dims.get(f"teeth_{side}")
            if teeth and (teeth.nominal % 1 or teeth.low is not None or teeth.high is not None):
                why = f"must be one whole number of teeth, not {teeth.nominal:g}"
                if teeth.nominal % 1 == 0:
                    why = "must be one whole number of teeth, without a spread"
                self.error(f"{where}.teeth_{side}", why)
        return GearMesh(
            name,
            joints.get("a", ""),
            joints.get("b", ""),
            dims,
            self.materials(t, ("a", "b"), where),
            internal is True,
            f"load case {where}",
            parts.get("a", ""),
            parts.get("b", ""),
            options=options,
        )

    def contact(self, name: str, raw) -> Contact:
        where = f"[contact.{name}]"
        t = self.table(raw, where)
        self.keys(t, ["kind", "a", "b", *CONTACT_SIZES], where)
        if "kind" in t:
            self.known(t["kind"], ["cam"], f"{where}.kind", "contact kind")
        rest = {k: v for k, v in CONTACT_SIZES.items() if k != "force"}
        dims = self.sizes(t, rest, where)
        if "force" in t:
            force = self.load_value(t["force"], f"{where}.force", units.FORCE, 20)
            if force:
                dims["force"] = force
        materials = self.materials(t, ("a", "b"), where)
        return Contact(name, dims, materials, f"load case {where}")

    def part(self, name: str, raw) -> tuple[dict, Member | None]:
        """Changes to a body, and the straight bar it is to be treated as, if any."""
        where = f"[part.{name}]"
        t = self.table(raw, where)
        if not self.known(name, self.mech.bodies, where, "body"):
            return {}, None
        kind = self.text(t, "type", where)
        if kind is not None and not self.known(kind, MEMBERS, f"{where}.type", "part type"):
            return {}, None
        spec = MEMBERS.get(kind, {"sizes": {}, "options": {}})
        member_keys = ["from", "to", *spec["sizes"], *spec["options"]] if kind else []
        if kind == "shaft":
            member_keys.append("standard")
        if "type" not in t:  # as for a joint
            member_keys = ["from", "to", *_any_key(MEMBERS)]
            if t.keys() & set(member_keys):
                self.open_parts.append(name)
        self.keys(t, ["type", "layers", "mass", "com", "inertia", "material", *member_keys], where)

        change: dict = {}
        # "shape" sets aside what the design says, so that the drawn shape is weighed.
        weigh = t.get("mass") == "shape"
        if "mass" in t and not weigh:
            change["mass"] = self.value(t["mass"], f"{where}.mass", units.MASS)
        if "com" in t:
            change["com"] = self.vector(t["com"], f"{where}.com", units.LENGTH)
        if "inertia" in t:
            change["inertia"] = self.inertia(t["inertia"], f"{where}.inertia")
        if "material" in t:
            change["material"] = self.text(t, "material", where)
        layers = self.text(t, "layers", where)
        if layers and self.known(layers, ("x", "y", "z"), f"{where}.layers", "direction"):
            change["build_dir"] = np.eye(3)["xyz".index(layers)]
        change = {k: v for k, v in change.items() if v is not None}
        if weigh:
            change = {"mass": None, "com": None, "inertia": None} | change
        if kind is None:
            return change, None

        touching = [n for n, j in self.mech.joints.items() if name in (j.parent, j.child)]
        # A pin held tight in the part turns with it, and its joints are ends of the part.
        held = self.mech.fixed_to(name)
        group = {name, *held}
        touching += [
            n
            for n, j in self.mech.joints.items()
            if j.kind != "fixed" and n not in touching and (j.parent in group) != (j.child in group)
        ]
        ends = []
        for key in ("from", "to"):
            joint = self.text(t, key, where)
            if joint is None:
                self.error(where, f"{key} is missing: a joint of {name} ({', '.join(touching)})")
            elif self.known(joint, touching, f"{where}.{key}", f"joint of {name}"):
                ends.append(joint)
        if kind == "link" and "d" in t and t.keys() & {"width", "thickness"}:
            self.error(where, "give either d, or width and thickness (not both)")
        options = self.options(t, spec["options"], where)
        if layers:
            options["layers"] = layers
        dims = self.sizes(t, spec["sizes"], where)
        if "infill" in dims and dims["infill"].nominal > 1:
            self.error(f"{where}.infill", "is a share of at most 100%")
        if "infill" not in dims and dims.keys() & {"walls", "line_width"}:
            self.error(where, 'walls and line_width need infill too, such as infill = "20%"')
        if len(ends) < 2:
            return change, None
        return change, Member(name, kind, *ends, dims, options, f"load case {where}")

    def inertia(self, raw, where: str) -> np.ndarray | None:
        """Three moments about the part's axes, or the full 3 by 3 matrix."""
        if isinstance(raw, list) and len(raw) == 3 and all(isinstance(r, list) for r in raw):
            rows = [self.vector(r, where, _INERTIA) for r in raw]
            return None if any(r is None for r in rows) else np.array(rows)
        found = self.vector(raw, where, _INERTIA)
        return None if found is None else np.diag(found)

    def gravity(self, raw) -> np.ndarray | None:
        if raw is False:
            return np.zeros(3)
        t = self.table(raw, "[gravity]")
        self.keys(t, ["direction", "strength"], "[gravity]")
        if "direction" not in t:
            if "strength" in t:
                why = "has a strength but no direction: add direction = [0, 0, -1] or another"
                self.error("[gravity]", why)
            return None
        v = self.unit_vector(t["direction"], "[gravity].direction")
        size = 9.80665
        if "strength" in t:
            strength = self.value(t["strength"], "[gravity].strength", _ACCELERATION)
            size = strength.nominal if strength else size
        return None if v is None else v * size


def read(path) -> dict:
    """The tables of a load case file, not yet checked."""
    try:
        return tomllib.loads(Path(path).read_text(encoding="utf-8-sig"))
    except OSError as exc:
        raise LoadCaseError(path, [f"cannot read the file: {exc.strerror}"]) from exc
    except tomllib.TOMLDecodeError as exc:
        raise LoadCaseError(path, [_toml_mistake(path, exc)]) from exc
    except UnicodeDecodeError as exc:
        raise LoadCaseError(path, [f"not valid TOML: {exc}"]) from exc


def _toml_mistake(path, exc: tomllib.TOMLDecodeError) -> str:
    """The two likeliest mistakes in plain words, otherwise what the parser says."""
    found = re.search(r"at line (\d+)", str(exc))
    if found:
        number = int(found[1])
        line = Path(path).read_text(encoding="utf-8-sig").splitlines()[number - 1]
        if re.search("^[^#]*[\u201c\u201d\u2018\u2019]", line):
            return f'line {number}: use straight quotes ("), not curly ones'
        bare = re.match(r"\s*([\w.-]+)\s*=\s*([-+]?\.?\d[\d.eE+-]*\s*[A-Za-z%°µ][^#]*)", line)
        if bare:
            return (
                f"line {number}: a value with a unit needs quotes, such as "
                f'{bare[1]} = "{bare[2].strip()}"'
            )
    return f"not valid TOML: {exc}"


def _without_none(x):
    """TOML has no null, so a key that holds one is a key left out."""
    if isinstance(x, dict):
        return {k: _without_none(v) for k, v in x.items() if v is not None}
    return [_without_none(v) for v in x] if isinstance(x, list) else x


def apply(mech: Mechanism, source) -> Mechanism:
    """Add a load case to `mech`, and return it.

    `source` is the path of the TOML file, or a dict with the same structure.
    """
    if isinstance(source, dict):
        path, data = "the load case", _without_none(copy.deepcopy(source))
    else:
        path, data = source, read(source)

    r = _Reader(mech)
    top = (
        "drive",
        "output",
        "duty",
        "load",
        "no_external_load",
        "gravity",
        "joint",
        "gear",
        "belt",
        "contact",
        "spring",
        "pair",
        "material",
        "printer",
        "clutch",
        "shift",
    )
    r.keys(data, [*top, "part", "size", "measured", "case", "target", "why", "report"], "top level")
    why, title = r.words(data, "why"), r.words(data, "report")
    library = Library.load()
    r.errors.extend(library.own(data.get("material", [])))
    printer = r.printer(data.get("printer", {}))
    if isinstance(data.get("joint"), dict):
        r.checked = set(data["joint"])
    drive = r.drive(data.get("drive"))
    output = r.output(data.get("output"))
    duty = r.duty(data.get("duty"))
    r.runs_fit(duty, drive)
    loads = r.loads(shifting.loads_in_gear(r, data))
    clutches, shifts, engaged = shifting.read(r, data)
    unloaded = data.get("no_external_load", False)
    if not isinstance(unloaded, bool):
        r.error("no_external_load", "must be true or false, without quotes")
    elif not data.get("load") and not data.get("spring") and not unloaded:
        r.error("[[load]]", "no load given. Add one, or write no_external_load = true at the top")
    elif data.get("load") and unloaded:
        r.error("no_external_load", "is true, but loads are given too")
    gravity = r.gravity(data.get("gravity", {}))

    def tables(key: str):
        return r.table(data.get(key, {}), f"[{key}]").items()

    interfaces = {n: r.interface(n, t) for n, t in tables("joint")}
    gears = {n: r.gear(n, t) for n, t in tables("gear")}
    contacts = {n: r.contact(n, t) for n, t in tables("contact")}
    belts = {n: belt.read(r, n, t) for n, t in tables("belt")}
    springs = {n: spring.read(r, n, t) for n, t in tables("spring")}
    for n in springs.keys() & {*gears, *belts, *contacts}:
        r.error(f"[spring.{n}]", "has the name of a gear, belt or contact; give it another")
    for n in belts.keys() & gears.keys():
        r.error(f"[belt.{n}]", "has the name of a gear pair; give it another")
    parts = {n: r.part(n, t) for n, t in tables("part")}
    pairs, wrong = experiments.read_pairs(data.get("pair", []), library)
    r.errors.extend(wrong)
    if "case" in data:
        from . import cases

        r.errors.extend(cases.split(data)[1])
    r.clashes(data)
    r.screws(interfaces)
    target = targets.read(r, data.get("target"))
    if r.errors:
        raise LoadCaseError(path, r.errors)

    mech.drive, mech.duty, mech.loads = drive, duty, loads
    mech.pairs = pairs
    mech.own_materials, mech.printer = data.get("material", []), printer
    static = experiments.static_of(pairs)
    if static and drive and "static_friction" not in (data.get("drive") or {}):
        drive.static = static
    mech.output = output
    mech.why, mech.title = why, title
    mech.gaps.extend(r.gaps)
    if gravity is not None:
        mech.gravity, mech.down_given = gravity, True
    mech.interfaces.update({n: i for n, i in interfaces.items() if i})
    mech.open_joints, mech.open_parts = r.open_joints, r.open_parts
    mech.target = target
    mech.gears.update(gears)
    mech.belts.update(belts)
    mech.clutches, mech.shifts, mech.gear_engaged = clutches, shifts, engaged
    shifting.engage(mech)
    mech.contacts.update(contacts)
    mech.springs.update(springs)
    for name, (change, member) in parts.items():
        body = mech.bodies[name]
        if change.get("material", body.material) != body.material:
            body.params.pop("density", None)  # the design's density is the old material's
        for key, value in change.items():
            setattr(mech.bodies[name], key, value)
        if member:
            mech.members[name] = member
    return mech


def drive_from(mech: Mechanism, table) -> Drive:
    """The drive that a [drive] table describes, on its own."""
    reader = _Reader(mech)
    drive = reader.drive(_without_none(table))
    if reader.errors:
        raise LoadCaseError("the drive", reader.errors)
    return drive


def gear_meshes(mech: Mechanism, data: dict) -> dict[str, GearMesh]:
    """The meshes in the [gear] tables of `data` that can be read."""
    tables = data.get("gear")
    found = {}
    for name, table in tables.items() if isinstance(tables, dict) else ():
        reader = _Reader(mech)
        mesh = reader.gear(name, table)
        if not reader.errors:
            found[name] = mesh
    return found


def joint_sizes(mech: Mechanism, data: dict) -> dict[str, dict]:
    """{joint: {"d": mm, "length": mm}} where the [joint] tables of `data` settle them."""
    tables = data.get("joint")
    out = {}
    for name, table in tables.items() if isinstance(tables, dict) else ():
        if name not in mech.joints or not isinstance(table, dict):
            continue
        found = {}
        for key in ("d", "length"):
            raw = table.get(key)
            value = None if raw is None else _Reader(mech).value(raw, key, units.LENGTH)
            found[key] = None if value is None else value.nominal * 1000
        if any(v is not None for v in found.values()):
            out[name] = found
    return out


_BARE = re.compile(r"[A-Za-z0-9_-]+")


def _text(s: str) -> str:
    # JSON's escapes are TOML's, but TOML also refuses a bare DEL.
    return json.dumps(s, ensure_ascii=False).replace("\x7f", "\\u007f")


def _name(key: str) -> str:
    return key if _BARE.fullmatch(key) else _text(key)


def _literal(x) -> str:
    if isinstance(x, bool):
        return "true" if x else "false"
    if isinstance(x, str):
        return _text(x)
    if isinstance(x, int | float):
        return repr(x)
    if isinstance(x, list | tuple):
        return f"[{', '.join(map(_literal, x))}]"
    if isinstance(x, dict):
        inner = ", ".join(f"{_name(k)} = {_literal(v)}" for k, v in x.items())
        return f"{{{inner}}}"
    raise ValueError(f"a load case cannot hold {x!r}")


def _section(header: str, table: dict) -> list[str]:
    return ["", header, *(f"{_name(k)} = {_literal(v)}" for k, v in table.items())]


def to_toml(data: dict) -> str:
    """A load case as TOML text that reads back to the same dict."""
    data = _without_none(data)
    plain, sections = [], []
    for key, value in data.items():
        name = _name(key)
        if key == "clutch" and isinstance(value, dict):
            for sub, table in value.items():
                sections += _section(f"[{name}.{_name(sub)}]", table)
        elif isinstance(value, list) and value and all(isinstance(v, dict) for v in value):
            for entry in value:
                sections += _section(f"[[{name}]]", entry)
        elif not isinstance(value, dict):
            plain.append(f"{name} = {_literal(value)}")
        elif (
            key in ("joint", "gear", "belt", "contact", "part", "size", "measured", "case")
            and value
            and all(isinstance(v, dict) for v in value.values())
        ):
            for sub, table in value.items():
                sections += _section(f"[{name}.{_name(sub)}]", table)
        else:
            sections += _section(f"[{name}]", value)
    return "\n".join(plain + sections).strip("\n") + "\n"


# Plain names for the form. Every size and option in the tables above has one.
LABELS = {
    "d": "Diameter",
    "length": "Length",
    "clearance": "Clearance on the diameter",
    "print_loss": "Clearance lost in printing",
    "clearance_of": "Clearance taken from",
    "backlash": "Backlash",
    "side": "Width of each support",
    "gap": "Gap to each support",
    "h": "Cooling to the air",
    "width": "Width",
    "C": "Dynamic load rating",
    "swing": "Largest tilt the socket allows",
    "pull_out": "Force that pulls the ball out",
    "C0": "Static load rating",
    "f0": "Bearing factor f0",
    "lead": "Travel per turn",
    "pitch": "Thread pitch",
    "free_length": "Unsupported length",
    "end_factor": "How the screw ends are held (factor)",
    "preload": "Tightening force per screw",
    "count": "Number of screws",
    "thread_factor": "Fatigue stress factor of the thread",
    "thread_friction": "Friction in the threads",
    "clamp_friction": "Friction between the clamped parts",
    "hub_od": "Outside diameter of the hub",
    "thrust_od": "Thrust face, outside diameter",
    "thrust_id": "Thrust face, inside diameter",
    "interference": "Interference (how much too big)",
    "relaxation": "Share of the grip kept over time",
    "roughness_shaft": "Roughness depth Rz of the shaft",
    "roughness_hub": "Roughness depth Rz of the bore",
    "friction": "Friction coefficient",
    "wear_rate": "Wear rate",
    "wear_limit": "Wear depth that counts as failed",
    "teeth_a": "Teeth on gear A",
    "teeth_b": "Teeth on gear B",
    "module": "Gear module (tooth size)",
    "pressure_angle": "Pressure angle",
    "face_width": "Width of the teeth",
    "helix_angle": "Helix angle (right hand +, left -)",
    "worm_diameter": "Worm pitch diameter (worm pairs)",
    "hand": "Hand of the worm",
    "fillet_factor": "Stress factor at the tooth root",
    "diameter_a": "Pulley diameter at joint A",
    "tension": "Tension in each run at rest",
    "groove_angle": "Angle of the V groove",
    "strength": "Breaking load",
    "tooth_force": "Force the belt teeth take",
    "force": "Force on the cam",
    "r1": "Radius of the cam at the contact",
    "r2": "Radius of the follower",
    "cycles_per_turn": "Contacts per turn",
    "thickness": "Thickness",
    "eye_width": "Width across the pin hole boss",
    "edge": "Material beyond the pin hole",
    "imperfection": "Column imperfection factor",
    "k_across": "Buckling factor sideways",
    "bend_factor": "Factor at bends and steps",
    "hole_factor": "Factor at holes",
    "eye_stress_factor": "Stress factor at the pin hole",
    "surface_factor": "Surface finish strength factor",
    "layer_factor": "Strength across printed layers",
    "infill": "Infill",
    "walls": "Walls",
    "line_width": "Line width of a wall",
    "stress_factor": "Stress factor (steps and grooves)",
    "support": "How the pin is held",
    "pin_fixed_to": "Part the pin is fixed in",
    "lubrication": "Lubrication",
    "element": "Ball or roller",
    "must_hold": "Must hold its position unpowered",
    "pull": "Second part pulled along the joint axis (unset: either way)",
    "finish": "Surface finish",
}
# The sizes without which the main checks of a kind cannot run.
_REQUIRED = {
    "plain_pin": ("d", "length"),
    "slider": ("width", "length"),
    "rolling_bearing": ("C", "C0"),
    "power_screw": ("d", "lead", "length", "free_length"),
    "screw": ("d", "length"),
    "press_fit": ("d", "hub_od", "length", "interference"),
    "link": ("width", "thickness"),
    "shaft": ("d",),
    "gear": ("teeth_a", "teeth_b", "module", "pressure_angle", "face_width"),
    "belt": ("diameter_a", "strength"),
    "cam": ("force", "r1", "r2", "width"),
}
# What is taken when a value is left out, where that is one fixed thing.
_DEFAULTS = {
    "count": "1",
    "end_factor": "1",
    "k_across": "1",
    "eye_stress_factor": "3.5",
    "stress_factor": "1.5",
    "finish": "machined",
    "walls": "2",
    "line_width": "0.4 mm",
    "lubrication": "none",
    "clearance_of": "drawing",
    "backlash": "0",
    "helix_angle": "0",
    "hand": "right",
}
_UNITS = {
    _L: "mm",
    _F: "N",
    _N: "",
    units.ANGLE: "deg",
    _WEAR_RATE: "mm3/N/m",
    _H: "W/m2/K",
}


def _form(kind: str, sizes: dict, options: dict) -> dict:
    required = _REQUIRED.get(kind, ())
    labels = LABELS | ({"clearance": "Play across the guide"} if kind == "slider" else {})
    return {
        "dims": {
            key: {
                "label": labels[key],
                "unit": _UNITS[dims],
                "required": key in required,
                "default": _DEFAULTS.get(key),
                "sign": sign,
            }
            for key, (dims, sign, _) in sizes.items()
        },
        "options": {
            key: {
                "label": LABELS[key],
                "choices": list(choices or ("none", "grease", "oil")),
                "default": _DEFAULTS.get(key),
            }
            for key, choices in options.items()
        },
    }


def _field(label: str, unit: str = "", required: bool = False, default: str | None = None) -> dict:
    return {"label": label, "unit": unit, "required": required, "default": default}


_KIND_LABELS = {
    "plain_pin": "Pin in a plain hole or bush",
    "slider": "Sliding guide",
    "rolling_bearing": "Ball or roller bearing",
    "power_screw": "Screw and nut that moves something",
    "screw": "Fastening screws",
    "press_fit": "Press fit",
    "ball_joint": "Ball and socket",
    "link": "Bar between two joints",
    "shaft": "Turning shaft",
    "shape": "From its shape",
}


def _density(material) -> float | None:
    """kg/m3, nominal, for the mass of a part before any test."""
    found = material.props.get("density")
    return found.nominal if found else None


def schema() -> dict:
    """What a load case may hold, for building a form."""
    library = Library.load()
    return {
        "interfaces": {
            kind: {
                "label": _KIND_LABELS[kind],
                "joints": list(_FITS[kind][0]),
                "roles": list(spec["roles"]),
                **_form(kind, spec["sizes"], spec["options"]),
            }
            for kind, spec in INTERFACES.items()
        },
        "members": {
            kind: {"label": _KIND_LABELS[kind], **_form(kind, spec["sizes"], spec["options"])}
            for kind, spec in MEMBERS.items()
        },
        "gears": {"label": "Pair of meshing gears", **_form("gear", GEAR_SIZES, GEAR_OPTIONS)},
        "belts": {
            "label": "Belt or chain",
            "types": list(belt.KINDS),
            **_form("belt", belt.SIZES, {}),
        },
        "contacts": {"label": "Cam and follower", **_form("cam", CONTACT_SIZES, {})},
        "drive": {
            "joint": _field("Driven joint", required=True),
            "at": _field("Where a sliding drive pushes", default="on the joint's axis"),
            "speed": _field("Speed", "rpm"),
            "sweep": _field("Swings or slides from and to", "deg or mm"),
            "stroke_time": _field("Time for one stroke", "s"),
            "motor_torque": _field("Stall torque", "N*m"),
            "motor_force": _field("Stall force", "N"),
            "motor_speed": _field("Speed with no load", "rpm"),
            "motor_travel": _field("Servo travel", "deg or mm"),
            "gearbox_steady": _field("Gearbox limit, all the time", "N*m"),
            "gearbox_peak": _field("Gearbox limit, for a moment", "N*m"),
            "static_friction": _field("Friction at rest, times moving", default="1.25"),
            "continuous_share": _field("Share of stall it can hold", default="0.25"),
            "warm_up": _field("Warm-up time", "min", default="5 min"),
        },
        "output": {
            "joint": _field("Joint that should move"),
            "travel": _field("How far it should move", "deg or mm"),
        },
        "duty": {
            "life": _field("How long it should last", "h", True),
            "ambient": _field("Air temperature around it", "degC", default="25 degC"),
            "runs_for": _field("Runs for", "s"),
            "rests_for": _field("Then rests for", "min"),
            "starts": _field("Starts in an hour"),
        },
        "load": {
            "name": _field("Name of the load"),
            "body": _field("Part it acts on", required=True),
            "at": _field("Where on the part"),
            "force": _field("Force", "N"),
            "moment": _field("Twisting moment", "N*m"),
            "direction": _field("Direction", required=True, default="against_motion"),
            "schedule": _field("How it changes through the cycle"),
        },
        "gravity": {
            "direction": _field("Which way is down", default="-z"),
            "strength": _field("Strength of gravity", "m/s2", default="9.81 m/s2"),
        },
        "materials": [
            {"name": n, "family": library.get(n).kind, "density": _density(library.get(n))}
            for n in library.names()
        ],
    }


_OTHER = {"gear": "_teeth", "contact": "_cam"}
_SUGGESTED = {"revolute": "plain_pin", "cylindrical": "plain_pin", "prismatic": "slider"}


def _blanks(spec: dict) -> list[str]:
    """Commented-out lines for every size and option of one kind of thing."""
    lines = [f'# {k} = ""  # {what}' for k, (_, _, what) in spec["sizes"].items()]
    for name, choices in spec["options"].items():
        lines.append(f'# {name} = ""' + (f"  # {' or '.join(choices)}" if choices else ""))
    return lines


def _screw_blanks(mech: Mechanism) -> list[str]:
    """A table for screws, if the design has fixed joints that could be held by them."""
    fixed = [
        j
        for n, j in mech.joints.items()
        if j.kind == "fixed"
        and not j.closure
        and n not in mech.interfaces
        and n != f"{j.child}.ground"  # made by the reader, not a joint of the design
    ]
    if not fixed:
        return []
    first = fixed[0]
    spec = INTERFACES["screw"]
    names = ", ".join(j.name for j in fixed)
    lines = [
        "",
        f"# Fixed joints: {names}. One held by screws is checked if it has a table like this.",
        f"# [joint.{_key(first.name)}]",
        '# type = "screw"',
        *[line for line in _blanks(spec) if not line.startswith("# pull ")],
        *[f'# {role} = ""  # material of the {role}' for role in spec["roles"]],
        f"# The screws of {first.name} are stretched when {first.child} is pulled from "
        f"{first.parent}:",
        '# pull = ""  # "positive" if that pull points along +z of the first frame in the joint,',
        '#            # "negative" if against it. Leave it out if the load can be either way.',
    ]
    return lines


def _gear_blanks(mech: Mechanism, guess: str) -> list[str]:
    """A gear table to fill in, if two or more parts have teeth."""
    toothed = [n for n, b in mech.bodies.items() if "gear.teeth" in b.params]
    if len(toothed) < 2:
        return []
    turning = [j for j in mech.joints.values() if j.kind in ("revolute", "cylindrical")]
    turning.sort(key=lambda j: j.closure)
    carried = []  # (joint that turns it, gear, how many gears that joint turns)
    for gear in toothed:
        for joint in turning:
            group = [joint.child, *mech.fixed_to(joint.child)]
            if gear in group:
                carried.append((joint.name, gear, len(set(group) & set(toothed))))
                break
    carried.sort(key=lambda c: c[0] != guess)
    first = carried[0] if carried else None
    second = next((c for c in carried if first and c[0] != first[0]), None)
    names = ("mesh", "gear_mesh", "tooth_mesh")
    name = next(n for n in names if n not in mech.joints and n not in mech.bodies)
    lines = [
        "",
        f"# These parts have teeth: {', '.join(toothed)}. "
        "Give one [gear.NAME] table for each pair that meshes.",
        f"[gear.{name}]",
    ]
    materials, missing = [], set()
    for side, found in (("a", first), ("b", second)):
        joint, part, count = found or ("", "", 0)
        note = f"a guess: the joint that turns {part}" if found else "the joint that turns a gear"
        lines.append(f'# joint_{side} = "{joint}"  # {note}')
        if count > 1:
            lines.append(f'# part_{side} = "{part}"  # which gear on that joint meshes')
        params = mech.bodies[part].params if part else {}
        missing |= {k for k in ("module", "pressure_angle") if f"gear.{k}" not in params}
        material = (mech.bodies[part].material if part else None) or ""
        materials.append(f'# {side} = "{material}"  # material of the gear at joint_{side}')
    from_parts = {"teeth_a", "teeth_b", "module", "pressure_angle"} - missing
    sizes = {k: v for k, v in GEAR_SIZES.items() if k not in from_parts}
    lines += _blanks({"sizes": sizes, "options": {}}) + materials
    return lines + ["# internal = false  # true if one of the two is a ring gear"]


def _filled(lines: list[str], draft) -> list[str]:
    """The template with what a `measure.Draft` found. Guesses stay behind a '#'."""
    notes = {tuple(n["path"].split(".")): n for n in draft.notes}
    out, table = [], ()
    for line in lines:
        if line.startswith("["):
            group = tomllib.loads(line)
            table = (next(iter(group)),)
            inner = next(iter(group[table[0]]), None)
            table += (inner,) if inner else ()
        blank = re.match(r"# (\w+) = ", line)
        note = notes.get((*table, blank[1])) if blank else None
        if note:
            value = draft.loadcase
            for key in (*table, blank[1]):
                value = value[key]
            line = f"{blank[1]} = {_literal(value)}  # "
            guess = note["from"] == "guess"
            line = f"# {line}a guess: {note['why']}" if guess else line + note["why"]
        out.append(line)
    return out


def template(mech: Mechanism, draft=None) -> str:
    """Text of a load case for `mech`, with blanks to fill in.

    `draft`, from `measure.suggest`, fills in what the shapes of the parts settle.
    """
    moving = {n: j for n, j in mech.joints.items() if j.kind != "fixed"}
    turning = [n for n, j in moving.items() if j.kind == "revolute" and not j.closure]
    guess = (turning or list(moving) or ["joint name"])[0]
    bodies = ", ".join(mech.bodies)
    lines = [
        "# What the CAD cannot know about this mechanism.",
        "# Remove the '#' in front of a line and fill it in.",
        f"# Bodies: {bodies}",
    ]
    for name, body in mech.bodies.items():
        if body.params:
            refs = ", ".join(f"={name}.{p}" for p in body.params)
            lines.append(f"# Sizes of {name} you can refer to: {refs}")
    lines += [f"# Fit in the design: {kind}, {a} and {b}" for kind, a, b in mech.fits]
    limit = moving[guess].limit if guess in moving else None
    motion = ['# speed = "60 rpm"  # or: sweep = ["0 deg", "90 deg"] with stroke_time = "1 s"']
    if limit:
        unit, scale = ("mm", 1000) if moving[guess].kind == "prismatic" else ("deg", 180 / math.pi)
        low, high = (f'"{round(x * scale, 4):g} {unit}"' for x in sorted(limit))
        motion = [
            f"# sweep = [{low}, {high}]  # the limits of {guess} in the design",
            '# stroke_time = "1 s"  # time for one stroke',
        ]
    lines += [
        "",
        "# Which way is down, in the design's axes. Without it weight acts along -z.",
        "[gravity]",
        "# direction = [0, 0, -1]",
        '# strength = "9.81 m/s2"',
        "",
        "[drive]",
        f'# joint = "{guess}"  # a guess: the joint the motor turns or pushes',
        *motion,
        '# motor_torque = ""  # what the motor can give, such as "0.5 N*m" (motor_force to slide)',
        '# motor_speed = ""  # its speed with no load, such as "300 rpm" or "0.16 s/60 deg"',
        '# motor_travel = ""  # how far a servo can turn, such as "180 deg"',
        "",
        "[duty]",
        '# life = ""  # running time wanted, such as "200 h"',
        '# ambient = "25 degC"',
        '# runs_for = "60 s"  # with rests_for, for a machine that stands between runs',
        '# rests_for = "4 min"',
        "",
        "# A mechanism with nothing pushing on it needs: no_external_load = true (above [drive])",
        "# [[load]]",
        '# name = "work load"',
        f'# body = ""  # one of: {bodies}',
        '# at = ""  # a frame of that body, or ["0 mm", "0 mm", "0 mm"]; default its origin',
        '# force = ""  # such as "30 N" (or moment = "1 N*m")',
        '# direction = "against_motion"  # or [0, 0, -1] in world axes, or {part = [1, 0, 0]}',
    ]
    lines += _screw_blanks(mech)
    for name, joint in moving.items():
        kind = _SUGGESTED.get(joint.kind)
        lines += [
            "",
            f"# {joint.kind} joint between {joint.parent} and {joint.child}",
            f"[joint.{_key(name)}]",
            f'# type = "{kind or ""}"  # {", ".join(INTERFACES)}',
        ]
        if kind is None:
            continue
        spec = INTERFACES[kind]
        lines += _blanks(spec)
        child = mech.bodies.get(joint.child)
        parent = mech.bodies.get(joint.parent)
        made = ", ".join(f"{b.name} is {b.material}" for b in (parent, child) if b and b.material)
        if made:
            lines.append(f"# In the design, {made}.")
        # The child is the runner of a slide and is taken to hold the pin.
        for role, body in zip(spec["roles"], (child, parent), strict=True):
            material = body.material if body else None
            lines.append(f'# {role} = "{material or ""}"  # material of the {role}')
    lines += _gear_blanks(mech, guess)
    known = draft.loadcase.get("part", {}) if draft else {}
    for name, part in known.items():
        ends = [f'# {key} = ""' for key in ("type", "from", "to") if key in part]
        lines += ["", f"[part.{_key(name)}]", *ends, *_blanks(MEMBERS[part["type"]])]
        lines.append('# layers = "z"  # printing direction of the part: x, y or z')
    if draft:
        lines = _filled(lines, draft)
    for ask in draft.asks if draft else []:
        table, _, key = ask["path"].rpartition(".")
        if table.startswith("part.") and key == "type":
            lines += ["", f"# Not assessed. {ask['question']}", f"# [{table}]"]
            lines.append('# type = "link"')
            lines += ['# from = ""', '# to = ""', *_blanks(MEMBERS["link"])]
    lines += ["", "# A part that could bend, buckle or break can be checked as a straight bar."]
    for kind, spec in MEMBERS.items():
        lines += [
            "# [part.name]",
            f'# type = "{kind}"',
            '# from = ""  # joint at one end',
            '# to = ""  # joint at the other end',
            '# layers = "z"  # printing direction of the part: x, y or z',
            *_blanks(spec),
        ]
    return "\n".join(lines) + "\n"
