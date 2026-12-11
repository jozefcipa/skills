# /// script
# requires-python = ">=3.11"
# dependencies = ["embreex", "numpy", "opencv-python-headless", "pillow", "scipy", "trimesh"]
# ///
"""Run: uv run test_studio.py. Checks the geometry on a box with a knob, seen from a known camera."""
import cv2
import numpy as np
import trimesh
from scipy.spatial import ConvexHull

import studio


def device(folder):
    body = trimesh.creation.box([80, 50, 30], trimesh.transformations.translation_matrix([0, 0, 15]))
    knob = trimesh.creation.cylinder(9, 12, transform=trimesh.transformations.translation_matrix([22, 0, 36]))
    body.export(folder / 'body.stl')
    knob.export(folder / 'knob.stl')


def main():
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as tmp:
        device(Path(tmp))
        solid = studio.Solid(Path(tmp))
    real = studio.Camera([np.log(2400), np.log(330), np.radians(-60), np.radians(32), .02, -.03, .04], solid, 750)

    # the camera is found again from the outline and three corners
    seen = real.project(solid.hull)
    outline = seen[ConvexHull(seen).vertices]
    points = [{'mm': p, 'px': real.project(np.array(p, float)).tolist()} for p in ([40, -25, 30], [-40, -25, 30], [40, 25, 30])]
    cam, at, edge = studio.fit_camera(solid, outline, 750, points, 2300)
    assert at.max() < .5 and edge.max() < .5, (at, edge)
    assert np.linalg.norm(cam.position - real.position) < 12, cam.position

    # tipping is a rigid motion and ends exactly on the table, in every direction
    for degrees in range(0, 360, 15):
        rot, move = studio.tipped(solid, studio.direction(cam, degrees), np.radians(8))
        assert np.allclose(rot @ rot.T, np.eye(3)) and np.isclose(np.linalg.det(rot), 1)
        assert abs((solid.hull @ rot.T + move)[:, 2].min()) < 1e-9
        # and the side it leans to goes down
        top = solid.middle + [0, 0, 30]
        assert (rot @ top + move - top) @ studio.direction(cam, degrees) > 0

    # the cutout completes what the first guess missed, here the lower half
    img = np.full((750, 1000, 3), 235, np.uint8)
    cv2.fillPoly(img, [outline.astype(np.int32)], (40, 60, 70))
    full = cv2.fillPoly(np.zeros((750, 1000), np.uint8), [outline.astype(np.int32)], 1) > 0
    half = full & (np.arange(750)[:, None] < outline[:, 1].mean())
    found = studio.Photo.cut_out(img, half) > .5
    assert (found != full).sum() < .02 * full.sum()
    print('ok')


if __name__ == '__main__':
    main()
