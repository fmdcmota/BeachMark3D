"""Mates files as the SolidWorks macro writes them, for the machines of mesh_parts."""

import json

import numpy as np

from beachmark3d.cad.meshfile import mass_properties

CIRCLE, PLANE, CYLINDER = 2, 3, 4
COINCIDENT, CONCENTRIC, PARALLEL, DISTANCE, GEAR, LOCK, SLOT = 0, 1, 3, 5, 10, 16, 21


def component(name, machine, fixed=False, material="", number=1, **more):
    """The component of the use `name` of `machine`, as SolidWorks names it."""
    uses, parts = machine
    use = next(u for u in uses if u.name == name)
    rot, origin = use.frame.rot, use.frame.origin
    volume = mass_properties(parts[use.part].points, parts[use.part].triangles)[0] * 1e-9
    return {
        "name": f"{use.part}-{number}",
        "file": f"{use.part}.SLDPRT",
        "suppressed": False,
        "fixed": fixed,
        "transform": [*rot.T.ravel().tolist(), *origin.tolist(), 1, 0, 0, 0],
        "material": material,
        "mass": volume * 1000,
        "volume": volume,
        **more,
    }


def entity(component, kind, at, way):
    """`at` in mm, in the assembly."""
    way = np.array(way, float) / np.linalg.norm(way)
    return {
        "component": component,
        "kind": kind,
        "params": [*(np.array(at, float) / 1000).tolist(), *way.tolist(), 0, 0],
    }


def mate(name, kind, *entities, **more):
    return {"name": name, "type": kind, "suppressed": False, "entities": list(entities), **more}


def axes(name, a, b, at, way=(0, 0, 1)):
    return mate(name, CONCENTRIC, entity(a, CYLINDER, at, way), entity(b, CYLINDER, at, way))


def faces(name, a, b, at, normal=(0, 0, 1), kind=COINCIDENT, **more):
    other = -np.array(normal, float)
    return mate(name, kind, entity(a, PLANE, at, normal), entity(b, PLANE, at, other), **more)


def written(components, mates) -> str:
    return json.dumps(
        {
            "format": "beachmark3d-mates",
            "version": 1,
            "solidworks": "33.0",
            "assembly": "machine.SLDASM",
            "components": components,
            "mates": mates,
        }
    )
