"""Build the shared Geometry Nodes modifier for live masonry."""

import json

import bpy
from masonpy.configuration import DEFAULT_BUILD_SETTINGS

GROUP_NAME = "MasonPy · Live Masonry"
GROUP_VERSION = 3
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
    output = node("NodeGroupOutput", "", 1140, 350)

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
    is_back = compare("EQUAL", "Stone back vertices", -760, -150, part, 1)
    zero_depth = compare("LESS_EQUAL", "Surface at zero depth", -520, -150, inputs["Stone Depth"], 0, "FLOAT")
    drop_back = logic("AND", "Hide back at zero depth", -285, 70, is_back, zero_depth)
    drop = logic("OR", "Remove inactive parts", -40, 300, drop_core, drop_back)
    delete = node("GeometryNodeDeleteGeometry", "Select active parts", 210, 350, domain="POINT")
    connect(inputs["Geometry"], delete.inputs["Geometry"])
    connect(drop, delete.inputs["Selection"])

    random = node("FunctionNodeRandomValue", "One sample per stone", -770, -420, data_type="FLOAT")
    for name, value in (("Min", -1.0), ("Max", 1.0), ("ID", stone_id), ("Seed", inputs["Detail Seed"])):
        connect(value, next(s for s in random.inputs if s.name == name and s.enabled))
    sample = next(s for s in random.outputs if s.enabled)
    variation = math("MULTIPLY", "Relative variation", -520, -400, sample, inputs["Depth Variation"])
    factor = math("ADD", "Depth multiplier", -285, -350, variation, 1)
    depth = math("MULTIPLY", "Stone depth", -40, -300, factor, inputs["Stone Depth"])
    limit = math("MULTIPLY", "Keep inner rim open", -520, -690, inputs["Core Inradius"], 0.999)
    thickness = math("MINIMUM", "Tube thickness", -285, -610, limit, inputs["Core Thickness"])

    amount = node("GeometryNodeSwitch", "Stone depth or core thickness", 210, -200, input_type="FLOAT")
    connect(is_core, amount.inputs["Switch"])
    connect(depth, amount.inputs["False"])
    connect(thickness, amount.inputs["True"])
    vector = node("ShaderNodeVectorMath", "Scale projection displacement", 735, -150, operation="SCALE")
    connect(offset, vector.inputs[0])
    connect(amount.outputs[0], vector.inputs["Scale"])
    position = node("GeometryNodeSetPosition", "Build depth and backing", 930, 350)
    split = node("GeometryNodeSeparateGeometry", "Keep backing coarse", 420, 550, domain="POINT")
    connect(delete.outputs["Geometry"], split.inputs["Geometry"])
    connect(is_core, split.inputs["Selection"])
    subdivide = node("GeometryNodeSubdivideMesh", "Simple surface refinement", 620, 550)
    connect(split.outputs["Inverted"], subdivide.inputs["Mesh"])
    connect(inputs["Level"], subdivide.inputs["Level"])
    join = node("GeometryNodeJoinGeometry", "Stones and backing", 800, 550)
    connect(subdivide.outputs["Mesh"], join.inputs["Geometry"])
    connect(split.outputs["Selection"], join.inputs["Geometry"])
    connect(join.outputs["Geometry"], position.inputs["Geometry"])
    connect(vector.outputs["Vector"], position.inputs["Offset"])
    connect(position.outputs["Geometry"], output.inputs["Geometry"])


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
        modifier = obj.modifiers.new(GROUP_NAME, "NODES")
        modifier.node_group = group
        obj.modifiers.move(len(obj.modifiers) - 1, 0)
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
