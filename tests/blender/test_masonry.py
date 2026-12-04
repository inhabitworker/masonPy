"""Run inside Blender: saved recipes, connected islands, semantic labels and rebuild safety."""

import importlib
from collections import Counter
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest

import bpy
import bmesh

# --source is a development-only bootstrap. Release tests use the installed ZIP.
arguments = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
if "--source" in arguments:
    root = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(root / "src"), str(root / "blender")]
    import zipfile

    dependency = Path(arguments[arguments.index("--pyclipper-wheel") + 1])
    extracted = tempfile.TemporaryDirectory()
    with zipfile.ZipFile(dependency) as archive:
        archive.extractall(extracted.name)
    sys.path.insert(0, extracted.name)
    addon = importlib.import_module("masonpy_blender")
    addon.register()
else:
    import addon_utils

    module_name = "bl_ext.masonry_test.masonpy_blender"
    addon_utils.enable(module_name, default_set=False)
    addon = importlib.import_module(module_name)

from masonpy.configuration import (
    DEFAULT_BUILD_SETTINGS,
    DEFAULT_SHAPE_SETTINGS,
    DEFAULT_WALL_SETTINGS,
)


def add(**kwargs):
    result = bpy.ops.mesh.add_masonry(**kwargs)
    assert result == {"FINISHED"}, result
    return bpy.context.object


def signature(obj):
    return (
        [tuple(v.co) for v in obj.data.vertices],
        [tuple(p.vertices) for p in obj.data.polygons],
    )


def attr(obj, name):
    return [value.value for value in obj.data.attributes[name].data]


class MasonryTests(unittest.TestCase):
    def test_front_coarsening_keeps_shells_rims_uvs_and_nonfront_faces(self):
        for settings in (dict(mode="flat", joint_width=0), dict(primitive="tube", distortion=.3)):
            with self.subTest(**settings):
                obj = add(width=24, height=12, subdivision_level=1, **settings)

                def evaluate():
                    obj.update_tag()
                    bpy.context.view_layer.update()
                    return obj.evaluated_get(bpy.context.evaluated_depsgraph_get())

                def detail(evaluated):
                    mesh = evaluated.data
                    points = [tuple(v.co) for v in mesh.vertices]
                    uv = mesh.uv_layers["MasonPy Texture"].data
                    untouched = Counter()
                    roles = attr(evaluated, "masonry_face_role")
                    ids = attr(evaluated, "masonry_stone_id")
                    for face, role, stone_id in zip(mesh.polygons, roles, ids):
                        if role != 1:
                            corners = frozenset((points[v], tuple(uv[i].uv))
                                                for v, i in zip(face.vertices, face.loop_indices))
                            untouched[role, stone_id, corners] += 1
                    rim = Counter(frozenset(points[i] for i in edge.vertices)
                                  for edge, weight in zip(mesh.edges, attr(evaluated, addon.live.FRONT_RIM))
                                  if weight > .999)
                    return roles.count(1), untouched, rim

                before, protected, rim = detail(evaluate())
                self.assertEqual(bpy.ops.mesh.masonry_front_coarsening(), {"FINISHED"})
                coarsened = evaluate()
                after, other_faces, retained_rim = detail(coarsened)
                self.assertLess(after, before)
                self.assertEqual(other_faces, protected)
                self.assertEqual(retained_rim, rim)
                self.assert_islands(coarsened, closed=True)
                self.assertNotIn(addon.coarsen.SAVED_SEAMS, coarsened.data.attributes)
                self.assertEqual(bpy.ops.mesh.masonry_front_coarsening(remove=True), {"FINISHED"})
                self.assertEqual(detail(evaluate()), (before, protected, rim))

    def test_quarry_face_has_per_stone_edge_distance_and_bounded_relief(self):
        obj = add(width=24, height=12, mode="flat", joint_width=0,
                  subdivision_level=1, unit_scale=.00031)

        def evaluate():
            obj.update_tag()
            bpy.context.view_layer.update()
            return obj.evaluated_get(bpy.context.evaluated_depsgraph_get())

        baseline = evaluate()
        original = [v.co.copy() for v in baseline.data.vertices]
        fronts = attr(baseline, "masonpy_relief_front")
        ids = attr(baseline, "masonpy_point_stone_id")
        self.assertEqual(bpy.ops.mesh.add_masonry_relief(quarry_face=True), {"FINISHED"})
        relief = addon.relief.relief_modifier(obj)
        sockets = addon.relief.relief_inputs(relief.node_group)
        styled = evaluate()
        distance = attr(styled, "masonpy_edge_distance")
        mask = attr(styled, "masonpy_relief_mask")
        rest = [point / obj.masonry.unit_scale for point in original]
        rects = {}
        for i, front in enumerate(fronts):
            if front > .999:
                rects.setdefault(ids[i], []).append(rest[i])
        bounds = {key: (min(p.x for p in points), max(p.x for p in points),
                        min(p.z for p in points), max(p.z for p in points))
                  for key, points in rects.items()}
        moved = 0
        for i, vertex in enumerate(styled.data.vertices):
            delta = vertex.co - original[i]
            if fronts[i] < .999:
                self.assertLess(delta.length, 1e-9)
                continue
            x, _, z = rest[i]
            x0, x1, z0, z1 = bounds[ids[i]]
            self.assertAlmostEqual(distance[i], min(x - x0, x1 - x, z - z0, z1 - z), places=4)
            if distance[i] <= .12:
                self.assertAlmostEqual(mask[i], 0, places=5)
                self.assertLess(delta.length, 1e-9)
            moved += delta.length > 1e-7
            self.assertGreaterEqual(-delta.y, -1e-9)
        self.assertGreater(moved, 0)
        self.assert_islands(styled, closed=True)

        for name, value in (("Strength", 100.0), ("Midlevel", 1.0), ("Edge Fade", 0.0),
                            ("Edge Margin", 0.0)):
            addon.live.set_input(relief, sockets[name], value)
        addon.live.set_input(relief, sockets["Source"], "Procedural", legacy_value=0)
        inward = evaluate()
        depth = .25 * obj.masonry.unit_scale
        front_depths = [-vertex.co.y for i, vertex in enumerate(inward.data.vertices)
                        if fronts[i] > .999]
        self.assertAlmostEqual(min(front_depths), .25 * depth, delta=1e-9)
        self.assertTrue(all(d >= .25 * depth - 1e-9 for d in front_depths))

    def test_front_coarsening_runs_after_relief_on_a_default_size_wall(self):
        obj = add(width=104, height=60, mode="flat", subdivision_level=1)
        self.assertEqual(bpy.ops.mesh.masonry_front_coarsening(), {"FINISHED"})
        self.assertEqual(bpy.ops.mesh.add_masonry_relief(quarry_face=True), {"FINISHED"})
        self.assertEqual(obj.modifiers[1], addon.relief.relief_modifier(obj))
        obj.update_tag()
        bpy.context.view_layer.update()
        evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
        self.assertGreater(max(attr(evaluated, "masonpy_edge_distance")), .5)
        self.assertEqual(len(set(attr(evaluated, "masonry_stone_id"))), obj["masonry_stone_count"])

    def test_box_cage_staggers_and_optionally_scales_without_rebinding(self):
        obj = add(width=24, height=12, mode="flat", output="SURFACE", add_deform_cage=True)
        box = addon.cage.owned_cage(obj)
        self.assertEqual(box.parent, obj)
        self.assertTrue(box.hide_render)
        self.assertEqual(len(box.data.vertices), 8)
        modifier = obj.modifiers[0]
        sockets = {s.name: s.identifier for s in modifier.node_group.interface.items_tree
                   if s.item_type == "SOCKET" and s.in_out == "INPUT"}

        def evaluate():
            bpy.context.view_layer.update()
            evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
            return [vertex.co.copy() for vertex in evaluated.data.vertices]

        def set_control(name, value):
            addon.live.set_input(modifier, sockets[name], value)
            obj.update_tag()

        rest = [vertex.co.copy() for vertex in obj.data.vertices]
        self.assertEqual(evaluate(), rest)
        low, high = [box.data.vertices[i].co.copy() for i in (0, 7)]
        middle = (low.x + high.x) / 2
        for vertex in list(box.data.vertices)[4:]:
            vertex.co.x = middle + (vertex.co.x - middle) / 2
            vertex.co.y += .2
        box.data.update()
        smooth = evaluate()
        deltas = [deformed - original for deformed, original in zip(smooth, rest)]
        self.assertGreater(max(delta.length for delta in deltas), .2)
        groups = [group.index for group in obj.vertex_groups if group.name.startswith("Stone ")]
        members = {index: [] for index in groups}
        for vertex in obj.data.vertices:
            for group in vertex.groups:
                if group.group in members:
                    members[group.group].append(vertex.index)
        self.assertTrue(any((deltas[i] - deltas[indices[0]]).length > .01
                            for indices in members.values() for i in indices))

        set_control("Stagger Stones", True)
        scaled = evaluate()  # Scaling is on when staggered mode is first selected.
        set_control("Scale Stones", False)
        shifted = evaluate()
        for indices in members.values():
            center_z = sum(rest[i].z for i in indices) / len(indices)
            height_fraction = (center_z - low.z) / (high.z - low.z)
            shift = shifted[indices[0]] - rest[indices[0]]
            self.assertAlmostEqual(shift.y, .2 * height_fraction, places=5)
            for i in indices:
                self.assertLess((shifted[i] - rest[i] - shift).length, 1e-6)
            span = lambda points: max(points[i].x for i in indices) - min(points[i].x for i in indices)
            self.assertAlmostEqual(span(scaled), span(rest) * (1 - height_fraction / 2), places=5)

        obj.location = (5, 7, -2)
        obj.rotation_euler.z = .7
        obj.scale = (2, 3, 4)
        for original, transformed in zip(shifted, evaluate()):
            self.assertLess((original - transformed).length, 2e-6)
        self.assertEqual(bpy.ops.mesh.masonry_cage(), {"FINISHED"})
        self.assertEqual(bpy.context.object, box)
        self.assertEqual(len(obj.modifiers), 1)
        obj.masonry.output = "LIVE"
        self.assertEqual(bpy.ops.mesh.regenerate_masonry(), {"FINISHED"})
        self.assertEqual(addon.cage.owned_cage(obj), box)
        self.assertEqual(obj.modifiers[0], modifier)
        self.assertTrue(obj.modifiers[1].node_group.get("masonpy_live"))
        live = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
        self.assertIn(addon.build.FACE_ROLES["side"], attr(live, "masonry_face_role"))
        self.assertGreater(len(evaluate()), len(shifted))

    def test_box_cage_can_be_added_before_existing_surface_depth(self):
        obj = add(width=24, height=12, mode="flat", output="SURFACE")
        depth = obj.modifiers.new("Surface depth", "SOLIDIFY")
        self.assertEqual(bpy.ops.mesh.masonry_cage(), {"FINISHED"})
        self.assertEqual(bpy.context.object.parent, obj)
        self.assertEqual(obj.modifiers[0], addon.cage.cage_modifier(obj))
        self.assertEqual(obj.modifiers[1], depth)

    def test_blender_precision_collapse_preserves_the_sampled_face_and_labels(self):
        indexed = addon.build.IndexedMesh()
        indexed.append({
            "vertices": [(100, 0, 0), (100.000001, 0, 0), (101, 0, 0), (101, 1, 0), (100, 1, 0)],
            "triangles": [(0, 1, 2, 3, 4)],
            "face_roles": ["front"],
        }, 7, 1, closed=False, sneck=True)
        indexed.source_uvs = [(0, 0)] * len(indexed.vertices)
        mesh = addon.mesh.make_mesh("Float32 sampling regression", indexed)
        try:
            self.assertEqual(len(mesh.polygons), 1)
            self.assertEqual(len(mesh.polygons[0].vertices), 4)
            self.assertEqual(mesh.attributes["masonry_stone_id"].data[0].value, 7)
            self.assertTrue(mesh.attributes["masonry_is_sneck"].data[0].value)
        finally:
            bpy.data.meshes.remove(mesh)

    def test_sampled_ashlar_column_at_low_distortion(self):
        settings = dict(generator="ashlar", width=500, height=20, mode="projected",
                        roundness=0, joint_width=.2, surface_spacing=1, unit_scale=.00031,
                        gen_allow_snecks=True, gen_snecking_factor=.2,
                        gen_min_stone_width=3, gen_max_stone_width=12,
                        gen_min_stone_height=2, gen_max_stone_height=5)
        for distortion in (0, .01, .1):
            with self.subTest(distortion=distortion):
                obj = add(distortion=distortion, **settings)
                self.assertEqual(len(obj.data.polygons), 10_000)
                self.assertEqual(len(set(attr(obj, "masonry_stone_id"))), obj["masonry_stone_count"])
                self.assertTrue(all(len(set(face.vertices)) == len(face.vertices)
                                    for face in obj.data.polygons))

    def test_relief_samples_subdivided_fronts_and_keeps_backing_fixed(self):
        obj = add(width=24, height=12, subdivision_level=1, primitive="tube")

        def evaluated():
            obj.update_tag()
            return obj.evaluated_get(bpy.context.evaluated_depsgraph_get()).data

        baseline = evaluated()
        points = [v.co.copy() for v in baseline.vertices]
        mask = attr(obj.evaluated_get(bpy.context.evaluated_depsgraph_get()), "masonpy_relief_front")
        self.assertEqual(bpy.ops.mesh.add_masonry_relief(), {"FINISHED"})
        modifier = obj.modifiers[-1]
        sockets = {s.name: s.identifier for s in modifier.node_group.interface.items_tree
                   if s.item_type == "SOCKET" and s.in_out == "INPUT"}

        def set_control(name, value):
            addon.live.set_input(modifier, sockets[name], value)

        displaced = evaluated()
        vectors = displaced.attributes["masonpy_unit_offset"]
        moved = 0
        for index, point in enumerate(points):
            delta = displaced.vertices[index].co - point
            if mask[index] > .9999:
                moved += delta.length > 1e-6
                self.assertLess(delta.cross(vectors.data[index].vector.normalized()).length, 1e-6)
            else:
                self.assertLess(delta.length, 1e-7)
        self.assertGreater(moved, 0)
        def choose(name, label, index):
            set_control(name, label if hasattr(modifier, "properties") else index)

        continuous_heights = [v.value for v in displaced.attributes["masonpy_relief_height"].data]
        choose("Sampling", "Per Stone", 1)
        self.assertNotEqual(continuous_heights,
                            [v.value for v in evaluated().attributes["masonpy_relief_height"].data])
        normal_baseline = [v.co.copy() for v in evaluated().vertices]
        choose("Direction", "Vertex Normals", 1)
        self.assertTrue(any((v.co - p).length > 1e-6
                            for v, p in zip(evaluated().vertices, normal_baseline)))
        choose("Direction", "Front Direction", 0)
        set_control("Inward Only", True)
        inward = evaluated()
        for index, point in enumerate(points):
            direction = inward.attributes["masonpy_unit_offset"].data[index].vector
            self.assertLessEqual((inward.vertices[index].co - point).dot(direction), 1e-7)

        image = bpy.data.images.new("Relief test", 2, 2)
        image.colorspace_settings.name = "Non-Color"
        image.pixels[:] = [.25, .25, .25, 1] * 4
        image.update()
        set_control("Height Image", image)
        choose("Source", "Image", 1)
        imaged = evaluated()
        heights = imaged.attributes["masonpy_relief_height"]
        for index, front in enumerate(mask):
            if front > .9999:
                self.assertAlmostEqual(heights.data[index].value, .25, delta=.005)
        set_control("Strength", 0)
        self.assertTrue(all((v.co - p).length < 1e-7 for v, p in zip(evaluated().vertices, points)))

    def test_early_surface_quads_and_live_simple_level(self):
        obj = add(width=24, height=12, mode="flat", gen_brick_height=2)
        self.assertEqual(obj.masonry.surface_resolution, 1)
        obj.masonry.surface_resolution = 2
        self.assertEqual(obj.masonry.surface_spacing, .5)
        obj.masonry.surface_resolution = 1
        self.assertEqual(obj.masonry.primitive, "none")
        self.assertNotIn(-1, attr(obj, "masonry_stone_id"))
        self.assertTrue(all(len(p.vertices) == 4 for p in obj.data.polygons))
        modifier = obj.modifiers[0]
        sockets = {s.name: s.identifier for s in modifier.node_group.interface.items_tree
                   if s.item_type == "SOCKET" and s.in_out == "INPUT"}
        self.assertIn("Level", sockets)
        identifier = sockets["Level"]
        def evaluated():
            obj.update_tag()
            return obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
        before = Counter(attr(evaluated(), "masonry_face_role"))
        addon.live.set_input(modifier, identifier, 1)
        refined = evaluated()
        self.assertEqual(Counter(attr(refined, "masonry_face_role")),
                         {1: before[1] * 4, 2: before[2] * 4, 3: before[3] * 2})
        self.assert_islands(refined, closed=True)
        # Default level must leave a true view of the early mesh.
        self.assertEqual(obj.masonry.subdivision_level, 0)
        obj = add(width=24, height=12, distortion=.5)
        modifier = obj.modifiers[0]
        addon.live.set_input(modifier, identifier, 1)
        self.assert_islands(evaluated(), closed=True)

    def test_live_base_is_a_sheet_and_native_bevels_keep_closed_stones(self):
        for settings in (
            dict(mode="flat", joint_width=0, subdivision_level=0),
            dict(primitive="tube", distortion=.5, subdivision_level=1),
        ):
            with self.subTest(**settings):
                obj = add(width=24, height=12, corner_softening=.7, **settings)
                live = obj.modifiers[0]
                corners = obj.vertex_groups["Corners"].index
                self.assertEqual(sum(any(g.group == corners for g in v.groups)
                                     for v in obj.data.vertices), obj["masonry_stone_count"] * 4)
                self.assertEqual(json.loads(obj["masonry_diagnostics"])["shape"]["softened_stones"], 0)
                if settings.get("mode") == "flat":
                    self.assertEqual(set(attr(obj, "masonry_face_role")), {1})
                    self.assertEqual({v.co.y for v in obj.data.vertices}, {0})
                    self.assertTrue(all(face.area > 0 for face in obj.data.polygons))
                    self.assert_islands(obj, closed=False)

                def evaluate():
                    obj.update_tag()
                    return obj.evaluated_get(bpy.context.evaluated_depsgraph_get())

                depth = next(s.identifier for s in live.node_group.interface.items_tree
                             if s.name == "Stone Depth")
                addon.live.set_input(live, depth, 0.0)
                sheet = evaluate()
                expected_roles = {1, 5} if settings.get("primitive") else {1}
                self.assertEqual(set(attr(sheet, "masonry_face_role")), expected_roles)
                addon.live.set_input(live, depth, .25)
                baseline = Counter(attr(evaluate(), "masonry_face_role"))

                corner = obj.modifiers.new("Corner bevel", "BEVEL")
                corner.affect = "VERTICES"
                corner.limit_method = "VGROUP"
                corner.vertex_group = "Corners"
                corner.width = .012
                corner.segments = 3
                obj.modifiers.move(1, 0)
                softened = evaluate()
                self.assert_islands(softened, closed=True)
                roles = attr(softened, "masonry_face_role")
                self.assertGreater(roles.count(3), baseline[3])
                edge_roles = {}
                for polygon, role in zip(softened.data.polygons, roles):
                    for edge in polygon.edge_keys:
                        edge_roles.setdefault(edge, set()).add(role)
                weights = attr(softened, addon.live.FRONT_RIM)
                self.assertEqual({edge.key for edge in softened.data.edges if weights[edge.index]},
                                 {edge for edge, roles in edge_roles.items() if roles == {1, 3}})
                self.assertTrue(all(face.area > 0 for face in softened.data.polygons))
                self.assertEqual(roles.count(5), baseline[5])

                front = obj.modifiers.new("Front edge bevel", "BEVEL")
                front.limit_method = "WEIGHT"
                front.edge_weight = addon.live.FRONT_RIM
                front.width = .007
                front.segments = 3
                count_before = len(softened.data.polygons)
                rounded = evaluate()
                self.assertGreater(len(rounded.data.polygons), count_before)
                self.assert_islands(rounded, closed=True)
                self.assertTrue(all(face.area > 0 for face in rounded.data.polygons))

    def test_distorted_ashlar_does_not_need_a_weld_for_sampling_slivers(self):
        obj = add(width=104, height=60, generator="ashlar", roundness=.05,
                  unit_scale=.0005, distortion=1)
        for edge in obj.data.edges:
            a, b = (obj.data.vertices[i].co for i in edge.vertices)
            self.assertGreater((a - b).length, .00001)
        evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
        self.assert_islands(evaluated, closed=True)
        self.assertTrue(all(len(face.vertices) == 4 for face, role in zip(
            evaluated.data.polygons, attr(evaluated, "masonry_face_role")
        ) if role == 3))

    def test_appearance_updates_retain_layout_without_generation(self):
        from unittest.mock import patch
        obj = add(width=24, height=12)
        layout = obj.masonry.saved_layout
        with patch.object(addon.build, "generate_layout", side_effect=AssertionError("generation called")):
            obj.masonry.joint_width = .3
            obj.masonry.distortion = .4
            self.assertEqual(bpy.ops.mesh.regenerate_masonry(), {"FINISHED"})
            self.assertEqual(obj.masonry.saved_layout, layout)
            obj.masonry.roundness = .8
            self.assertEqual(bpy.ops.mesh.regenerate_masonry(), {"FINISHED"})
            self.assertEqual(obj.masonry.saved_layout, layout)
        before = obj.masonry.saved_layout
        obj.masonry.height = 14
        self.assertEqual(bpy.ops.mesh.regenerate_masonry(), {"FINISHED"})
        self.assertNotEqual(obj.masonry.saved_layout, before)

    def uv_values(self, obj, name="MasonPy Texture"):
        return [tuple(item.uv) for item in obj.data.uv_layers[name].data]

    def test_texture_sampling_scale_modes_and_no_rebuild(self):
        obj = add(width=24, height=12, mode="flat", use_shape=False,
                  texture_mode="CONTINUOUS", texture_size=4)
        original = signature(obj)
        source = self.uv_values(obj, "MasonPy Source")
        for actual, expected in zip(self.uv_values(obj), source):
            for a, b in zip(actual, expected):
                self.assertAlmostEqual(a, b / 4)
        self.assertEqual(obj.data.uv_layers.active.name, "MasonPy Texture")
        self.assertEqual(self.uv_values(obj), self.uv_values(obj, "MasonPy Continuous"))
        obj.masonry.texture_mode = "STONE"
        obj.masonry.texture_rotation = True
        self.assertEqual(bpy.ops.mesh.update_masonry_sampling(), {"FINISHED"})
        randomized = self.uv_values(obj)
        self.assertNotEqual(randomized, self.uv_values(obj, "MasonPy Continuous"))
        # Rotation and translation preserve physical texture scale on every triangle.
        for polygon in obj.data.polygons:
            indices = list(polygon.loop_indices)
            a, b = indices[:2]
            self.assertAlmostEqual(math.dist(randomized[a], randomized[b]),
                                   math.dist(source[a], source[b]) / 4, places=5)
        self.assertEqual(signature(obj), original)
        self.assertEqual(bpy.ops.mesh.update_masonry_sampling(), {"FINISHED"})
        self.assertEqual(self.uv_values(obj), randomized)
        obj.masonry.texture_seed += 1
        bpy.ops.mesh.update_masonry_sampling()
        self.assertNotEqual(self.uv_values(obj), randomized)
        updated = self.uv_values(obj)
        bpy.ops.mesh.regenerate_masonry()
        self.assertEqual(self.uv_values(obj), updated)

    def test_stone_texture_is_discontinuous_at_touching_stones(self):
        obj = add(width=24, height=12, mode="flat", use_shape=False, output="SURFACE")
        ids = attr(obj, "masonry_stone_id")
        positions = {}
        for polygon in obj.data.polygons:
            for index in polygon.loop_indices:
                position = tuple(obj.data.vertices[obj.data.loops[index].vertex_index].co)
                positions.setdefault(position, {}).setdefault(ids[polygon.index], []).append(index)
        shared = next(values for values in positions.values() if len(values) > 1)
        a, b = [indices[0] for indices in list(shared.values())[:2]]
        self.assertEqual(self.uv_values(obj, "MasonPy Continuous")[a],
                         self.uv_values(obj, "MasonPy Continuous")[b])
        self.assertNotEqual(self.uv_values(obj, "MasonPy Stones")[a],
                            self.uv_values(obj, "MasonPy Stones")[b])

    def test_projected_texture_coordinates_and_live_attribute_propagation(self):
        for output in ("LIVE", "SOLID", "SURFACE"):
            obj = add(width=24, height=12, output=output, use_shape=False,
                      roundness=1, texture_size=6)
            source = self.uv_values(obj, "MasonPy Source")
            for polygon in obj.data.polygons:
                us = [source[i][0] for i in polygon.loop_indices]
                self.assertLessEqual(max(us) - min(us), 4.00001)
            if output == "LIVE":
                evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
                self.assertIn("MasonPy Texture", evaluated.data.uv_layers)
                self.assertTrue(all(math.isfinite(c)
                                    for uv in self.uv_values(evaluated) for c in uv))

    def test_displace_consumes_selected_sampling_without_mesh_regeneration(self):
        obj = add(width=24, height=12, mode="flat", use_shape=False,
                  texture_mode="CONTINUOUS", output="SURFACE")
        texture = bpy.data.textures.new("Sampling test", type="CLOUDS")
        displacement = obj.modifiers.new("Front relief", "DISPLACE")
        displacement.texture = texture
        displacement.texture_coords = "UV"
        displacement.uv_layer = "MasonPy Texture"
        displacement.vertex_group = "Front"
        displacement.strength = 0.1

        def evaluated_signature():
            bpy.context.view_layer.update()
            return signature(obj.evaluated_get(bpy.context.evaluated_depsgraph_get()))

        continuous = evaluated_signature()
        obj.masonry.texture_mode = "STONE"
        bpy.ops.mesh.update_masonry_sampling()
        discontinuous = evaluated_signature()
        self.assertNotEqual(continuous, discontinuous)
        obj.masonry.texture_mode = "CONTINUOUS"
        bpy.ops.mesh.update_masonry_sampling()
        self.assertEqual(evaluated_signature(), continuous)

    def setUp(self):
        for obj in list(bpy.data.objects):
            bpy.data.objects.remove(obj, do_unlink=True)
        for collection in list(bpy.data.collections):
            if collection.name.startswith("Masonry"):
                bpy.data.collections.remove(collection)

    def assert_islands(self, obj, closed):
        bm = bmesh.new()
        try:
            bm.from_mesh(obj.data)
            self.assertFalse(
                any(not edge.is_manifold for edge in bm.edges)
                if closed
                else any(len(edge.link_faces) > 2 for edge in bm.edges)
            )
        finally:
            bm.free()
        ownership = {}
        for face, stone_id in zip(obj.data.polygons, attr(obj, "masonry_stone_id")):
            for vertex in face.vertices:
                self.assertEqual(ownership.setdefault(vertex, stone_id), stone_id)

    def test_shared_defaults_and_grouped_solid_geometry(self):
        obj = add(output="SOLID")
        config = json.loads(obj["masonry_config"])
        for group, defaults in (
            ("shape", DEFAULT_SHAPE_SETTINGS),
            ("build", DEFAULT_BUILD_SETTINGS),
        ):
            for name, expected in defaults.items():
                if group == "build" and name == "primitive":
                    expected = "none"
                if isinstance(expected, float):
                    self.assertAlmostEqual(config[group][name], expected, places=6)
                else:
                    self.assertEqual(config[group][name], expected)
        self.assertEqual(config["width"], DEFAULT_WALL_SETTINGS["width"])
        self.assertEqual(obj["masonry_stone_count"], 780)
        self.assertEqual(set(attr(obj, "masonry_face_role")), {1, 2, 3})
        self.assertIn("Stone 00000", obj.vertex_groups)
        self.assertIn("Front", obj.vertex_groups)
        self.assertFalse(obj.masonry.core_object)
        self.assert_islands(obj, closed=True)
        self.assertFalse(obj.modifiers)

    def test_live_depth_backing_and_rebuild(self):
        obj = add(width=24, height=12, primitive="tube")
        self.assertEqual(obj.masonry.output, "LIVE")
        self.assertFalse(obj.masonry.core_object)
        self.assertIn("Extruded Stones", obj.vertex_groups)
        modifier = obj.modifiers[0]
        group = modifier.node_group
        sockets = {s.name: s.identifier for s in group.interface.items_tree
                   if s.item_type == "SOCKET" and s.in_out == "INPUT"}

        def set_control(name, value):
            identifier = sockets[name]
            if hasattr(modifier, "properties"):
                getattr(modifier.properties.inputs, identifier).value = value
            else:
                modifier[identifier] = (
                    group["backing_ids"][value.lower()] if name == "Backing" else value
                )

        def evaluate():
            obj.update_tag()
            depsgraph = bpy.context.evaluated_depsgraph_get()
            return obj.evaluated_get(depsgraph)

        evaluated = evaluate()
        self.assertEqual(set(attr(evaluated, "masonry_face_role")), {1, 2, 3, 5})
        self.assert_islands(evaluated, closed=True)
        baseline = signature(evaluated)
        set_control("Depth Variation", 0.5)
        self.assertNotEqual(signature(evaluate()), baseline)
        varied = signature(evaluate())
        set_control("Detail Seed", 17)
        self.assertNotEqual(signature(evaluate()), varied)
        before_thickness = signature(evaluate())
        set_control("Core Thickness", 0.8)
        self.assertNotEqual(signature(evaluate()), before_thickness)
        set_control("Backing", "Solid")
        self.assert_islands(evaluate(), closed=True)
        set_control("Backing", "None")
        self.assertEqual(set(attr(evaluate(), "masonry_face_role")), {1, 2, 3})
        before_rebuild = signature(evaluate())
        self.assertEqual(bpy.ops.mesh.regenerate_masonry(), {"FINISHED"})
        self.assertEqual(signature(evaluate()), before_rebuild)
        self.assertEqual(set(attr(evaluate(), "masonry_face_role")), {1, 2, 3})
        set_control("Stone Depth", 0.0)
        self.assertEqual(set(attr(evaluate(), "masonry_face_role")), {1})

    def test_live_column_positions_match_baked_projection(self):
        settings = dict(width=28, height=12, use_shape=False, roundness=0, depth=0.8, primitive="tube")
        live = add(**settings)
        baked = add(output="SOLID", **settings)
        evaluated = live.evaluated_get(bpy.context.evaluated_depsgraph_get())

        def points_by_stone(obj):
            result = {}
            for polygon, stone_id in zip(obj.data.polygons, attr(obj, "masonry_stone_id")):
                result.setdefault(stone_id, set()).update(polygon.vertices)
            return {
                stone_id: sorted(tuple(round(c, 5) for c in obj.data.vertices[i].co)
                                 for i in indices)
                for stone_id, indices in result.items()
            }

        actual = points_by_stone(evaluated)
        self.assertEqual(actual.pop(-1), points_by_stone(baked.masonry.core_object)[-1])
        self.assertEqual(actual, points_by_stone(baked))
        self.assert_islands(evaluated, closed=True)

    def test_live_flat_touching_stones_have_distinct_shells(self):
        obj = add(width=24, height=12, mode="flat", use_shape=False)
        evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
        self.assertEqual(set(attr(evaluated, "masonry_face_role")), {1, 2, 3})
        self.assert_islands(evaluated, closed=True)
        ys = [vertex.co.y for vertex in evaluated.data.vertices]
        self.assertAlmostEqual(min(ys), -DEFAULT_BUILD_SETTINGS["depth"] * 0.1)
        self.assertAlmostEqual(max(ys), 0)

    def test_mapped_surfaces_have_no_thickness_or_core(self):
        obj = add(
            width=24, height=12, output="SURFACE", roundness=1, depth=2, bevel=0.2
        )
        self.assertFalse(obj.masonry.core_object)
        self.assertEqual(set(attr(obj, "masonry_face_role")), {1})
        self.assertNotIn("Back", obj.vertex_groups)
        self.assertGreater(max(abs(v.co.y) for v in obj.data.vertices), 0.1)
        self.assertAlmostEqual(max(v.co.z for v in obj.data.vertices), 1.19, places=5)
        self.assert_islands(obj, closed=False)

    def test_raw_touching_stones_remain_separate_and_styling_is_optional(self):
        obj = add(width=24, height=12, output="SOLID", mode="flat", use_shape=False, primitive="none")
        self.assert_islands(obj, closed=True)
        self.assertAlmostEqual(min(v.co.z for v in obj.data.vertices), 0)
        self.assertAlmostEqual(max(v.co.z for v in obj.data.vertices), 1.2, places=5)
        self.assertFalse(json.loads(obj["masonry_diagnostics"])["shape"])

    def test_styling_and_depth_details_retain_labels(self):
        obj = add(
            width=24,
            height=12,
            generator="ashlar",
            output="SOLID",
            gen_seed=4,
            distortion=0.3,
            corner_softening=0.6,
            joint_width=0.1,
            depth_variation=0.15,
            bevel=0.03,
        )
        self.assert_islands(obj, closed=True)
        self.assertEqual(set(attr(obj, "masonry_face_role")), {1, 2, 3, 4})
        self.assertIn("Bevel", obj.vertex_groups)
        self.assertTrue(
            json.loads(obj["masonry_diagnostics"])["shape"]["softened_stones"]
        )

    def test_rebuild_preserves_object_placement_materials_and_recipe(self):
        obj = add(width=24, height=12, output="SOLID")
        obj.location = (4, 5, 6)
        obj.rotation_euler = (0.1, 0.2, 0.3)
        obj.scale = (1.1, 1.2, 1.3)
        bpy.context.view_layer.update()
        matrix = obj.matrix_world.copy()
        material = bpy.data.materials.new("Test material")
        obj.data.materials.append(material)
        modifier = obj.modifiers.new("Retained user modifier", "BEVEL")
        name, pointer = obj.name, obj.as_pointer()
        before = signature(obj)
        obj.masonry.corner_softening = 0.6
        self.assertEqual(bpy.ops.mesh.regenerate_masonry(), {"FINISHED"})
        self.assertEqual(obj.as_pointer(), pointer)
        self.assertEqual(obj.name, name)
        self.assertEqual(obj.matrix_world, matrix)
        self.assertEqual(obj.data.materials[0], material)
        self.assertEqual(obj.modifiers[0], modifier)
        self.assertNotEqual(signature(obj), before)
        self.assertEqual(
            addon.properties.snapshot(obj.masonry), obj.masonry.applied_recipe
        )
        before = signature(obj)
        self.assertEqual(bpy.ops.mesh.regenerate_masonry(), {"FINISHED"})
        self.assertEqual(signature(obj), before)
        self.assert_islands(obj, closed=True)

    def test_failed_rebuild_and_failed_add_preserve_scene(self):
        obj = add(width=24, height=12, output="SOLID")
        before, mesh, applied, core = (
            signature(obj),
            obj.data,
            obj.masonry.applied_recipe,
            obj.masonry.core_object,
        )
        obj.masonry.joint_width = 100
        with self.assertRaises(RuntimeError):
            bpy.ops.mesh.regenerate_masonry()
        self.assertEqual(signature(obj), before)
        self.assertEqual(obj.data, mesh)
        self.assertEqual(obj.masonry.applied_recipe, applied)
        self.assertEqual(obj.masonry.core_object, core)
        counts = len(bpy.data.objects), len(bpy.data.meshes), len(bpy.data.collections)
        with self.assertRaises(RuntimeError):
            bpy.ops.mesh.add_masonry(width=25, height=12)
        self.assertEqual(
            (len(bpy.data.objects), len(bpy.data.meshes), len(bpy.data.collections)),
            counts,
        )

    def test_backing_selection_surface_switch_and_duplicate_ownership(self):
        obj = add(width=24, height=12, output="SOLID", primitive="tube")
        original_core = obj.masonry.core_object
        clone = obj.copy()
        obj.users_collection[0].objects.link(clone)
        bpy.context.view_layer.objects.active = clone
        clone.masonry.output = "SURFACE"
        self.assertEqual(bpy.ops.mesh.regenerate_masonry(), {"FINISHED"})
        self.assertFalse(clone.masonry.core_object)
        self.assertIn(original_core.name, bpy.data.objects)
        bpy.context.view_layer.objects.active = original_core
        obj.masonry.output = "SURFACE"
        self.assertEqual(bpy.ops.mesh.regenerate_masonry(), {"FINISHED"})
        self.assertFalse(obj.masonry.core_object)
        bpy.context.view_layer.objects.active = obj
        obj.masonry.output = "SOLID"
        self.assertEqual(bpy.ops.mesh.regenerate_masonry(), {"FINISHED"})
        self.assertTrue(obj.masonry.core_object)
        self.assertEqual(obj.masonry.core_object.masonry_owner, obj)

    def test_undo_redo_restores_added_mesh_and_persistent_settings(self):
        bpy.context.preferences.edit.use_global_undo = True
        bpy.ops.ed.undo_push(message="Before Add Masonry")
        obj = add(width=24, height=12, output="SURFACE")
        name, before = obj.name, signature(obj)
        bpy.ops.ed.undo_push(message="After Add Masonry")
        self.assertEqual(bpy.ops.ed.undo(), {"FINISHED"})
        self.assertNotIn(name, bpy.data.objects)
        self.assertEqual(bpy.ops.ed.redo(), {"FINISHED"})
        obj = bpy.data.objects[name]
        self.assertEqual(signature(obj), before)
        self.assertTrue(obj.masonry.is_masonry)
        self.assertEqual(obj.masonry.output, "SURFACE")
        self.assertEqual(
            addon.properties.snapshot(obj.masonry), obj.masonry.applied_recipe
        )

    def test_adapter_reload_preserves_saved_object_settings(self):
        obj = add(width=24, height=12, output="SURFACE", corner_softening=0.5)
        name, before = obj.name, signature(obj)
        addon.unregister()
        importlib.reload(addon)
        addon.register()
        obj = bpy.data.objects[name]
        self.assertTrue(obj.masonry.is_masonry)
        self.assertAlmostEqual(obj.masonry.corner_softening, 0.5)
        self.assertEqual(signature(obj), before)
        bpy.context.view_layer.objects.active = obj
        self.assertEqual(bpy.ops.mesh.regenerate_masonry(), {"FINISHED"})
        self.assertEqual(signature(obj), before)

    def test_saved_recipe_survives_reopening_and_rebuild(self):
        obj = add(width=24, height=12, output="SURFACE", distortion=0.3,
                  texture_seed=37, texture_rotation=True, texture_size=9)
        name, before = obj.name, signature(obj)
        before_uvs = self.uv_values(obj)
        obj.masonry.distortion = 0.7  # Unapplied drafts persist independently.
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "persistence.blend")
            bpy.ops.wm.save_as_mainfile(filepath=path)
            bpy.ops.wm.open_mainfile(filepath=path)
            obj = bpy.data.objects[name]
            bpy.context.view_layer.objects.active = obj
            self.assertTrue(obj.masonry.is_masonry)
            self.assertAlmostEqual(obj.masonry.distortion, 0.7)
            self.assertEqual(signature(obj), before)
            self.assertEqual(obj.masonry.texture_seed, 37)
            self.assertTrue(obj.masonry.texture_rotation)
            self.assertAlmostEqual(obj.masonry.texture_size, 9)
            self.assertEqual(self.uv_values(obj), before_uvs)
            self.assertNotEqual(
                addon.properties.snapshot(obj.masonry), obj.masonry.applied_recipe
            )
            self.assertEqual(bpy.ops.mesh.regenerate_masonry(), {"FINISHED"})
            self.assertNotEqual(signature(obj), before)


if "--source" not in arguments:
    import masonpy
    import pyclipper

    assert "/src/masonpy/" not in masonpy.__file__, masonpy.__file__
    print("INSTALLED_DEPENDENCIES", masonpy.__file__, pyclipper.__file__)

suite = unittest.defaultTestLoader.loadTestsFromTestCase(MasonryTests)
result = unittest.TextTestRunner(verbosity=2).run(suite)
if not result.wasSuccessful():
    sys.exit(1)
print("MASONRY_BLENDER_TESTS_OK")
