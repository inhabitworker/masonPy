"""Early sampling retains occupancy, coherent islands and topology across projection."""

from collections import Counter
import unittest

from masonpy import Wall, WallGeometry, shape_wall
from masonpy.models import Stone
from masonpy.app.workbench import WorkbenchSession


class SurfaceSamplingTests(unittest.TestCase):
    def wall(self):
        wall = Wall(12, 8)
        wall.add_stone(Stone(0, 0, 0, 6, 8))
        wall.add_stone(Stone(1, 6, 0, 6, 4))
        wall.add_stone(Stone(2, 6, 4, 6, 4))
        return wall

    def test_uniform_cells_and_occupancy_unchanged(self):
        wall = self.wall()
        before = wall.to_dict(), wall.occupancy
        shaped = shape_wall(wall, surface_spacing=1)
        self.assertEqual(sum(len(f) for f in shaped.surfaces.values()), 96)
        self.assertTrue(
            all(len(f) == 4 for faces in shaped.surfaces.values() for f in faces)
        )
        self.assertEqual((wall.to_dict(), wall.occupancy), before)

    def test_projection_and_resolution_do_not_change_topology(self):
        shaped = shape_wall(
            self.wall(), surface_spacing=1, distortion=0.5, joint_width=0.2
        )
        signatures = []
        for mode, roundness, resolution in [
            ("flat", 0, 1),
            ("projected", 0.2, 2),
            ("projected", 1, 64),
        ]:
            result = WallGeometry(
                shaped, mode=mode, roundness=roundness, resolution=resolution
            ).to_dict(include_roles=True, include_polygons=True)
            signatures.append(
                [(s["faces"], s["polygon_roles"]) for s in result["stones"]]
            )
        self.assertEqual(signatures[0], signatures[1])
        self.assertEqual(signatures[0], signatures[2])

    def test_trimmed_distorted_softened_shells_are_closed(self):
        for distortion in (0, 0.5, 1):
            shaped = shape_wall(
                self.wall(),
                surface_spacing=0.75,
                distortion=distortion,
                joint_width=0.2,
                corner_softening=0.5,
            )
            result = WallGeometry(shaped, depth=0.25).to_dict(
                include_roles=True, include_polygons=True
            )
            for stone in result["stones"]:
                points = [tuple(round(v, 7) for v in p) for p in stone["vertices"]]
                edges = Counter(
                    (points[a], points[b])
                    for face in stone["faces"]
                    for a, b in zip(face, face[1:] + face[:1])
                )
                self.assertTrue(
                    all(n == 1 and edges[b, a] == 1 for (a, b), n in edges.items())
                )

    def test_workbench_reuses_wall_and_persists_spacing(self):
        session = WorkbenchSession(width=12, height=8)
        session.generate_all()
        before = session.wall.to_dict()
        session.apply_shape(surface_spacing=1, distortion=0.25, joint_width=0.2)
        session.build_3d({"primitive": "none"})
        session.apply_shape(surface_spacing=0.5, distortion=0.25, joint_width=0.2)
        self.assertEqual(session.wall.to_dict(), before)
        self.assertEqual(session.shape_result.settings.surface_spacing, 0.5)

    def test_full_ring_has_no_artificial_seam_sidewalls(self):
        wall = Wall(12, 4, wrap_x=True)
        wall.add_stone(Stone(0, 0, 0, 12, 4))
        shaped = shape_wall(wall, surface_spacing=1)
        mesh = WallGeometry(shaped, mode="projected", depth=0.25).to_dict(
            include_roles=True, include_polygons=True
        )["stones"][0]
        points = [tuple(round(v, 7) for v in p) for p in mesh["vertices"]]
        edges = Counter(
            (points[a], points[b])
            for face in mesh["faces"]
            for a, b in zip(face, face[1:] + face[:1])
        )
        self.assertTrue(all(n == 1 and edges[b, a] == 1 for (a, b), n in edges.items()))

    def test_sampling_limits_are_validated(self):
        for value in (-1, float("nan"), True):
            with self.assertRaises(ValueError):
                shape_wall(self.wall(), surface_spacing=value)
        with self.assertRaisesRegex(ValueError, "250,000"):
            shape_wall(self.wall(), surface_spacing=0.001)
