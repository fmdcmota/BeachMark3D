"""The neutral description of a mechanism that every analysis works from.

Nothing here knows about Partdown. An importer builds a `Mechanism`, the load case adds
what the CAD cannot know, and the solver and checks read only these types. All numbers
are SI. Every number that affects a result is a `Value`, which carries where it came from.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

import numpy as np

SCHEMA_VERSION = 1
GROUND = "world"


class Origin(StrEnum):
    """Where a number came from, from most to least trusted."""

    USER = "user"  # typed in the load case
    DESIGN = "design"  # read from the CAD source
    GEOMETRY = "geometry"  # measured from solids
    TABLE = "table"  # the built-in material table
    DEFAULT = "default"  # assumed by this tool


@dataclass(frozen=True)
class Value:
    """A number with its spread and its source.

    `low` and `high` are the 5th and 95th percentiles. Without them the number is taken
    as exact.
    """

    nominal: float
    unit: str  # unit used to print it; `nominal` itself is SI
    origin: Origin
    source: str = ""
    low: float | None = None
    high: float | None = None
    note: str = ""

    @property
    def assumed(self) -> bool:
        return self.origin in (Origin.DEFAULT, Origin.TABLE)


@dataclass(frozen=True)
class Frame:
    """A position and orientation. The columns of `rot` are the x, y and z axes."""

    origin: np.ndarray = field(default_factory=lambda: np.zeros(3))
    rot: np.ndarray = field(default_factory=lambda: np.eye(3))

    def __matmul__(self, other: Frame) -> Frame:
        return Frame(self.origin + self.rot @ other.origin, self.rot @ other.rot)

    def inverse(self) -> Frame:
        return Frame(-self.rot.T @ self.origin, self.rot.T)


@dataclass
class Body:
    """A rigid part. `placement` is its pose in the world as designed."""

    name: str
    material: str | None = None
    mass: Value | None = None
    com: np.ndarray | None = None  # in the body's own axes, m
    inertia: np.ndarray | None = None  # about the centre of mass, body axes, kg m2
    made_by: str | None = None
    build_dir: np.ndarray | None = None  # printing direction in body axes; None = unknown
    placement: Frame = field(default_factory=Frame)
    frames: dict[str, Frame] = field(default_factory=dict)
    params: dict[str, Value] = field(default_factory=dict)
    source: str = ""
    # The mesh file of an imported part, beside the design file.
    drawing: str = ""
    # Its sizes were changed, and a mass written in the design cannot follow them.
    resized: bool = field(default=False, metadata={"drawn": True})
    # What the part looks like, for drawing it. No check reads these, and the JSON form
    # of a mechanism leaves them out.
    shape: dict | None = field(default=None, metadata={"drawn": True})
    shape_gaps: list = field(default_factory=list, metadata={"drawn": True})
    # (a point, the direction it was drawn along) at the middle of the toothed stretch
    teeth: tuple | None = None
    cylinders: list = field(default_factory=list, metadata={"drawn": True})
    # (corners in mm, triangles) of an imported part, in its own axes
    mesh: tuple | None = field(default=None, metadata={"drawn": True})
    color: str | None = field(default=None, metadata={"drawn": True})
    # name -> (label, low, high) of each parameter the part declares; the limits are SI
    param_info: dict = field(default_factory=dict, metadata={"drawn": True})


@dataclass
class Joint:
    """A connection between two bodies.

    The two frames are stored so that they coincide when the joint's coordinates are
    zero: both z axes point the same way, whatever the CAD convention was. A positive
    coordinate turns or slides the child about or along the parent frame's z.
    """

    name: str
    kind: str  # fixed, revolute, prismatic, cylindrical, ball, pin_slot, rides
    parent: str
    child: str
    frame_parent: Frame = field(default_factory=Frame)
    frame_child: Frame = field(default_factory=Frame)
    closure: bool = False  # closes a loop, so it does not place its child
    turn: float = 0.0  # designed rotation, rad
    slide: float = 0.0  # designed travel, m
    limit: tuple[float, float] | None = None  # rad or m
    follows: str | None = None
    ratio: float = 1.0  # SI: this coordinate per unit of the followed one
    lead: float | None = None  # m of travel per rad, for a screw
    free: bool = False
    source: str = ""


@dataclass
class Interface:
    """What two bodies touch with at a joint.

    `kind` is one of plain_pin, slider, rolling_bearing, power_screw, screw, press_fit.
    `dims` holds the sizes and options that the checks for that kind ask for by name.
    """

    joint: str
    kind: str
    dims: dict[str, Value] = field(default_factory=dict)
    materials: dict[str, str] = field(default_factory=dict)  # role -> material name
    options: dict[str, str] = field(default_factory=dict)  # e.g. support, lubrication
    source: str = ""
    # The clearance in the drawing, where the load case gives none. Only the fit uses it.
    drawn_clearance: Value | None = None
    # The faces in the drawing that can take a thrust along a pin, as (way, inside diameter,
    # outside diameter). `way` is 1 where the parent pushes the child along +z of the joint.
    drawn_faces: list[tuple[float, float, float]] = field(default_factory=list)


@dataclass
class GearMesh:
    """Two gears in contact. Each turns with the child body of its joint.

    `part_a` and `part_b` name the gears themselves where they are fixed to that body.
    """

    name: str
    joint_a: str
    joint_b: str
    dims: dict[str, Value] = field(default_factory=dict)  # teeth_a, teeth_b, module, ...
    materials: dict[str, str] = field(default_factory=dict)  # a, b
    internal: bool = False  # b is a ring gear
    source: str = ""
    part_a: str = ""
    part_b: str = ""
    # As drawn, along the shafts: the length over which both gears have teeth, and the
    # distance between their teeth where there is none. None where it cannot be seen.
    drawn_overlap: tuple[float, float] | None = None
    # The share of the face width given that is side by side as drawn, where that is less than
    # all of it. A share, so that a trial with wider teeth widens what carries too.
    covered: float = 1.0
    options: dict[str, str] = field(default_factory=dict)  # hand, must_hold


@dataclass
class Spring:
    """A push or pull spring between two points, or a twist spring on a turning joint."""

    name: str
    kind: str  # push, pull, twist
    a: str = GROUND
    at_a: np.ndarray = field(default_factory=lambda: np.zeros(3))  # in the part's axes, m
    b: str = GROUND
    at_b: np.ndarray = field(default_factory=lambda: np.zeros(3))
    joint: str = ""  # of a twist spring
    dims: dict[str, Value] = field(default_factory=dict)
    wire: str = ""
    ends: str = "squared"
    support: str = "pivoted"
    source: str = ""


@dataclass
class Contact:
    """A cam or roller contact whose force the user has given."""

    name: str
    dims: dict[str, Value] = field(default_factory=dict)
    materials: dict[str, str] = field(default_factory=dict)
    source: str = ""


@dataclass
class Clutch:
    """A friction clutch, a brake or a one-way clutch between two bodies on one axis.

    Engaged, it holds `b` to `a` in turning and carries a torque. Free, it carries none.
    """

    name: str
    a: str
    b: str
    kind: str = "friction"  # or one_way
    dims: dict[str, Value] = field(default_factory=dict)  # surfaces, od, id, friction, ...
    stops: str = ""  # of a one-way: which way b cannot turn, with_input or against_input
    source: str = ""


@dataclass
class Member:
    """A body treated as a straight bar between two of its frames."""

    body: str
    kind: str  # link or shaft
    start: str  # joint name at one end
    end: str  # joint name at the other
    dims: dict[str, Value] = field(default_factory=dict)
    options: dict[str, str] = field(default_factory=dict)
    source: str = ""


STATIC_FRICTION = Value(
    1.25, "", Origin.DEFAULT, "friction at rest over friction in motion", 1.0, 1.6
)
CONTINUOUS_SHARE = Value(
    0.25,
    "",
    Origin.DEFAULT,
    "share of the stall torque a motor can give all the time (Pololu says about 25%, "
    "Robotis 20% for its XL-320)",
    0.2,
    0.3,
)
WARM_UP = Value(
    300.0, "min", Origin.DEFAULT, "warm-up time constant of a small motor", 60.0, 1200.0
)


@dataclass
class Drive:
    """The motion that is imposed on one joint, and what is available to impose it.

    `continuous` turns at `speed`. `sweep` goes from `start` to `stop` and back with a
    cosine profile, taking `stroke_time` each way.
    """

    joint: str
    mode: str = "continuous"
    speed: float = 0.0  # rad/s
    start: float = 0.0
    stop: float = 0.0
    stroke_time: float = 0.0
    effort: Value | None = None  # available torque N m, or force N
    no_load: Value | None = None  # speed with nothing to push, where `effort` falls to nothing
    travel: float | None = None  # how far a servo can turn or push, rad or m
    servo: bool = False
    at: np.ndarray | None = None  # where a sliding drive pushes, on the part; None: on the axis
    static: Value = STATIC_FRICTION
    share: Value = CONTINUOUS_SHARE
    motor: str = ""  # the name of the motor chosen from the table, if one was
    gearbox_steady: Value | None = None  # torque its gearbox takes all the time
    gearbox_peak: Value | None = None  # and for a moment
    warm_up: Value = WARM_UP

    @property
    def rated(self) -> bool:
        """Whether `effort` is known to be the torque at standstill."""
        return self.no_load is not None or self.servo

    @property
    def period(self) -> float:
        if self.mode == "continuous":
            return 2 * np.pi / abs(self.speed)
        return 2 * self.stroke_time


@dataclass(frozen=True)
class Output:
    """The joint whose motion the machine is for."""

    joint: str
    travel: float | None = None  # how far it should move, rad or m


@dataclass
class Load:
    """An external load on one body.

    `direction` is `against_motion`, `with_world` or `with_body`. The last two use
    `vector`, a unit vector. `schedule` scales the load through the cycle as pairs of
    (fraction of the cycle, scale).
    """

    name: str
    body: str
    size: Value
    point: np.ndarray = field(default_factory=lambda: np.zeros(3))  # body axes, m
    kind: str = "force"  # or moment
    direction: str = "against_motion"
    vector: np.ndarray | None = None
    schedule: list[tuple[float, float]] | None = None
    source: str = ""
    pull_of: str = ""  # the tied joint whose belt or rack force this load is
    at: str = ""  # the name of the frame at `point`, where it was given by name


@dataclass
class Duty:
    life: Value  # running time wanted, s
    ambient: Value  # K
    # Where it stands between runs: how long each run and each rest are, s.
    runs_for: float | None = None
    rests_for: float | None = None
    starts: float = 0.0  # starts and stops in an hour of running


@dataclass(frozen=True)
class Gap:
    """Something that was found but could not be used, and what that costs."""

    where: str
    reason: str
    effect: str = ""
    source: str = ""


@dataclass
class Proposal:
    """A joint that the shapes of an imported assembly suggest. It is part of the mechanism
    only once a person has accepted it."""

    id: str
    parts: list[str]  # the holder, or the side with the pin, first
    kind: str  # "" where the shapes do not say
    trust: str  # likely, check or ask
    why: str
    state: str = "open"  # open, accepted, changed or rejected
    at: np.ndarray | None = None  # a point on its axis as drawn, m
    axis: np.ndarray | None = None
    holders: list[str] = field(default_factory=list)  # who else could hold a loose pin
    holder: str = ""  # the part that holds it
    like: str = ""  # the id of the first proposal that is a copy of this one
    bearing: str = ""  # the size of the ball bearing that turns here
    limit: tuple[float, float] | None = None  # as for a joint, where a mate gave one


@dataclass
class Mechanism:
    name: str
    bodies: dict[str, Body] = field(default_factory=dict)
    joints: dict[str, Joint] = field(default_factory=dict)
    interfaces: dict[str, Interface] = field(default_factory=dict)  # by joint name
    gears: dict[str, GearMesh] = field(default_factory=dict)
    belts: dict = field(default_factory=dict)  # checks.belt.Belt
    clutches: dict[str, Clutch] = field(default_factory=dict)
    shifts: dict[str, list[str]] = field(default_factory=dict)  # gear name -> what it engages
    gear_engaged: str = ""  # the gear the test runs in
    contacts: dict[str, Contact] = field(default_factory=dict)
    springs: dict[str, Spring] = field(default_factory=dict)
    members: dict[str, Member] = field(default_factory=dict)  # by body name
    drive: Drive | None = None
    output: Output | None = None
    loads: list[Load] = field(default_factory=list)
    duty: Duty | None = None
    gravity: np.ndarray = field(default_factory=lambda: np.array([0.0, 0.0, -9.80665]))
    down_given: bool = False  # which is otherwise assumed, and said so
    gaps: list[Gap] = field(default_factory=list)
    pairs: list[dict] = field(default_factory=list)  # found by experiment (experiments.py)
    own_materials: list[dict] = field(default_factory=list)  # [[material]] of the load case
    printer: dict[str, Value] = field(default_factory=dict)  # fit lost, one_side, both_sides
    missing: dict[str, list[str]] = field(default_factory=dict)  # file -> bodies it would draw
    fits: list[tuple[str, str, str]] = field(default_factory=list)  # kind, body, body
    # Joints and parts that the load case has a table for but has not given a type.
    open_joints: list[str] = field(default_factory=list)
    open_parts: list[str] = field(default_factory=list)
    # The person's own words, read by no check: a reason for each input, and who the report is by.
    why: dict[str, str] = field(default_factory=dict)
    title: dict[str, str] = field(default_factory=dict)
    source: str = ""
    # Of a design read from another CAD: file, writer, sha1, left_out, remarks, ground.
    imported: dict = field(default_factory=dict)
    proposals: list[Proposal] = field(default_factory=list)
    schema: int = SCHEMA_VERSION
    # Let a loop that does not quite close take up the play given at its joints.
    slack: bool = field(default=False, metadata={"drawn": True})

    def fixed_to(self, body: str, through_fits: bool = False) -> dict[str, Joint]:
        """Bodies that move as one with `body`, and the joint on `body` that leads to each.

        A fixed joint with an interface to check, such as a press fit, is not counted
        unless `through_fits`: its load is worked out like that of any other joint.
        """
        found: dict[str, Joint] = {}
        queue = [(body, None)]
        while queue:
            here, first = queue.pop(0)
            for joint in self.joints.values():
                if joint.kind != "fixed" or joint.closure:
                    continue
                if joint.name in self.interfaces and not through_fits:
                    continue
                if here not in (joint.parent, joint.child):
                    continue
                other = joint.child if here == joint.parent else joint.parent
                if other in (GROUND, body) or other in found:
                    continue
                found[other] = first or joint
                queue.append((other, found[other]))
        return found

    def unmeshed_gears(self) -> list[str]:
        """Parts whose design has gear teeth that no gear mesh uses."""
        used = {
            part or getattr(self.joints.get(joint), "child", "")
            for g in self.gears.values()
            for part, joint in ((g.part_a, g.joint_a), (g.part_b, g.joint_b))
        }
        return [n for n, b in self.bodies.items() if "gear.teeth" in b.params and n not in used]
