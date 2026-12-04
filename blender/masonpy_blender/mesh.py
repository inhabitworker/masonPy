"""Translate prepared islands to Blender meshes and replace owned scene data."""

from itertools import groupby
import json
import math

import bpy

from .build import FACE_ROLES, FRONT_RIM, RIM_POSITION, RIM_SCALE
from .live import apply_live_modifier, live_group
from .properties import copy_options, snapshot
from .sampling import write_source_uv, update_sampling


def write_rim_sampling(mesh, indexed, grid_unit):
    """Fit each stone in an isolated tile for one Blender proximity query."""
    positions, scales = [], []
    tiles_per_axis = math.ceil(len(set(indexed.point_ids)) ** (1 / 3))
    points_by_stone = groupby(zip(indexed.point_ids, indexed.vertices), key=lambda pair: pair[0])
    for tile, (stone_id, entries) in enumerate(points_by_stone):
        points = [point for _, point in entries]
        if stone_id < 0:
            positions.extend((0, 0, 0) * len(points))
            scales.extend([0] * len(points))
            continue
        bounds = [(min(axis), max(axis)) for axis in zip(*points)]
        span = 4 * max(high - low for low, high in bounds)
        row, x = divmod(tile, tiles_per_axis)
        z, y = divmod(row, tiles_per_axis)
        origin = (x, y, z)
        # A stone fits in a quarter of its tile. Its farthest possible rim is
        # still closer than an edge in any other tile, even at zero mortar.
        for point in points:
            positions.extend(base + (coordinate - low) / span
                             for base, coordinate, (low, _) in zip(origin, point, bounds))
        scales.extend([span / grid_unit] * len(points))
    position = mesh.attributes.new(RIM_POSITION, "FLOAT_VECTOR", "POINT")
    position.data.foreach_set("vector", positions)
    scale = mesh.attributes.new(RIM_SCALE, "FLOAT", "POINT")
    scale.data.foreach_set("value", scales)


def make_mesh(name, indexed, *, grid_unit=1):
    """Create an unlinked mesh with face attributes, preserving prepared triangle order."""
    mesh = bpy.data.meshes.new(name)
    try:
        mesh.from_pydata(indexed.vertices, [], indexed.faces)
        mesh.update()
        if mesh.validate(verbose=False):
            raise ValueError("Blender rejected generated mesh topology")
        for name, data_type, values in (
            ("masonry_stone_id", "INT", indexed.stone_ids),
            ("masonry_face_role", "INT", indexed.roles),
            ("masonry_is_sneck", "BOOLEAN", indexed.snecks),
        ):
            attribute = mesh.attributes.new(name, data_type, "FACE")
            attribute.data.foreach_set("value", values)
        if indexed.parts:
            rim = mesh.attributes.new(FRONT_RIM, "FLOAT", "EDGE")
            rim.data.foreach_set("value", [float(edge.key in indexed.front_rim) for edge in mesh.edges])
            period = mesh.attributes.new("masonpy_relief_period", "FLOAT", "POINT")
            period.data.foreach_set("value", [indexed.texture_period] * len(mesh.vertices))
            unit = mesh.attributes.new("masonpy_grid_unit", "FLOAT", "POINT")
            unit.data.foreach_set("value", [grid_unit] * len(mesh.vertices))
            write_rim_sampling(mesh, indexed, grid_unit)
            for name, data_type, field, values in (
                ("masonpy_relief_front", "FLOAT", "value", [float(part == 0) for part in indexed.parts]),
                ("masonpy_part", "INT", "value", indexed.parts),
                ("masonpy_point_stone_id", "INT", "value", indexed.point_ids),
                ("masonpy_unit_offset", "FLOAT_VECTOR", "vector",
                 [component for vector in indexed.offsets for component in vector]),
            ):
                attribute = mesh.attributes.new(name, data_type, "POINT")
                attribute.data.foreach_set(field, values)
        mesh["masonry_role_labels"] = json.dumps(FACE_ROLES, sort_keys=True)
        write_source_uv(mesh, indexed)
        return mesh
    except Exception:
        bpy.data.meshes.remove(mesh)
        raise


def assign_groups(obj, indexed):
    """Recreate generated selection groups on the newly replaced geometry."""
    obj.vertex_groups.clear()
    for name, indices in indexed.groups.items():
        group = obj.vertex_groups.new(name=name)
        if indices:
            group.add(sorted(indices), 1.0, "REPLACE")


def remove_unused(mesh):
    """Release replaced mesh datablocks only when no other object still uses them."""
    if mesh is not None and mesh.users == 0:
        bpy.data.meshes.remove(mesh)


def apply_result(context, options, result, *, obj=None, matrix=None):
    """Prepare meshes before touching the scene; preserve the root object on rebuild."""
    recipe, stones, core, diagnostics = result
    group = live_group(options.mode == "projected" and options.primitive != "none") if options.output == "LIVE" else None
    stone_mesh = make_mesh("Masonry · Stones", stones, grid_unit=options.unit_scale)
    try:
        update_sampling(stone_mesh, options)
        core_mesh = make_mesh("Masonry · Core", core) if core.faces else None
    except Exception:
        remove_unused(stone_mesh)
        raise
    if obj is None:
        collection = bpy.data.collections.new("Masonry")
        context.collection.children.link(collection)
        obj = bpy.data.objects.new("Masonry", stone_mesh)
        collection.objects.link(obj)
        obj.matrix_world = matrix
        old_mesh = None
    else:
        collection = (
            obj.users_collection[0] if obj.users_collection else context.collection
        )
        old_mesh = obj.data
        # Retain material slots while replacing all generated topology and weights.
        for material in old_mesh.materials:
            stone_mesh.materials.append(material)
        obj.data = stone_mesh
    assign_groups(obj, stones)
    old_core = obj.masonry.core_object
    if old_core and old_core.masonry_owner != obj:
        old_core = None  # A duplicated root must not replace the original's backing.
    if core_mesh:
        if old_core:
            previous = old_core.data
            for material in previous.materials:
                core_mesh.materials.append(material)
            old_core.data = core_mesh
            remove_unused(previous)
            core_obj = old_core
        else:
            core_obj = bpy.data.objects.new("Masonry · Core", core_mesh)
            collection.objects.link(core_obj)
            core_obj.parent = obj
            core_obj.masonry_owner = obj
        assign_groups(core_obj, core)
    else:
        core_obj = None
        if old_core:
            previous = old_core.data
            bpy.data.objects.remove(old_core, do_unlink=True)
            remove_unused(previous)
    apply_live_modifier(obj, result, group, options)
    # Copy only after successful geometry preparation; settings survive save/reopen.
    copy_options(options, obj.masonry)
    obj.masonry.is_masonry = True
    obj.masonry.core_object = core_obj
    obj.masonry.applied_recipe = snapshot(obj.masonry)
    obj["masonry_config"] = json.dumps(recipe, sort_keys=True)
    obj.masonry.saved_layout = json.dumps(diagnostics["layout"], sort_keys=True)
    obj["masonry_diagnostics"] = json.dumps({k: v for k, v in diagnostics.items() if k != "layout"}, sort_keys=True)
    obj["masonry_stone_count"] = diagnostics["stone_count"]
    obj["masonry_output"] = options.output
    remove_unused(old_mesh)
    return obj
