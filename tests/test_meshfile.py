"""The mesh file of one part."""

import numpy as np
import pytest
from mesh_parts import pin, plate

from beachmark3d.cad import meshfile


def test_written_and_read_back_alike():
    part = plate("lever", 30, 20, 6, [8, 0])
    part.color = "#c9d1ee"
    found = meshfile.read(meshfile.write(part))
    assert found.name == "lever" and found.color == "#c9d1ee" and found.closed
    assert found.points == pytest.approx(part.points, abs=1e-5)
    assert sorted(map(sorted, found.triangles.tolist())) == sorted(
        map(sorted, part.triangles.tolist())
    )
    (hole,) = found.cylinders
    assert hole.hole and hole.radius == pytest.approx(0.004) and hole.end == pytest.approx(0.006)
    assert found.gaps == [] and found.node["op"] == "mesh"


def test_volume_centre_and_inertia():
    part = plate("block", 30, 20, 6, [0])
    found = meshfile.read(meshfile.write(part))
    assert found.volume == pytest.approx(3600)
    assert found.com == pytest.approx([15, 10, 3])
    want = 3600 / 12 * np.array([20**2 + 6**2, 30**2 + 6**2, 30**2 + 20**2])
    assert np.diag(found.inertia) == pytest.approx(want, rel=1e-6)
    round_ = meshfile.read(meshfile.write(pin("pin", 8, 20)))
    assert round_.volume == pytest.approx(np.pi * 16 * 20, rel=0.01)


def test_a_face_that_was_not_read_is_kept_with_its_effect():
    part = pin("body", 8, 10)
    part.gaps = [("2 faces (offset surface)", "closed with flat covers, so it is not weighed")]
    (gap,) = meshfile.read(meshfile.write(part)).gaps
    assert gap.what == "2 faces (offset surface)" and "not weighed" in gap.effect
    part.closed = False
    assert len(meshfile.read(meshfile.write(part)).gaps) == 2


def test_flats_name_their_triangles():
    part = plate("block", 10, 10, 2, [0])
    text = meshfile.write(part)
    import json

    data = json.loads(text)
    triangles = meshfile.unpack(data)[1]
    points = meshfile.unpack(data)[0]
    assert len(data["flats"]) == 6
    for *_, nx, ny, nz, first, count in data["flats"]:
        along = points[triangles[first : first + count]] @ [nx, ny, nz]
        assert np.ptp(along) < 1e-5


@pytest.mark.parametrize("text", ["", "{}", '{"mesh": 2}', '{"mesh": 1, "v": "!!", "t": ""}', "[]"])
def test_other_files_are_refused(text):
    with pytest.raises(ValueError):
        meshfile.read(text)
