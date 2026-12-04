"""Build the shared Geometry Nodes modifier for live masonry."""

import json

import bpy
from masonpy.configuration import DEFAULT_BUILD_SETTINGS

from .build import FACE_ROLES, FRONT_RIM

GROUP_NAME = "MasonPy · Live Masonry"
GROUP_VERSION = 5
BACKINGS = {"none": "None", "solid": "Solid", "tube": "Tube"}
CONTROLS = {
    "depth": ("Stone Depth", "Float", 0, 4_000_000),
    "depth_variation": ("Depth Variation", "Float", 0, 0.9),
    "detail_seed": ("Detail Seed", "Int", 0, 2**31 - 1),
    "primitive": ("Backing", "Menu", None, None),
    "tube_thickness": ("Core Thickness", "Float", 0.000001, 4_000_000),
}


def live_group(has_backing=True):
    for group in bpy.data.node_groups:
        if group.bl_idname == "GeometryNodeTree" and group.get("masonpy_live") == GROUP_VERSION and bool(group.get("masonpy_has_backing")) == has_backing:
            return group
    group = bpy.data.node_groups.new(GROUP_NAME, "GeometryNodeTree")
    try:
        build_group(group, has_backing)
    except Exception:
        bpy.data.node_groups.remove(group)
        raise
    group["masonpy_live"] = GROUP_VERSION
    group["masonpy_has_backing"] = has_backing
    return group


def build_group(group, has_backing=True):
    def socket(name, kind, direction="INPUT"):
        return group.interface.new_socket(
            name=name, in_out=direction, socket_type="NodeSocket" + kind
        )

    def node(kind, label, x, y, **settings):
        item = group.nodes.new(kind)
        item.label = label
        item.location = (x, y)
        for key, value in settings.items():
            setattr(item, key, value)
        return item

    def connect(value, target):
        if isinstance(value, bpy.types.NodeSocket):
            group.links.new(value, target)
        else:
            target.default_value = value

    def attribute(name, kind, x, y):
        item = node("GeometryNodeInputNamedAttribute", name, x, y, data_type=kind)
        item.inputs["Name"].default_value = name
        return item.outputs["Attribute"]

    def math(operation, label, x, y, a, b):
        item = node("ShaderNodeMath", label, x, y, operation=operation)
        connect(a, item.inputs[0])
        connect(b, item.inputs[1])
        return item.outputs[0]

    def compare(operation, label, x, y, a, b, data_type="INT"):
        item = node("FunctionNodeCompare", label, x, y, data_type=data_type, operation=operation)
        for value, name in ((a, "A"), (b, "B")):
            connect(value, next(s for s in item.inputs if s.name == name and s.enabled))
        return item.outputs[0]

    def logic(operation, label, x, y, a, b):
        item = node("FunctionNodeBooleanMath", label, x, y, operation=operation)
        connect(a, item.inputs[0])
        connect(b, item.inputs[1])
        return item.outputs[0]

    def store(geometry, name, kind, domain, value, x, y, selection=True):
        item = node("GeometryNodeStoreNamedAttribute", name, x, y, data_type=kind, domain=domain)
        connect(geometry, item.inputs["Geometry"])
        connect(selection, item.inputs["Selection"])
        connect(name, item.inputs["Name"])
        connect(value, item.inputs["Value"])
        return item.outputs["Geometry"]

    def set_position(geometry, label, x, y, *, position=None, offset=None, selection=True):
        item = node("GeometryNodeSetPosition", label, x, y)
        connect(geometry, item.inputs["Geometry"])
        connect(selection, item.inputs["Selection"])
        if position is not None:
            connect(position, item.inputs["Position"])
        if offset is not None:
            connect(offset, item.inputs["Offset"])
        return item.outputs["Geometry"]

    def boundary_points(x, y):
        neighbors = node("GeometryNodeInputMeshVertexNeighbors", "Open boundary", x, y)
        return compare("GREATER_THAN", "Edges outnumber faces", x + 190, y,
                       neighbors.outputs["Vertex Count"], neighbors.outputs["Face Count"])

    def close_stones(sheets, has_depth):
        # Region extrusion leaves its base open. Match that rim to an independent
        # reversed cap by source point index, even when separate stones touch.
        capture = node("GeometryNodeCaptureAttribute", "Source position and point index", 1000, 550)
        capture.capture_items.new("VECTOR", "Position")
        capture.capture_items.new("INT", "Source Point")
        connect(sheets, capture.inputs["Geometry"])
        connect(node("GeometryNodeInputPosition", "Sheet position", 790, 310).outputs[0], capture.inputs["Position"])
        connect(node("GeometryNodeInputIndex", "Unique sheet point", 790, 195).outputs[0], capture.inputs["Source Point"])
        source = capture.outputs["Geometry"]

        extrude = node("GeometryNodeExtrudeMesh", "Extrude connected stone fronts", 1210, 550, mode="FACES")
        connect(source, extrude.inputs["Mesh"])
        connect((0, 0, 0), extrude.inputs["Offset"])
        connect(False, extrude.inputs["Individual"])
        upper = store(extrude.outputs["Mesh"], "masonry_face_role", "INT", "FACE",
                      FACE_ROLES["side"], 1420, 550, selection=extrude.outputs["Side"])
        upper = store(upper, "masonpy_relief_front", "FLOAT", "POINT", 0, 1630, 550,
                      selection=boundary_points(1210, 260))

        flip = node("GeometryNodeFlipFaces", "Reverse the back caps", 1210, -70)
        connect(source, flip.inputs["Mesh"])
        cap = store(flip.outputs["Mesh"], "masonry_face_role", "INT", "FACE",
                    FACE_ROLES["back"], 1420, -70)
        cap = store(cap, "masonpy_relief_front", "FLOAT", "POINT", 0, 1630, -70)
        join = node("GeometryNodeJoinGeometry", "Add back caps", 1840, 550)
        connect(upper, join.inputs["Geometry"])
        connect(cap, join.inputs["Geometry"])

        # Use two exact float coordinates to encode the full integer index range.
        key = node("ShaderNodeCombineXYZ", "Exact weld coordinates", 2030, -190)
        for axis, operation, y in (("X", "MODULO", -130), ("Y", "DIVIDE", -340)):
            integer = node("FunctionNodeIntegerMath", "Split source index", 1840, y, operation=operation)
            connect(capture.outputs["Source Point"], integer.inputs[0])
            connect(65536, integer.inputs[1])
            connect(integer.outputs[0], key.inputs[axis])
        weld_rims = boundary_points(1840, 290)
        shift = set_position(join.outputs["Geometry"], "Align matching rim points", 2240, 550,
                             position=key.outputs[0], selection=weld_rims)
        merge = node("GeometryNodeMergeByDistance", "Weld each cap to its own stone", 2450, 550)
        connect(shift, merge.inputs["Geometry"])
        connect(weld_rims, merge.inputs["Selection"])
        connect(0.001, merge.inputs["Distance"])
        shell = set_position(merge.outputs["Geometry"], "Restore sheet positions", 2660, 550,
                             position=capture.outputs["Position"])

        result = node("GeometryNodeSwitch", "Sheets at zero depth", 2870, 550, input_type="GEOMETRY")
        connect(has_depth, result.inputs["Switch"])
        connect(sheets, result.inputs["False"])
        connect(shell, result.inputs["True"])
        return result.outputs[0]

    socket("Geometry", "Geometry")
    socket("Geometry", "Geometry", "OUTPUT")
    for key, (name, kind, minimum, maximum) in CONTROLS.items():
        control = socket(name, kind)
        if kind != "Menu":
            control.min_value, control.max_value = minimum, maximum
            control.default_value = DEFAULT_BUILD_SETTINGS[key]
        if not has_backing and key in {"primitive", "tube_thickness"}:
            control.hide_in_modifier = True
        if key in {"depth", "tube_thickness"}:
            control.description = "Distance in MasonPy grid units"
        if key == "primitive":
            control.description = "Column backing. Flat walls have no backing profile."
    level = socket("Level", "Int")
    level.default_value, level.min_value, level.max_value = 0, 0, 6
    radius = socket("Core Inradius", "Float")
    radius.hide_in_modifier = True
    inputs = node("NodeGroupInput", "Wall controls", -1000, 350).outputs
    output = node("NodeGroupOutput", "", 4800, 550)

    part = attribute("masonpy_part", "INT", -1000, 20)
    stone_id = attribute("masonpy_point_stone_id", "INT", -1000, -260)
    offset = attribute("masonpy_unit_offset", "FLOAT_VECTOR", 500, -440)

    backing = node("GeometryNodeMenuSwitch", "Backing type", -770, 60, data_type="INT")
    backing_ids = {}
    backing.enum_items.clear()
    for (key, label), part_id in zip(BACKINGS.items(), (-1, 2, 3)):
        backing.enum_items.new(label)
        backing.inputs[label].default_value = part_id
        backing_ids[key] = int(backing.inputs[label].identifier.split("_")[1])
    backing.inputs["Menu"].default_value = BACKINGS[DEFAULT_BUILD_SETTINGS["primitive"]]
    connect(inputs["Backing"], backing.inputs["Menu"])
    group["backing_ids"] = backing_ids

    is_core = compare("GREATER_THAN", "Backing template", -760, 340, part, 1)
    wrong_core = compare("NOT_EQUAL", "Inactive backing", -520, 80, part, backing.outputs[0])
    drop_core = logic("AND", "Hide inactive backing", -285, 300, is_core, wrong_core)
    delete = node("GeometryNodeDeleteGeometry", "Select active parts", 210, 350, domain="POINT")
    connect(inputs["Geometry"], delete.inputs["Geometry"])
    connect(drop_core, delete.inputs["Selection"])

    random = node("FunctionNodeRandomValue", "One sample per stone", -770, -420, data_type="FLOAT")
    for name, value in (("Min", -1.0), ("Max", 1.0), ("ID", stone_id), ("Seed", inputs["Detail Seed"])):
        connect(value, next(s for s in random.inputs if s.name == name and s.enabled))
    sample = next(s for s in random.outputs if s.enabled)
    variation = math("MULTIPLY", "Relative variation", -520, -400, sample, inputs["Depth Variation"])
    factor = math("ADD", "Depth multiplier", -285, -350, variation, 1)
    depth = math("MULTIPLY", "Stone depth", -40, -300, factor, inputs["Stone Depth"])
    limit = math("MULTIPLY", "Keep inner rim open", -520, -690, inputs["Core Inradius"], 0.999)
    thickness = math("MINIMUM", "Tube thickness", -285, -610, limit, inputs["Core Thickness"])

    def scaled_offset(amount, label, x, y):
        vector = node("ShaderNodeVectorMath", label, x, y, operation="SCALE")
        connect(offset, vector.inputs[0])
        connect(amount, vector.inputs["Scale"])
        return vector.outputs["Vector"]

    split = node("GeometryNodeSeparateGeometry", "Keep backing coarse", 420, 550, domain="POINT")
    connect(delete.outputs["Geometry"], split.inputs["Geometry"])
    connect(is_core, split.inputs["Selection"])
    subdivide = node("GeometryNodeSubdivideMesh", "Simple surface refinement", 620, 550)
    connect(split.outputs["Inverted"], subdivide.inputs["Mesh"])
    connect(inputs["Level"], subdivide.inputs["Level"])
    edge_neighbors = node("GeometryNodeInputMeshEdgeNeighbors", "Count sheet edge faces", 620, 250)
    rim = compare("EQUAL", "Sheet perimeter edges", 810, 250, edge_neighbors.outputs["Face Count"], 1)
    sheets = store(subdivide.outputs["Mesh"], FRONT_RIM, "FLOAT", "EDGE", rim, 800, 550)
    has_depth = compare("GREATER_THAN", "Positive stone depth", 2660, 180, inputs["Stone Depth"], 0, "FLOAT")
    stones = close_stones(sheets, has_depth)

    front_mask = attribute("masonpy_relief_front", "FLOAT", 2870, 250)
    front = compare("GREATER_THAN", "Front points or edges", 3060, 250, front_mask, 0.999, "FLOAT")
    back = compare("LESS_THAN", "Back points or non-front edges", 3060, 30, front_mask, 0.999, "FLOAT")
    stones = store(stones, "Front", "FLOAT", "POINT", front_mask, 3080, 550)
    stones = store(stones, "Back", "FLOAT", "POINT", back, 3290, 550)
    stones = store(stones, "masonpy_part", "INT", "POINT", back, 3500, 550)
    side_role = compare("EQUAL", "Side faces", 3060, -220,
                        attribute("masonry_face_role", "INT", 2870, -220), FACE_ROLES["side"])
    side_field = node("GeometryNodeFieldOnDomain", "Average side membership at points", 3270, -220,
                      data_type="FLOAT", domain="FACE")
    connect(side_role, side_field.inputs["Value"])
    side = compare("GREATER_THAN", "Points on side faces", 3470, -220, side_field.outputs["Value"], 0, "FLOAT")
    stones = store(stones, "Sides", "FLOAT", "POINT", side, 3710, 550)
    stones = store(stones, FRONT_RIM, "FLOAT", "EDGE", 0, 3920, 550, selection=back)
    depth_offset = scaled_offset(depth, "Stone depth offset", 3710, -260)
    stones = set_position(stones, "Move the stone fronts outward", 4130, 550,
                          offset=depth_offset, selection=front)
    stones = store(stones, "masonpy_depth_vector", "FLOAT_VECTOR", "POINT",
                   depth_offset, 4340, 550, selection=front)
    core = set_position(split.outputs["Selection"], "Set backing thickness", 3920, 160,
                        offset=scaled_offset(thickness, "Backing offset", 3710, -480))
    join = node("GeometryNodeJoinGeometry", "Stones and backing", 4570, 550)
    connect(stones, join.inputs["Geometry"])
    connect(core, join.inputs["Geometry"])
    connect(join.outputs["Geometry"], output.inputs["Geometry"])


def set_input(modifier, identifier, value, *, legacy_value=None):
    """Blender 5.3 exposes modifier sockets as RNA input properties."""
    if hasattr(modifier, "properties"):
        getattr(modifier.properties.inputs, identifier).value = value
    else:
        modifier[identifier] = value if legacy_value is None else legacy_value


def apply_live_modifier(obj, result, group, options):
    modifier = next(
        (m for m in obj.modifiers if m.type == "NODES" and m.node_group
         and m.node_group.get("masonpy_live")),
        None,
    )
    if group is None:
        if modifier:
            obj.modifiers.remove(modifier)
        return

    previous = json.loads(obj.masonry.applied_recipe or "{}")
    old_build = previous.get("recipe", {}).get("build", {})
    if modifier is not None and modifier.node_group != group:
        values = {}
        for item in modifier.node_group.interface.items_tree:
            if item.item_type == "SOCKET" and item.in_out == "INPUT" and item.name != "Geometry":
                try:
                    values[item.name] = (getattr(modifier.properties.inputs, item.identifier).value
                                         if hasattr(modifier, "properties") else modifier[item.identifier])
                except (AttributeError, KeyError):
                    pass
        modifier.node_group = group
        for item in group.interface.items_tree:
            if item.item_type == "SOCKET" and item.in_out == "INPUT" and item.name in values:
                set_input(modifier, item.identifier, values[item.name])
    if modifier is None:
        from .cage import cage_modifier

        cage = cage_modifier(obj)
        index = list(obj.modifiers).index(cage) + 1 if cage is not None else 0
        modifier = obj.modifiers.new(GROUP_NAME, "NODES")
        modifier.node_group = group
        obj.modifiers.move(len(obj.modifiers) - 1, index)
        old_build = {}
    sockets = {s.name: s.identifier for s in group.interface.items_tree if s.item_type == "SOCKET" and s.in_out == "INPUT"}
    if previous.get("subdivision_level") != options.subdivision_level or not old_build:
        set_input(modifier, sockets["Level"], options.subdivision_level)
    build = result[0]["build"]
    for key, (name, *_rest) in CONTROLS.items():
        if old_build.get(key) != build[key]:
            value = build[key]
            if key == "primitive":
                set_input(
                    modifier, sockets[name], BACKINGS[value],
                    legacy_value=group["backing_ids"][value],
                )
            else:
                set_input(modifier, sockets[name], value)
    set_input(modifier, sockets["Core Inradius"], result[3]["core_inradius"])
    obj.update_tag()
