"""Helical gears: what a helix angle changes in a pair of spur gears.

The module and the pressure angle are those measured square to the tooth (the normal ones,
as cutters and catalogues give them). A helix angle above zero is a right-hand helix on gear
a, below zero a left-hand one; the mate has the other hand, or the same in a ring gear.
Shigley ch. 13.
"""

from __future__ import annotations

import numpy as np


def nominal(mesh) -> float:
    """The helix angle of gear a in rad, 0 for a spur pair."""
    value = mesh.dims.get("helix_angle")
    return 0.0 if value is None else value.nominal


def transverse(module, alpha, psi):
    """Module and pressure angle in the plane across the shaft."""
    return module / np.cos(psi), np.arctan(np.tan(alpha) / np.cos(psi))


def virtual_teeth(teeth, psi):
    """The teeth of the spur gear whose form factor a helical tooth takes."""
    return teeth / np.cos(psi) ** 3


def overlap_ratio(width, module, psi):
    """What the slant of the teeth adds to the contact ratio. `module` is the normal one."""
    return width * np.abs(np.sin(psi)) / (np.pi * module)


def column(gear, sigma, tangent, radial, axial):
    """The unit tooth normal of a mesh, as what it does to the bodies.

    `tangent`, `radial` and `axial` are the same for unit forces along the pitch line, towards
    the other shaft and along gear a's shaft. `sigma` says which flank carries.
    """
    c, s = np.cos(gear["alpha"]), np.sin(gear["alpha"])
    out = c * tangent + sigma * s * radial
    lean = gear.get("lean", 0.0)
    if not lean:
        return out
    return (out + c * lean * axial) / np.sqrt(1 + (c * lean) ** 2)
