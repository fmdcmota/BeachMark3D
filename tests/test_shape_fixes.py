import numpy as np
import pytest
from test_shape import make

from beachmark3d.partdown.part import face_frame, read_part
from beachmark3d.partdown.shape import read_shape

# ---- faces and joint frames


@pytest.mark.parametrize("plane", ["xy", "xz", "yz"])
@pytest.mark.parametrize("role", ["top", "bottom", "start", "end"])
@pytest.mark.parametrize("down", ["false", "true"])
def test_face_frame_matches_the_drawn_hole(tmp_path, plane, role, down):
    path = make(
        tmp_path,
        f"sketch s on {plane}(3) {{ b = rect(60, 40) }}\np = extrude(s, 8, down: {down})\n"
        f"h = hole(p.{role}, at: [10, 5], d: 4, depth: 3)\n"
        f"frame f = place(p.{role}, at: [10, 5])",
    )
    made, part = read_shape(path), read_part(path, {})
    (surface,) = made.cylinders
    if role in ("top", "bottom") and plane != "xy":
        # A side face of the plate: where it is depends on the outline, which is not built here.
        assert "f" not in part.frames and "needs solid geometry" in part.failed["f"]
        return
    frame = part.frames["f"]
    # The drilled surface ends on the face, and runs along its normal.
    np.testing.assert_allclose(surface.origin + surface.axis * surface.end, frame.origin, atol=1e-9)
    np.testing.assert_allclose(surface.axis, frame.rot[:, 2], atol=1e-9)


def test_face_directions_on_upright_sketches(tmp_path):
    part = read_part(
        make(
            tmp_path,
            "sketch s on xz { b = rect(60, 40) }\np = extrude(s, 8)\n"
            "frame a = place(p.start, at: [10, 5])\nframe b = place(p.end, at: [10, 5])\n"
            "sketch t on yz { b = rect(60, 40) }\nq = extrude(t, -8)\n"
            "frame c = place(q.start, at: [10, 5])",
        ),
        {},
    )
    # xz runs to -y. Its start at y = 0 faces +y, where the face's x is world -x.
    for name, at in (("a", (-10, 0, 5)), ("b", (10, -8, 5))):
        np.testing.assert_allclose(part.frames[name].origin * 1000, at, atol=1e-9)
    # A negative height runs to -x, so the start is the cap at x = 0, facing +x (face x is +y).
    np.testing.assert_allclose(part.frames["c"].origin * 1000, (0, 10, 5), atol=1e-9)
    np.testing.assert_allclose(part.frames["c"].rot[:, 2], (1, 0, 0), atol=1e-9)


def test_face_frame_of_a_mirrored_sketch(tmp_path):
    part = read_part(make(tmp_path, "sketch s on xz { b = rect(60, 40) }\np = extrude(s, 8)"), {})
    before = face_frame(part, "p", "end", np.array([0.010, 0.005]))
    axes, *rest = part.caps["p"]
    for flip in ([-1, 1, 1], [1, -1, 1], [1, 1, -1]):
        part.caps["p"] = (axes * flip, *rest)
        after = face_frame(part, "p", "end", np.array([0.010, 0.005]))
        np.testing.assert_allclose(after.origin, before.origin * flip, atol=1e-12)
        np.testing.assert_allclose(after.rot[:, 0], before.rot[:, 0] * flip, atol=1e-12)
