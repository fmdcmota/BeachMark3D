"""Small mechanisms for the tests of drives, and the sum that must close on them."""

import numpy as np
from fakes import exact

from beachmark3d.model import Body, Drive, Duty, Frame, GearMesh, Joint, Load, Mechanism


def body(name, at=(0, 0, 0)):
    return Body(
        name, placement=Frame(np.array(at, float)), com=np.zeros(3), inertia=np.zeros((3, 3))
    )


def two_shafts(second, torque, rot=None, rpm=60.0, on="b_wheel", ratio=None):
    """Shaft a along z at the origin, driven; shaft b at `second`, its axis the third column
    of `rot`, held back by `torque` N m."""
    rot = np.eye(3) if rot is None else np.array(rot, float)
    at_b = Frame(np.array(second, float), rot)
    b = Joint("jb", "revolute", "world", "b_wheel", at_b, Frame(rot=rot))
    if ratio is not None:
        b.follows, b.ratio = "ja", ratio
    mech = Mechanism("rig")
    mech.bodies.update({n: body(n, p) for n, p in (("a_wheel", (0, 0, 0)), ("b_wheel", second))})
    mech.joints.update(ja=Joint("ja", "revolute", "world", "a_wheel"), jb=b)
    mech.drive = Drive("ja", speed=rpm * 2 * np.pi / 60)
    mech.duty = Duty(exact(3600.0, "h"), exact(295.15, "degC"))
    mech.gravity = np.zeros(3)
    push = dict(kind="moment", direction="against_motion", vector=np.zeros(3))
    mech.loads = [Load("work", on, exact(torque, "N*m"), **push)]
    return mech


def mesh(mech, **sizes):
    dims = {k: exact(v) for k, v in sizes.items()}
    mech.gears["m"] = GearMesh("m", "ja", "jb", dims, {"a": "steel", "b": "steel"})
    return mech.gears["m"]


def closure(motion, mech, step=0):
    """Force and moment about the origin left over when everything from outside is added up:
    what the frame gives at the two shafts, and the load."""
    force, moment = np.zeros(3), np.zeros(3)
    for name in ("ja", "jb"):
        rot, at = motion.joint_rot[name][step], motion.joint_pos[name][step]
        f, m = rot @ motion.reaction[name][0, step, :3], rot @ motion.reaction[name][0, step, 3:]
        force, moment = force + f, moment + m + np.cross(at, f)
    for found in motion.applied.values():
        for load in found:
            if load.name == "work":
                force = force + load.force[0, step]
                moment = moment + load.couple[0, step]
    return force, moment
