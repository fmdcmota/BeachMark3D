"""The program against answers that other people worked out, and printed.

Each case here has a number from a textbook, a lecture page, a maker's page or a closed form,
and the number that the program's own code gives for the same inputs. `docs/PROOF.md` is the
table of them; this file writes it, and fails if the two come apart:

    python tests/test_published.py --write

A case that disagrees stays, with why. Do not widen a tolerance to make one agree.
"""

import math
import sys
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import numpy as np
import pytest
from fakes import Library, context, exact, steady, steel

from beachmark3d.checks import base, bearing, contact, fastener, gear, member, pin
from beachmark3d.model import (
    Body,
    Drive,
    Duty,
    Frame,
    GearMesh,
    Interface,
    Joint,
    Load,
    Mechanism,
)
from beachmark3d.sampling import Sampler
from beachmark3d.solver import solve

PAGE = Path(__file__).resolve().parents[1] / "docs" / "PROOF.md"
READ = "28 December 2026"

INCH, LBF = 0.0254, 4.4482216
PSI = LBF / INCH**2
RPM = math.pi / 30
A20 = math.radians(20)
Z = np.array([0.0, 0.0, 1.0])

JU = "https://mechanics.ju.se/"
SHIGLEY = "https://highered.mheducation.com/sites/dl/free/"
GEARS = (
    "Jönköping University, gear strength, example 1",
    JU + "MachineElements/gear-strength.html",
)
PLANETS = ("Jönköping University, planetary gears", JU + "MachineElements/planetary-gears.html")
BEARINGS = ("Jönköping University, bearings", JU + "MachineElements/bearings.html")
FITS = ("Jönköping University, shaft-hub joints", JU + "MachineElements/shaft-hub.html")
BOLTS = ("Jönköping University, bolted joints", JU + "MachineElements/bolts.html")
FATIGUE = ("Jönköping University, fatigue", JU + "SolidMechanics/Fatigue.html")
KINEMATICS = (
    "Jönköping University, rigid body kinematics",
    JU + "Kinematics/RigidBodyKinematics.html",
)
VIRTUAL = ("Jönköping University, virtual work, example 1", JU + "Kinetics/VirtualWork.html")
STRUTS = ("Jönköping University, buckling, example 1", JU + "SolidMechanics/Buckling.html")
MOTORS = ("Jönköping University, transmissions", JU + "MachineElements/transmissions.html")
CH7 = (
    "Shigley, Mechanical Engineering Design, ch. 7, example 7-1",
    SHIGLEY + "0070668612/365766/chapter07.pdf",
)
CH14 = ("Shigley, ch. 14 (metric edition)", SHIGLEY + "9814595284/1054140/Budynas_Chapter_14.pdf")
HERTZ = (
    "Budynas and Nisbett, tutorial 3-19, Hertz contact",
    SHIGLEY + "0071311130/365764/Ch03_Section19_Hertz_Contact_Stresses.pdf",
)
GCU = (
    "Glasgow Caledonian University, power screws tutorial, question 1",
    "https://edshare.gcu.ac.uk/3249/2/files_w11/EDA2_Power_Screws_Tut.pdf",
)
KOYO = (
    "Koyo (JTEKT), applied calculation examples 2 and 5",
    "https://www.jtekt.co.jp/products/bearing/en/support/bearing-knowledge/5-7000.html",
)
ROYMECH = ("Roymech, thread tables", "https://roymech.org/Useful_Tables/Screws/Thread_Calcs.html")
JOHNSON = (
    "Wikipedia, Johnson's parabolic formula",
    "https://en.wikipedia.org/wiki/Johnson%27s_parabolic_formula",
)
ARCHARD = ("Archard's law", "https://en.wikipedia.org/wiki/Archard_equation")
RAINFLOW = (
    "MathWorks, rainflow counting after ASTM E1049",
    "https://www.mathworks.com/help/signal/ref/rainflow.html",
)


@dataclass(frozen=True)
class Case:
    area: str
    name: str
    source: tuple[str, str]
    theirs: float
    unit: str
    ours: object  # () -> float
    within: float = 0.005  # relative: how near "agrees" means, given what was printed
    differs: str = ""  # why it does not agree; then `ours` is pinned to `here`
    here: float | None = None
    unsafe: str = ""  # said in the row where a differing answer of ours is the less careful one
    made: bool = False  # not printed: worked out here from the source's formula or counts
    digit: bool = False  # agrees, but the last digit printed is not the same


MARGIN = 0.005  # the most that a case called agreeing may be apart


# ---- small builders ---------------------------------------------------------------------


def body(name, where=(0.0, 0.0), turned=0.0):
    c, s = math.cos(turned), math.sin(turned)
    rot = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1.0]])
    frame = Frame(np.array([*where, 0.0]), rot)
    return Body(name, placement=frame, com=np.zeros(3), inertia=np.zeros((3, 3)))


def mechanism(bodies, joints, drive, **more):
    return Mechanism(
        "published",
        bodies={b.name: b for b in bodies},
        joints={j.name: j for j in joints},
        drive=drive,
        duty=Duty(exact(3600, "h"), exact(295.15, "degC")),
        gravity=np.zeros(3),
        **more,
    )


def along(x):
    return Frame(np.array([x, 0.0, 0.0]), np.eye(3))


def moment(on, size):
    return Load("work", on, exact(size, "N*m"), kind="moment", vector=Z, direction="against_motion")


def spur(name, a, b, za, zb, module, internal=False):
    sizes = dict(teeth_a=za, teeth_b=zb, module=module, pressure_angle=A20, face_width=0.02)
    dims = {k: exact(v) for k, v in sizes.items()}
    return GearMesh(name, a, b, dims, {"a": "steel", "b": "steel"}, internal)


def at_joint(kind, wrench, spin=0.0, slip=0.0, materials=None, library=None, options=None, **dims):
    """A check context with one interface of `kind` under a constant load."""
    values = {k: exact(v) for k, v in dims.items()}
    item = Interface("j", kind, values, materials or {}, options or {})
    motion = steady("j", wrench, spin, slip)
    ctx = context(motion, interfaces=(item,), library=library)
    if kind == "power_screw":
        ctx.mech.joints["j"].kind = "cylindrical"
    return ctx, item


# ---- gears ------------------------------------------------------------------------------


@cache
def gear_pair():
    """The 20/30 pair of module 4 mm: the pinion at 100 N m, b = 20 mm."""
    motion = steady("ja", [0] * 6)
    motion.spin = {"ja": np.full(72, 0.0), "jb": np.full(72, 0.0)}
    motion.mesh_force = {"m": np.full((1, 72), 2500 / math.cos(A20))}
    motion.joint_rot = {j: np.tile(np.eye(3), (72, 1, 1)) for j in ("ja", "jb")}
    motion.joint_pos = {"ja": np.zeros((72, 3)), "jb": np.tile([0.1, 0.0, 0.0], (72, 1))}
    ctx = context(motion, library=Library(steel(E=210e9, nu=0.3)))
    ctx.mech.joints = {j: Joint(j, "revolute", "base", j + "_gear") for j in ("ja", "jb")}
    ctx.mech.bodies = {n: Body(n, "steel") for n in ("ja_gear", "jb_gear")}
    return ctx, spur("m", "ja", "jb", 20, 30, 0.004)


def lewis(side):
    return gear.bending_yield(*gear_pair(), side).figures["bending stress"][0] / 1e6


def flank():
    return gear.flank_contact(*gear_pair(), "a").figures["peak contact pressure"][0] / 1e6


def contact_ratio():
    a, b = gear._contact_ratios(*(np.array([v]) for v in (20.0, 30.0, 0.004, A20)), False)
    return float((a + b)[0])


@cache
def solved_pair():
    bodies = [body("pinion"), body("wheel", (0.1, 0.0))]
    joints = [
        Joint("a", "revolute", "world", "pinion"),
        Joint("b", "revolute", "world", "wheel", along(0.1), follows="a", ratio=-2 / 3),
    ]
    mech = mechanism(
        bodies,
        joints,
        Drive("a", speed=10.0),
        gears={"m": spur("m", "a", "b", 20, 30, 0.004)},
        loads=[moment("wheel", 150.0)],
    )
    return solve(mech, Sampler(0), Library(steel()))


def speed_factor():
    """Kv of a metal gear at the pitch line speed of Shigley's example 14-1."""
    ctx, _ = gear_pair.__wrapped__()
    speed = 5.65487 / (18 * 0.004 / 2)
    ctx.motion.spin = {"ja": np.full(72, speed), "jb": np.full(72, -speed * 18 / 30)}
    g = gear._setup(ctx, spur("m", "ja", "jb", 18, 30, 0.004), "a")
    return float(g.driven[0, 0] / g.signed[0, 0])


def cast_iron_contact():
    load = 1.5 * 1700 / math.cos(A20) / 0.038  # Kv Wt / (F cos phi), N/m
    return (contact.line_contact(load, 0.0082, 0.0257, 207e9, 0.292, 100e9, 0.211)[0] / 1e6).item()


@cache
def planetary(held):
    """Sun 15, three planets of 15, ring 45, module 1.5 mm, one of the three held still."""
    spots = [
        0.0225 * np.array([math.cos(t), math.sin(t), 0.0]) for t in 2 * math.pi * np.arange(3) / 3
    ]
    drive = "ring" if held == "sun" else "sun"
    joints = [
        Joint("sun", "revolute", "world", "sun"),
        Joint("arm", "revolute", "world", "carrier"),
        Joint("ring", "revolute", "world", "ring"),
    ]
    for j in joints:
        if j.name == ("arm" if held == "carrier" else held):
            j.follows, j.ratio = drive, 0.0
    bodies = [body("sun"), body("carrier"), body("ring")]
    meshes = []
    for i, spot in enumerate(spots):
        joints.append(Joint(f"pin{i}", "revolute", "carrier", f"planet{i}", Frame(spot, np.eye(3))))
        bodies.append(body(f"planet{i}", spot[:2]))
        meshes.append(spur(f"in{i}", "sun", f"pin{i}", 15, 15, 0.0015))
        meshes.append(spur(f"out{i}", f"pin{i}", "ring", 15, 45, 0.0015, True))
    speed = {"ring": 3000, "carrier": 3000, "sun": 3000}[held] * RPM
    mech = mechanism(
        bodies,
        joints,
        Drive(drive, speed=speed),
        gears={m.name: m for m in meshes},
        loads=[moment("carrier", 4.48)] if held == "ring" else [],
    )
    return solve(mech, Sampler(0), Library(steel()))


def turning(held, joint):
    return float(planetary(held).spin[joint][0]) / RPM


def planet_tooth():
    return float(np.abs(planetary("ring").mesh_force["in0"][0, 0])) * math.cos(A20)


def planet_pin():
    return float(np.hypot(*planetary("ring").reaction["pin0"][0, 0, :2]))


# ---- bearings ---------------------------------------------------------------------------


def ball(fr, fa, rpm, c, c0, f0):
    ctx, item = at_joint("rolling_bearing", [fr, 0, fa, 0, 0, 0], spin=rpm * RPM, C=c, C0=c0, f0=f0)
    return ctx, item


def bearing_figure(name, *args):
    return bearing.fatigue_life(*ball(*args)).figures[name][0]


SKF_6210 = (3000, 37100, 23200, 14)


def static_safety():
    return float(bearing.static_load(*ball(900, 0, 66, 13500, 6550, 14)).reserve[0])


# ---- screws -----------------------------------------------------------------------------


def stress_area(d):
    ctx, item = at_joint(
        "screw", [0, 0, 1000, 0, 0, 0], materials={"screw": "steel", "nut": "steel"}, d=d,
        length=d,
    )  # fmt: skip
    return fastener.screw_overload(ctx, item).figures["stress area"][0] * 1e6


def raising_torque():
    ctx, item = at_joint(
        "power_screw",
        [0, 0, 6000, 0, 0, 0],
        materials={"screw": "steel", "nut": "steel"},
        library=Library(mu=0.073),
        d=0.024,
        pitch=0.004,
        lead=0.008,
        length=0.03,
    )
    return float(fastener.screw_core(ctx, item).figures["torque"][0])


def thread_torque():
    """The torque taken by the thread of an M12 tightened to 37.8 kN, mu 0.15."""
    ctx, item = at_joint("screw", [0] * 6, d=0.012, thread_friction=0.15)
    d, p = np.array([0.012]), np.array([0.00175])
    tau, _ = fastener._tightening(ctx, item, d, p, np.array([37800.0]))
    return float(tau[0] * math.pi * (d[0] - 0.938194 * p[0]) ** 3 / 16)


def bolt_swing():
    """Stress amplitude in a preloaded M12 under a load from 0 to 20 kN."""
    ctx, item = at_joint(
        "screw",
        [0] * 6,
        materials={"screw": "steel", "nut": "steel"},
        d=0.012,
        length=0.012,
        preload=37800,
        thread_factor=1.0,
    )
    ctx.motion.reaction["j"][:, :36, 2] = 20000
    return fastener.screw_fatigue(ctx, item).figures["alternating stress"][0] / 1e6


def column(slender, grade):
    """Critical stress in MPa of a screw whose core has this slenderness."""
    core = 0.012 - 1.226869 * 0.00175
    ctx, item = at_joint(
        "power_screw",
        [0, 0, 1000, 0, 0, 0],
        materials={"screw": "steel", "nut": "steel"},
        library=Library(grade),
        d=0.012,
        pitch=0.00175,
        lead=0.00175,
        length=0.02,
        free_length=slender * core / 4,
    )
    return fastener.screw_buckling(ctx, item).figures["critical stress"][0] / 1e6


ALUMINIUM = steel(E=73.1e9, yield_strength=324e6)
S355 = steel(E=210e9, yield_strength=355e6)


# ---- press fits -------------------------------------------------------------------------


def press(check, interference, d=0.06, od=0.118, length=0.04, hub=(210e9, 0.3)):
    library = Library(steel(E=210e9, nu=0.3), steel("hub", E=hub[0], nu=hub[1]), mu=0.15)
    ctx, item = at_joint(
        "press_fit",
        [0] * 6,
        materials={"shaft": "steel", "hub": "hub"},
        library=library,
        d=d,
        hub_od=od,
        interference=interference,
        length=length,
    )
    return check(ctx, item)


def fit_figure(check, name, interference, **more):
    return press(check, interference, **more).figures[name][0]


def fit_torque(interference, d=0.06, **more):
    return fit_figure(fastener.press_slip, "grip", interference, d=d, **more) * d / 2


PULLEY = dict(d=0.03, od=0.06, length=0.03, hub=(70e9, 0.33))


# ---- shafts, fatigue --------------------------------------------------------------------


def shaft_example():
    ksi = 1000 * PSI
    d = 1.1 * INCH
    sigma = 32 * 1260 * LBF * INCH / (math.pi * d**3)
    tau = 16 * 1100 * LBF * INCH / (math.pi * d**3)
    alt, mean = member.de_goodman(sigma, 0.0, 0.0, tau, 1.58, 1.39)
    return float(base.goodman(mean - alt, mean + alt, 29.3 * ksi, 10.0, 105 * ksi, 1e6)[0])


def printed_goodman():
    """Jönköping's shaft: equivalent amplitude 107 MPa, mean 116 MPa, Se 238, Su 700."""
    return float(base.goodman(116 - 107, 116 + 107, 238.0, 7.52, 700.0, 1e6)[0])


def printed_life():
    """The same shaft with the bending moment doubled; slope 1/0.133."""
    return float(base.goodman(116 - 214, 116 + 214, 238.0, 1 / 0.133, 700.0, 1e6)[1])


def counted(points, m=5.0):
    """Full cycles of the largest swing that do the harm of the history, on a slope m."""
    history = np.array(points, float)[:, None]
    return float(base.stress_cycles(history, m)[0])


PAGE_TURNS = [340, -100, 180, 20, 260, -240, 120, -40]
ASTM_TURNS = [-2, 1, -3, 5, -1, 3, -4, 4]


def harm(cycles, m=5.0):
    top = max(r for _, r in cycles)
    return sum(n * (r / top) ** m for n, r in cycles)


# ---- mechanisms -------------------------------------------------------------------------


@cache
def slider_crank():
    r, rod = 0.125, 0.35
    bodies = [body("crank"), body("rod", (r, 0)), body("slider", (r + rod, 0))]
    turn = np.column_stack([np.cross(Z, [1.0, 0, 0]), Z, [1.0, 0, 0]])  # joint z along x
    rail = Frame(np.zeros(3), turn)
    joints = [
        Joint("A", "revolute", "world", "crank"),
        Joint("B", "revolute", "crank", "rod", along(r)),
        Joint("guide", "prismatic", "world", "slider", rail, rail),
        Joint("C", "revolute", "rod", "slider", along(rod), along(0.0), closure=True),
    ]
    joints[2].slide = r + rod
    push = Load(
        "piston", "slider", exact(5000, "N"), vector=np.array([-1.0, 0, 0]), direction="with_world"
    )
    mech = mechanism(bodies, joints, Drive("A", speed=1.0), loads=[push])
    return solve(mech, Sampler(0), Library(), steps=720)


def largest_moment():
    return float(np.abs(slider_crank().effort[0]).max())


def linkage(o, b, a, c, speed, sweep):
    """Crank c-b driven, rocker o-a, coupler a-b: drawn at this pose, swept by `sweep` rad."""
    o, b, a, c = (np.array(p, float) for p in (o, b, a, c))

    def facing(p, q):
        return math.atan2(*(q - p)[::-1])

    def seen(name, at):
        return Frame(np.r_[at, 0.0], np.eye(3)) if name is None else along(float(at))

    t_crank, t_coupler, t_rocker = facing(c, b), facing(b, a), facing(o, a)
    crank = float(np.linalg.norm(b - c))
    coupler = float(np.linalg.norm(a - b))
    rocker = float(np.linalg.norm(a - o))
    bodies = [
        body("crank", c, t_crank),
        body("coupler", b, t_coupler),
        body("rocker", o, t_rocker),
    ]
    joints = [
        Joint("drive", "revolute", "world", "crank", seen(None, c)),
        Joint("B", "revolute", "crank", "coupler", along(crank)),
        Joint("out", "revolute", "world", "rocker", seen(None, o)),
        Joint("A", "revolute", "coupler", "rocker", along(coupler), along(rocker), closure=True),
    ]
    drive = Drive(
        "drive", mode="sweep", start=t_crank, stop=t_crank + sweep, stroke_time=abs(sweep) / speed
    )
    mech = mechanism(bodies, joints, drive)
    return solve(mech, Sampler(0), Library(), steps=720)


@cache
def three_bar():
    """Example 7: O at the origin, C at (250, 50), CB 75 at 30 degrees, OA 100, AB 182 mm."""
    t = math.radians
    c = np.array([0.25, 0.05])
    a = 0.1 * np.array([math.sin(t(18.43)), math.cos(t(18.43))])
    start = t(29.0)  # sweep through 30 degrees
    b = c + 0.075 * np.array([-math.sin(start), math.cos(start)])
    ab = math.hypot(0.175, 0.05)
    # the pose at 29 degrees: A on the circle about O and the circle about B, near the printed one
    for _ in range(30):
        miss = np.array([np.linalg.norm(a) - 0.1, np.linalg.norm(a - b) - ab])
        jac = np.array([a / np.linalg.norm(a), (a - b) / np.linalg.norm(a - b)])
        a = a - np.linalg.solve(jac, miss)
    motion = linkage((0, 0), b, a, c, 5.0, t(2.0))
    ratio = motion.spin["out"] / motion.spin["drive"]
    return motion, ratio


def three_bar_speed():
    motion, ratio = three_bar()
    angle = (motion.drive - motion.drive.min())[:360]
    order = np.argsort(angle)
    return float(5.0 * np.interp(math.radians(1.0), angle[order], ratio[:360][order]))


def three_bar_acceleration():
    motion, ratio = three_bar()
    angle = (motion.drive - motion.drive.min())[:360]
    order = np.argsort(angle)
    near = [math.radians(v) for v in (0.8, 1.2)]
    low, high = np.interp(near, angle[order], ratio[:360][order])
    return float(5.0**2 * (high - low) / (near[1] - near[0]))


def hydraulic_crank():
    """Example 6: OB 120 mm at 20 degrees from vertical, AB 300 mm, the slider 50 mm up."""
    t = math.radians(19.0)
    r, rod, h = 0.12, 0.3, 0.05

    def at(angle):
        b = r * np.array([math.sin(angle), math.cos(angle)])
        return b, np.array([b[0] + math.sqrt(rod**2 - (b[1] - h) ** 2), h])

    b, a = at(t)
    turn = np.column_stack([np.cross(Z, [1.0, 0, 0]), Z, [1.0, 0, 0]])
    rail = Frame(np.array([0.0, h, 0.0]), turn)
    facing = math.atan2(b[1], b[0])
    bodies = [body("crank", (0, 0), facing), body("rod", b, math.atan2(*(a - b)[::-1]))]
    bodies.append(body("slider", a))
    joints = [
        Joint("O", "revolute", "world", "crank"),
        Joint("B", "revolute", "crank", "rod", along(r)),
        Joint("guide", "prismatic", "world", "slider", rail, Frame(np.zeros(3), turn)),
        Joint("A", "revolute", "rod", "slider", along(rod), along(0.0), closure=True),
    ]
    joints[2].slide = float(a[0])
    # the crank goes from 19 to 21 degrees from the vertical, which is clockwise
    drive = Drive("O", mode="sweep", start=facing, stop=facing - math.radians(2.0), stroke_time=1.0)
    motion = solve(mechanism(bodies, joints, drive), Sampler(0), Library(), steps=720)
    angle = (motion.drive.max() - motion.drive)[:360]  # turned from the drawn pose, clockwise
    order = np.argsort(angle)
    per = (motion.spin["O"][:360] / motion.slip["guide"][:360])[order]
    return float(-2.0 * np.interp(math.radians(1.0), angle[order], per))


def motor_left():
    """The torque a motor of 0.15 N m stall and 5000 rpm has left at 3930 rpm."""
    from beachmark3d.checks.run import run_checks

    arm = body("arm")
    drive = Drive("A", speed=3930 * RPM, effort=exact(0.15, "N*m"))
    drive.no_load = exact(5000 * RPM, "rpm")
    mech = mechanism(
        [arm], [Joint("A", "revolute", "world", "arm")], drive, loads=[moment("arm", 0.0322)]
    )
    library, sampler = Library(), Sampler(0)
    motion = solve(mech, sampler, library)
    modes, _ = run_checks(base.Context(mech, motion, sampler, library))
    stall = next(m for m in modes if m.id == "drive.stall")
    return stall.figures["available there"][0]


# ---- wear -------------------------------------------------------------------------------

K = 2e-14  # m2/N, the wear rate of the stand-in library


def slider_depth():
    """A flat face 20 by 30 mm under 100 N, rubbing at 0.1 m/s for one second: um."""
    ctx, item = at_joint(
        "slider",
        [0, 100, 0, 0, 0, 0],
        slip=0.1,
        materials={"runner": "plastic", "rail": "steel"},
        width=0.02,
        length=0.03,
    )
    return pin.slider_wear(ctx, item).figures["depth per cycle"][0] * 1e6


def bush_depth():
    """An 8 mm pin turning once in a 10 mm bush under 100 N: um at the worst spot."""
    ctx, item = at_joint(
        "plain_pin",
        [100, 0, 0, 0, 0, 0],
        spin=2 * math.pi,
        materials={"pin": "steel", "bush": "plastic"},
        d=0.008,
        length=0.01,
    )
    return pin.bush_wear(ctx, item).figures["depth per cycle"][0] * 1e6


# ---- the cases --------------------------------------------------------------------------

CASES = (
    Case("Gears", "Tooth force along the line of action, 100 N m on 20 teeth of module 4",
         GEARS, 2660.0, "N",
         lambda: float(np.abs(solved_pair().mesh_force["m"]).max()), 0.001),
    Case("Gears", "Lewis bending stress, 20 teeth", GEARS, 97.05, "MPa",
         lambda: lewis("a"), 0.001),
    Case("Gears", "Lewis bending stress, 30 teeth", GEARS, 87.05, "MPa",
         lambda: lewis("b"), 0.001),
    Case("Gears", "Contact pressure at the pitch point", GEARS, 772.0, "MPa", flank, 0.002,
         digit=True),
    Case("Gears", "Contact ratio, 20 and 30 teeth", GEARS, 1.605, "", contact_ratio, 0.001),
    Case("Gears", "Speed factor of a cut metal gear at 5.655 m/s", CH14, 1.92703, "",
         speed_factor, 0.001),
    Case("Gears", "Contact pressure, steel pinion on cast iron wheel (example 14-3)", CH14,
         511.5, "MPa", cast_iron_contact, 0.005),
    Case("Gears", "Lewis form factor used for 18 teeth (example 14-1)", CH14, 0.296, "",
         lambda: float(gear.form_factor(np.array([18.0]))[0]), 0.001,
         "The example says 18 teeth and then uses 0.296, which its own table gives for 16. "
         "The table gives 0.309 for 18, which is what is used here.", 0.309),
    Case("Planetary", "Carrier speed, ring held, sun at 3000 rpm", PLANETS, 750, "rpm",
         lambda: turning("ring", "arm"), 0.001),
    Case("Planetary", "Planet speed on its pin, ring held", PLANETS, -2250, "rpm",
         lambda: turning("ring", "pin0"), 0.001),
    Case("Planetary", "Ring speed, carrier held", PLANETS, -1000, "rpm",
         lambda: turning("carrier", "ring"), 0.001),
    Case("Planetary", "Tooth force, 4.48 N m out, three planets", PLANETS, 33.2, "N",
         planet_tooth, 0.002),
    Case("Planetary", "Force on a planet pin of the same stage", PLANETS, 66.4, "N",
         planet_pin, 0.002),
    Case("Bearings", "Equivalent load of a 6210, 7 kN radial and 2.15 kN axial", BEARINGS,
         7.09, "kN", lambda: bearing_figure("equivalent load", 7000, 2150, *SKF_6210) / 1000,
         0.003),
    Case("Bearings", "Rating life of that bearing at 3000 rpm", BEARINGS, 797, "h",
         lambda: bearing_figure("L10 life", 7000, 2150, *SKF_6210) / 3600, 0.005),
    Case("Bearings", "The same under 10 kN radial", BEARINGS, 284, "h",
         lambda: bearing_figure("L10 life", 10000, 2150, *SKF_6210) / 3600, 0.005),
    Case("Bearings", "Equivalent load of a 6308, 3.5 kN radial and 1 kN axial", KOYO, 3.78, "kN",
         lambda: bearing_figure("equivalent load", 3500, 1000, 800, 50900, 24000, 13.2) / 1000,
         0.002),
    Case("Bearings", "Life of the rating chosen to last 10 000 h (example 5)", KOYO, 10000, "h",
         lambda: bearing_figure("L10 life", 2000, 300, 1600, 19730, 9300, 12.8) / 3600, 0.002),
    Case("Bearings", "Static safety factor of a 6204 under 900 N", BEARINGS, 7.3, "",
         static_safety, 0.005),
    Case("Screws", "Tensile stress area, M5", ROYMECH, 14.1825, "mm2",
         lambda: stress_area(0.005), 0.001),
    Case("Screws", "Tensile stress area, M8", ROYMECH, 36.6085, "mm2",
         lambda: stress_area(0.008), 0.001),
    Case("Screws", "Tensile stress area, M12", ROYMECH, 84.2665, "mm2",
         lambda: stress_area(0.012), 0.001),
    Case("Screws", "Thread torque tightening an M12 to 37.8 kN (52 % of the printed 89.1 N m)",
         BOLTS, 46.3, "N m", thread_torque, 0.01, made=True),
    Case("Screws", "Torque to raise 6 kN on a two-start screw", GCU, 20.22, "N m",
         raising_torque, 0.002,
         "The printed 20.22 includes 7.66 N m of collar friction, which is not counted here; "
         "the thread alone is 12.56 by their square-thread formula. The program takes a "
         "trapezoidal thread, whose 15 degree flanks add 1.4 %. Add a collar's torque "
         "yourself where there is one.", 12.737, unsafe="unsafe with a collar"),
    Case("Screws", "Stress swing in a preloaded M12 bolt, load 0 to 20 kN", BOLTS, 30, "MPa",
         bolt_swing, 0.02,
         "The program ignores the stiffness of the clamped plates and puts the whole load on "
         "the screw. On a stiff joint like this one that overstates the swing four times. It "
         "errs on the safe side, but it can call a good bolted joint a failing one.", 118.64),
    Case("Columns", "Euler and Johnson meet: aluminium at slenderness 66.7", JOHNSON, 162, "MPa",
         lambda: column(66.7, ALUMINIUM), 0.002, made=True),
    Case("Columns", "Johnson column, aluminium at slenderness 40 (their formula)", JOHNSON,
         324 - (324 / (2 * math.pi)) ** 2 * 40**2 / 73100, "MPa",
         lambda: column(40, ALUMINIUM), 0.001, made=True),
    Case("Columns", "What a pinned S355 tube of 707.5 mm2 can carry at slenderness 150", STRUTS,
         58, "kN", lambda: column(150, S355) * 707.5 / 1000, 0.01,
         "The page gives two figures. Euler's load for a straight column is 65 kN, and the "
         "program's 65.17 agrees with that. The Eurocode 3 design resistance, which allows for "
         "a tube that is not quite straight, is 58 kN, and the program is 12 % above it: not on "
         "the safe side. It has no allowance for crookedness at any length.",
         65.17, unsafe="unsafe"),
    Case("Columns", "The same tube at slenderness 75", STRUTS, 170, "kN",
         lambda: column(75, S355) * 707.5 / 1000, 0.01,
         "The page gives the Eurocode 3 design resistance, which allows for a tube that is not "
         "quite straight. The program uses Johnson's parabola for a straight column, which is "
         "12 % higher here: not on the safe side. Keep a reserve on a mid-length column.",
         190.8, unsafe="unsafe"),
    Case("Press fits", "Contact pressure, 72 um on a 60 mm shaft, hub 118 mm", FITS, 93.4, "MPa",
         lambda: fit_figure(fastener.press_split, "hoop stress", 72e-6) / 1e6
         / ((118**2 + 60**2) / (118**2 - 60**2)), 0.001),
    Case("Press fits", "Hoop stress at the bore of that hub", FITS, 159, "MPa",
         lambda: fit_figure(fastener.press_split, "hoop stress", 72e-6) / 1e6, 0.005),
    Case("Press fits", "Von Mises stress at the bore", FITS, 221, "MPa",
         lambda: fit_figure(fastener.press_split, "bore stress", 72e-6) / 1e6, 0.005),
    Case("Press fits", "Torque before it slips, 23 um before fitting, mu 0.15, 40 mm long", FITS,
         650, "N m", lambda: fit_torque(23e-6), 0.005,
         "Pressing the parts together flattens the roughness and loses interference: by DIN "
         "7190, as the page gives it, 0.8 times the sum of the two roughness depths, here 8.2 "
         "of the 23 um. The page's answer with that loss is 650 N m; 1010 without it. The "
         "program does not take the loss off, so it says 56 % more grip than there is: not on "
         "the safe side. Type the interference with the loss already taken off.",
         1012.6, unsafe="unsafe"),
    Case("Press fits", "Contact pressure, aluminium pulley, 27 um left after smoothing", FITS,
         28.3, "MPa",
         lambda: fit_figure(fastener.press_slip, "pressure", 27e-6, **PULLEY) / 1e6, 0.003),
    Case("Press fits", "Torque before that pulley slips", FITS, 180, "N m",
         lambda: fit_torque(27e-6, **PULLEY), 0.005),
    Case("Contact", "Half width, iron wheel on steel flat, 800 lbf (converted)", HERTZ,
         1.214e-2 * INCH * 1000, "mm",
         lambda: float(contact.line_contact(800 * LBF / (2 * INCH), 3 * INCH, np.inf,
                       14.5e6 * PSI, 0.211, 30e6 * PSI, 0.292)[1]) * 1000, 0.002, digit=True),
    Case("Contact", "Peak pressure of the same contact", HERTZ, 20980 * PSI / 1e6, "MPa",
         lambda: float(contact.line_contact(800 * LBF / (2 * INCH), 3 * INCH, np.inf,
                       14.5e6 * PSI, 0.211, 30e6 * PSI, 0.292)[0]) / 1e6, 0.002),
    Case("Contact", "Largest shear under it", HERTZ, 6298 * PSI / 1e6, "MPa",
         lambda: float(contact.line_contact(800 * LBF / (2 * INCH), 3 * INCH, np.inf,
                       14.5e6 * PSI, 0.211, 30e6 * PSI, 0.292)[2]) / 1e6, 0.002, digit=True),
    Case("Fatigue", "Safety factor of a shaft shoulder, DE-Goodman", CH7, 1.62, "",
         shaft_example, 0.002),
    Case("Fatigue", "Goodman safety factor of a second shaft", FATIGUE, 1.62, "",
         printed_goodman, 0.005, digit=True),
    Case("Fatigue", "Its life with the bending moment doubled", FATIGUE, 5.67e5, "cycles",
         printed_life, 0.005, digit=True),
    Case("Fatigue", "Rainflow count of a repeating block, as full cycles of its largest swing",
         FATIGUE, harm([(1, 160), (1, 360), (1, 160), (1, 580)]), "",
         lambda: counted(PAGE_TURNS), 0.001, made=True),
    Case("Fatigue", "Rainflow count of the ASTM E1049 history", RAINFLOW,
         harm([(0.5, 3), (1.5, 4), (0.5, 6), (1.0, 8), (0.5, 9)]), "",
         lambda: counted(ASTM_TURNS), 0.001,
         "ASTM's example counts the history once, with half cycles at the ends. A mechanism "
         "repeats its cycle, so the program counts it as repeating, where the halves close "
         "into whole cycles.", 1.3061, made=True),
    Case("Mechanisms", "Largest crank moment of a slider-crank under 5 kN", VIRTUAL, 664, "N m",
         largest_moment, 0.002),
    Case("Mechanisms", "Rocker speed of a three-bar linkage, crank at 5 rad/s", KINEMATICS,
         3.782, "rad/s", three_bar_speed, 0.003),
    Case("Mechanisms", "Rocker acceleration of the same linkage", KINEMATICS, -20.66, "rad/s2",
         three_bar_acceleration, 0.01),
    Case("Mechanisms", "Crank speed of an offset slider-crank, slider at 2 m/s", KINEMATICS,
         16.455, "rad/s", hydraulic_crank, 0.003),
    Case("Motors", "Torque left at 3930 rpm, 0.15 N m stall and 5000 rpm", MOTORS, 0.0322, "N m",
         motor_left, 0.005, digit=True),
    Case("Wear", "Flat slider: depth is k F s / area", ARCHARD, K * 100 * 0.1 / 6e-4 * 1e6, "um",
         slider_depth, 0.001, made=True),
    Case("Wear", "Pin turning in a bush: depth with the load spread over d x L", ARCHARD,
         K * 100 / (0.008 * 0.01) * math.pi * 0.008 * 1e6, "um", bush_depth, 0.001,
         "A round pin does not press evenly on d x L. The program takes a cosine pressure over "
         "half the bore, whose peak is 4/pi = 1.27 times the mean, so its worst spot wears that "
         "much faster. That the pressure is a cosine is itself an assumption.",
         K * 4 * 100 / 0.01 * 1e6, made=True),
)  # fmt: skip


@cache
def answer(i: int) -> float:
    return float(CASES[i].ours())


def agrees(case: Case, ours: float) -> bool:
    return abs(ours - case.theirs) <= case.within * abs(case.theirs)


def number(x: float) -> str:
    if abs(x) >= 1e5:
        return f"{x:.3g}"
    if abs(x) >= 1e4:
        return f"{x:.0f}"
    return f"{x:.4g}"


def page() -> str:
    rows, apart, sources = [], [], {}
    for i, case in enumerate(CASES):
        ours = answer(i)
        sources.setdefault(case.source, len(sources) + 1)
        gap = 100 * (ours / case.theirs - 1)
        said = "0.0 %" if abs(gap) < 0.05 else f"{gap:+.1f} %"
        if case.unsafe:
            said += f", {case.unsafe}"
        if case.differs:
            said += f" **({len(apart) + 1})**"
            apart.append(f"**{len(apart) + 1}. {case.name}.** {case.differs}")
        unit = f" {case.unit}" if case.unit else ""
        mark = (" †" if case.made else "") + (" ‡" if case.digit else "")
        rows.append(
            f"| {case.area} | {case.name} [{sources[case.source]}] "
            f"| {number(case.theirs)}{unit}{mark} "
            f"| {number(ours)}{unit} | {said} |"
        )
    agree = sum(not c.differs for c in CASES)
    unsafe = sum(bool(c.unsafe) for c in CASES)
    digit = sum(c.digit for c in CASES)
    listed = [f"{n}. [{name}]({url})" for (name, url), n in sources.items()]
    return "\n".join(
        [
            "# How the numbers compare with other people's",
            "",
            "**No physical test has been done.** Nothing here compares a prediction with a part "
            "that broke or wore. It shows that the program computes what textbooks and published "
            "examples compute, and where it does not. Friction, wear and printed strength are "
            "uncertain far beyond the last digit below. There is a "
            "[wear test you can run](../experiments/bush_wear/README.md).",
            "",
            f"{len(CASES)} cases: {agree} agree to within {100 * MARGIN:g} %, {len(apart)} "
            f"differ, and each of those says why. In {unsafe} of those the program is on the "
            "unsafe side, and the row says so.",
            "",
            f"The third column comes from outside the program (pages read {READ}), the fourth "
            "from the program's own code. † marks a figure that no page printed: the test works "
            "it out from the source's formula or counts, with a wear rate (2e-14 m2/N) or a "
            f"fatigue slope (5) chosen here. ‡ marks the {digit} cases that agree although the "
            "last digit printed is not the same. `tests/test_published.py` writes this page "
            "and fails if it drifts.",
            "",
            "| Area | Case [source] | Outside | Here | Difference |",
            "|---|---|---|---|---|",
            *rows,
            "",
            "## Where they differ",
            "",
            "\n\n".join(apart),
            "",
            "## Sources",
            "",
            *listed,
            "",
            "## What this does not show",
            "",
            "Most cases check one formula with its inputs given. Few follow a whole machine from "
            "drawing to failure, and no published answer was found for wear of a printed joint. "
            "Heat, layer strength, stress on a part's drawn shape and the ranking itself are not "
            "compared here; see [VALIDATION.md](VALIDATION.md) and [CHECKS.md](CHECKS.md).",
            "",
        ]
    )


@pytest.mark.parametrize("i", range(len(CASES)), ids=[c.name for c in CASES])
def test_published(i):
    case, ours = CASES[i], answer(i)
    if case.differs:
        assert ours == pytest.approx(case.here, rel=0.002)
        assert not agrees(case, ours), "it agrees now: take the reason off"
    else:
        assert agrees(case, ours), f"published {case.theirs}, here {ours}"
        assert abs(ours / case.theirs - 1) <= MARGIN, "the page says agreeing cases are this near"


def test_the_page_is_what_these_give():
    assert len(CASES) >= 20
    assert PAGE.read_text(encoding="utf-8") == page(), "run python tests/test_published.py --write"


if __name__ == "__main__":
    if "--write" in sys.argv:
        PAGE.write_text(page(), encoding="utf-8", newline="\n")
    else:
        for n, c in enumerate(CASES):
            try:
                got = answer(n)
                flag = "differs" if c.differs else "ok" if agrees(c, got) else "BAD"
            except Exception as error:  # noqa: BLE001
                got, flag = f"{type(error).__name__}: {error}", "ERR"
            print(f"{flag:8}{c.name[:60]:62}{c.theirs:<12.5g}{got}")
