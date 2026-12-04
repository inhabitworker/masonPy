"""Optional front relief evaluated after Live Masonry and its subdivision."""

import math as constants

import bpy

from .build import FRONT_RIM, RIM_POSITION, RIM_SCALE
from .live import set_input
from .properties import masonry_object
from .sampling import CONTINUOUS, STONES

NAME = "MasonPy · Relief"
GROUP_VERSION = 2


def build_relief(group):
    """Build a native height sampler and apply its scalar along the selected direction."""

    def socket(name, kind, default=None, *, minimum=None, description="", parent=None):
        item = group.interface.new_socket(
            name=name, in_out="INPUT", socket_type="NodeSocket" + kind, parent=parent
        )
        item.description = description
        if default is not None:
            item.default_value = default
        if minimum is not None:
            item.min_value = minimum
        return item

    def node(kind, label, x, y, **settings):
        item = group.nodes.new(kind)
        item.label = label
        item.location = x, y
        for key, value in settings.items():
            setattr(item, key, value)
        return item

    def connect(value, target):
        if isinstance(value, bpy.types.NodeSocket):
            group.links.new(value, target)
        else:
            target.default_value = value

    def math(operation, a, b, x, y):
        item = node("ShaderNodeMath", operation, x, y, operation=operation)
        connect(a, item.inputs[0])
        connect(b, item.inputs[1])
        return item.outputs[0]

    def attribute(name, kind, x, y):
        item = node("GeometryNodeInputNamedAttribute", name, x, y, data_type=kind)
        item.inputs["Name"].default_value = name
        return item.outputs["Attribute"], item.outputs["Exists"]

    def switch(kind, condition, off, on, x, y):
        item = node("GeometryNodeSwitch", "", x, y, input_type=kind)
        for name, value in (("Switch", condition), ("False", off), ("True", on)):
            connect(value, item.inputs[name])
        return item.outputs[0]

    def vector_scale(vector, scale, x, y):
        item = node("ShaderNodeVectorMath", "", x, y, operation="SCALE")
        connect(vector, item.inputs[0])
        connect(scale, item.inputs["Scale"])
        return item.outputs["Vector"]

    def menu(title, entries, x, y):
        socket(title, "Menu")
        item = node("GeometryNodeMenuSwitch", title, x, y, data_type="INT")
        item.enum_items.clear()
        for index, label in enumerate(entries):
            item.enum_items.new(label)
            item.inputs[label].default_value = index
        item.inputs["Menu"].default_value = entries[0]
        return item

    socket("Geometry", "Geometry")
    source = menu("Source", ("Procedural", "Image", "Quarry Faced"), -1250, 200)
    sampling = menu("Sampling", ("Continuous", "Per Stone"), -1500, -100)
    direction = menu("Direction", ("Front Direction", "Vertex Normals"), 350, -550)
    socket(
        "Height Image",
        "Image",
        description="Use a grayscale height map with Non-Color data",
    )
    socket(
        "Broad Size",
        "Float",
        1.5,
        minimum=0.001,
        description="Feature size in wall grid units",
    )
    socket("Broad Amount", "Float", 0.7, minimum=0)
    socket(
        "Grain Size",
        "Float",
        0.2,
        minimum=0.001,
        description="Feature size in wall grid units",
    )
    socket("Grain Amount", "Float", 0.3, minimum=0)
    socket("Strength", "Float", 0.25, description="Relief height in masonry grid units by default")
    socket("Use Object Units", "Bool", False, description="Interpret Strength in Blender object units")
    midpoint = socket("Midlevel", "Float", 0.5, minimum=0)
    midpoint.max_value = 1
    socket("Inward Only", "Bool", False, description="Clamp outward relief to zero")
    edges = group.interface.new_panel("Edges and Thickness")
    socket("Edge Margin", "Float", 0, minimum=0, parent=edges,
           description="Width of the undisturbed perimeter in grid units")
    socket("Edge Fade", "Float", 0.25, minimum=0, parent=edges,
           description="Transition width beyond the margin in grid units")
    socket("Limit Inward Depth", "Bool", True, parent=edges,
           description="Limit inward relief using the actual local stone depth")
    minimum = socket("Minimum Thickness", "Float", 0.25, minimum=0, parent=edges,
                     description="Fraction of existing thickness to retain when cutting inward")
    minimum.max_value = 1
    group.interface.new_socket(
        name="Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry"
    )
    inputs = node("NodeGroupInput", "", -1790, 450).outputs
    for item in (source, sampling, direction):
        connect(inputs[item.label], item.inputs["Menu"])

    continuous, _ = attribute(CONTINUOUS, "FLOAT_VECTOR", -1500, -400)
    stones, _ = attribute(STONES, "FLOAT_VECTOR", -1500, -650)
    uv = switch("VECTOR", sampling.outputs[0], continuous, stones, -1220, -250)
    size, _ = attribute("masonpy_texture_size", "FLOAT", -1220, -550)
    coordinates = vector_scale(uv, size, -1000, -450)

    # Embed the perimeter on a circle so continuous noise closes at the seam.
    period, _ = attribute("masonpy_relief_period", "FLOAT", -1500, -940)
    radius = math("DIVIDE", period, constants.tau, -1280, -920)
    split = node("ShaderNodeSeparateXYZ", "Wall coordinates", -1300, -1140)
    connect(coordinates, split.inputs[0])
    angle = math("DIVIDE", split.outputs["X"], radius, -1080, -920)
    circle = node("ShaderNodeCombineXYZ", "Periodic column sampling", -680, -1150)
    for axis, operation, y in (("X", "COSINE", -1160), ("Z", "SINE", -1360)):
        wave = math(operation, angle, 0, -900, y)
        connect(math("MULTIPLY", wave, radius, -700, y - 240), circle.inputs[axis])
    connect(split.outputs["Y"], circle.inputs["Y"])
    continuous_column = math(
        "MULTIPLY",
        math("GREATER_THAN", period, 0, -1250, -1570),
        math("SUBTRACT", 1, sampling.outputs[0], -1250, -1760),
        -1030,
        -1600,
    )
    coordinates = switch(
        "VECTOR", continuous_column, coordinates, circle.outputs[0], -850, -600
    )

    def noise(label, y):
        item = node("ShaderNodeTexNoise", label, -570, y, noise_dimensions="3D")
        connect(coordinates, item.inputs["Vector"])
        connect(
            math("DIVIDE", 1, inputs[label + " Size"], -820, y), item.inputs["Scale"]
        )
        return math("MULTIPLY", item.outputs["Fac"], inputs[label + " Amount"], -340, y)

    broad, grain = noise("Broad", -300), noise("Grain", -720)
    total = math("ADD", broad, grain, -100, -350)
    weights = math("ADD", inputs["Broad Amount"], inputs["Grain Amount"], -340, -1060)
    procedural = switch(
        "FLOAT",
        math("GREATER_THAN", weights, 0, -100, -1020),
        inputs["Midlevel"],
        math("DIVIDE", total, weights, 95, -350),
        300,
        -260,
    )
    image = node(
        "GeometryNodeImageTexture", "Height map", -790, 180, extension="REPEAT"
    )
    connect(inputs["Height Image"], image.inputs["Image"])
    connect(uv, image.inputs["Vector"])
    info = node("GeometryNodeImageInfo", "Check image", -800, 520)
    connect(inputs["Height Image"], info.inputs["Image"])
    image_sample = switch(
        "FLOAT",
        math("GREATER_THAN", info.outputs["Width"], 0, -550, 500),
        inputs["Midlevel"],
        image.outputs["Color"],
        -300,
        180,
    )
    facets = node("ShaderNodeTexVoronoi", "Angular fracture facets", -580, -1120,
                  voronoi_dimensions="3D", feature="DISTANCE_TO_EDGE")
    connect(coordinates, facets.inputs["Vector"])
    connect(math("DIVIDE", 1, inputs["Broad Size"], -800, -1080), facets.inputs["Scale"])
    ridge = math("MULTIPLY", facets.outputs["Distance"], 2, -350, -1180)
    facet_height = math("MINIMUM", math("ADD", ridge, .30, -120, -1180), 1, 100, -1180)
    roughness = math("ADD", math("MULTIPLY", procedural, .5, -120, -1430), .5, 100, -1420)
    quarry = math("MULTIPLY", facet_height, roughness, 330, -1260)
    is_procedural = math("LESS_THAN", source.outputs[0], 1, 315, 140)
    is_quarry = math("GREATER_THAN", source.outputs[0], 1, 315, -75)
    height = switch("FLOAT", is_procedural, image_sample, procedural, 535, 220)
    height = switch("FLOAT", is_quarry, height, quarry, 750, 220)
    neutral = switch("FLOAT", is_quarry, inputs["Midlevel"], 0, 535, -70)
    grid_unit, _ = attribute("masonpy_grid_unit", "FLOAT", 535, -290)
    strength = switch("FLOAT", inputs["Use Object Units"],
                      math("MULTIPLY", inputs["Strength"], grid_unit, 745, -290),
                      inputs["Strength"], 960, -150)
    signed = math(
        "MULTIPLY",
        math("SUBTRACT", height, neutral, 960, 180),
        strength,
        1170,
        180,
    )
    displacement = switch(
        "FLOAT",
        inputs["Inward Only"],
        signed,
        math("MINIMUM", signed, 0, 1380, 0),
        1590,
        180,
    )
    reference, exists = attribute("masonpy_unit_offset", "FLOAT_VECTOR", 330, -820)
    unit = node(
        "ShaderNodeVectorMath", "Unit front direction", 560, -760, operation="NORMALIZE"
    )
    connect(reference, unit.inputs[0])
    normal = node("GeometryNodeInputNormal", "Incoming vertex normals", 550, -970)
    vector = switch(
        "VECTOR",
        direction.outputs[0],
        unit.outputs["Vector"],
        normal.outputs["Normal"],
        820,
        -650,
    )
    depth, _ = attribute("masonpy_depth_vector", "FLOAT_VECTOR", 1050, -1180)
    length = node("ShaderNodeVectorMath", "Actual depth", 1250, -1180, operation="LENGTH")
    connect(depth, length.inputs[0])
    projected = node("ShaderNodeVectorMath", "Depth projected onto the front normal", 1250, -1430,
                     operation="DOT_PRODUCT")
    connect(depth, projected.inputs[0])
    connect(normal.outputs["Normal"], projected.inputs[1])
    remaining = math("SUBTRACT", inputs["Minimum Thickness"], 1, 1470, -1450)
    floor = math("MULTIPLY", math("ABSOLUTE", projected.outputs["Value"], 0, 1470, -1220),
                 remaining, 1690, -1300)
    limit = math("MULTIPLY", inputs["Limit Inward Depth"],
                 math("GREATER_THAN", length.outputs["Value"], 0, 1470, -1010), 1690, -1000)
    displacement = switch("FLOAT", limit, displacement,
                          math("MAXIMUM", displacement, floor, 1895, -40), 2110, 180)

    # The rest positions place each stone in its own tile, allowing one shared
    # proximity query without letting a neighboring stone supply the rim.
    rest, has_rest = attribute(RIM_POSITION, "FLOAT_VECTOR", -1480, 1050)
    scale, _ = attribute(RIM_SCALE, "FLOAT", -1040, 1250)
    rim, _ = attribute(FRONT_RIM, "FLOAT", -1490, 760)
    separate = node("GeometryNodeSeparateGeometry", "Keep front rim edges", -1270, 780, domain="EDGE")
    connect(inputs["Geometry"], separate.inputs["Geometry"])
    connect(rim, separate.inputs["Selection"])
    rest_rim = node("GeometryNodeSetPosition", "Restore undeformed rim coordinates", -1040, 860)
    connect(separate.outputs["Selection"], rest_rim.inputs["Geometry"])
    connect(rest, rest_rim.inputs["Position"])
    nearest = node("GeometryNodeProximity", "Distance to the same stone's rim", -800, 920,
                   target_element="EDGES")
    connect(rest_rim.outputs[0], nearest.inputs["Geometry"])
    connect(rest, nearest.inputs["Sample Position"])
    distance = math("MULTIPLY", nearest.outputs["Distance"], scale, -585, 1270)
    edge_end = math("ADD", inputs["Edge Margin"], inputs["Edge Fade"], -585, 1040)
    fade = node("ShaderNodeMapRange", "Ease into the relief", -365, 1080,
                interpolation_type="SMOOTHSTEP")
    connect(distance, fade.inputs["Value"])
    connect(inputs["Edge Margin"], fade.inputs["From Min"])
    connect(edge_end, fade.inputs["From Max"])
    edge = switch("FLOAT", math("GREATER_THAN", inputs["Edge Fade"], 0, -370, 740),
                  math("GREATER_THAN", distance, inputs["Edge Margin"], -365, 530),
                  fade.outputs["Result"], -130, 1010)
    edge_enabled = math("MULTIPLY", math("MULTIPLY", has_rest, nearest.outputs["Is Valid"], -575, 775),
                        math("GREATER_THAN", edge_end, 0, -365, 300), -130, 740)
    edge = switch("FLOAT", edge_enabled, 1, edge, 95, 980)
    displacement = math("MULTIPLY", displacement, edge, 2350, 180)
    mask, _ = attribute("masonpy_relief_front", "FLOAT", 900, -980)
    front = math(
        "MULTIPLY", exists, math("GREATER_THAN", mask, 0.9999, 1140, -930), 1350, -780
    )
    result = inputs["Geometry"]
    for i, (name, value) in enumerate((
        ("masonpy_relief_height", height),
        ("masonpy_edge_distance", distance),
        ("masonpy_relief_mask", edge),
    )):
        store = node("GeometryNodeStoreNamedAttribute", name, 1580 + i * 230, 615,
                     data_type="FLOAT", domain="POINT")
        connect(result, store.inputs["Geometry"])
        connect(front, store.inputs["Selection"])
        store.inputs["Name"].default_value = name
        connect(value, store.inputs["Value"])
        result = store.outputs["Geometry"]
    position = node("GeometryNodeSetPosition", "Move the front only", 2590, 615)
    connect(result, position.inputs["Geometry"])
    connect(front, position.inputs["Selection"])
    connect(vector_scale(vector, displacement, 2360, -100), position.inputs["Offset"])
    output = node("NodeGroupOutput", "", 2820, 615)
    connect(position.outputs["Geometry"], output.inputs["Geometry"])


def relief_group():
    """Share the generated node group across masonry objects."""
    for group in bpy.data.node_groups:
        if group.bl_idname == "GeometryNodeTree" and group.get("masonpy_relief") == GROUP_VERSION:
            return group
    group = bpy.data.node_groups.new(NAME, "GeometryNodeTree")
    try:
        build_relief(group)
    except Exception:
        bpy.data.node_groups.remove(group)
        raise
    group["masonpy_relief"] = GROUP_VERSION
    return group


def relief_modifier(obj):
    return next((m for m in obj.modifiers if m.type == "NODES"
                 and m.node_group and m.node_group.get("masonpy_relief")), None)


def relief_inputs(group):
    return {item.name: item.identifier for item in group.interface.items_tree
            if item.item_type == "SOCKET" and item.in_out == "INPUT" and item.name != "Geometry"}


class MESH_OT_add_masonry_relief(bpy.types.Operator):
    """Add optional image or procedural surface relief after Live Masonry."""

    bl_idname = "mesh.add_masonry_relief"
    bl_label = "Add Relief"
    bl_options = {"REGISTER", "UNDO"}

    quarry_face: bpy.props.BoolProperty(name="Quarry Face", default=False, options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        obj = masonry_object(context)
        modifier = relief_modifier(obj) if obj is not None else None
        return (
            context.mode == "OBJECT"
            and obj is not None
            and obj.library is None
            and RIM_POSITION in obj.data.attributes
            and (modifier is None or modifier.node_group.get("masonpy_relief") < GROUP_VERSION)
        )

    def execute(self, context):
        obj = masonry_object(context)
        group = relief_group()
        sockets = relief_inputs(group)
        modifier = relief_modifier(obj)
        if modifier is not None:
            values = {}
            for name, identifier in relief_inputs(modifier.node_group).items():
                if hasattr(modifier, "properties"):
                    values[name] = getattr(modifier.properties.inputs, identifier).value
                elif identifier in modifier:
                    values[name] = modifier[identifier]
            modifier.node_group = group
            values.update({"Use Object Units": True, "Edge Fade": 0.0, "Limit Inward Depth": False})
            for name, value in values.items():
                set_input(modifier, sockets[name], value)
            obj.update_tag()
            return {"FINISHED"}

        modifier = obj.modifiers.new(NAME, "NODES")
        modifier.node_group = group
        if self.quarry_face:
            for name, value in (("Source", "Quarry Faced"), ("Sampling", "Per Stone")):
                menu = next(node for node in group.nodes
                            if node.bl_idname == "GeometryNodeMenuSwitch" and node.label == name)
                token = int(menu.inputs[value].identifier.split("_")[1])
                set_input(modifier, sockets[name], value, legacy_value=token)
            for name, value in (
                ("Strength", .55), ("Broad Size", 3.0),
                ("Grain Size", .55), ("Grain Amount", .10),
                ("Edge Margin", .12), ("Edge Fade", .5),
            ):
                set_input(modifier, sockets[name], value)
        live_index = next(
            (
                i
                for i, item in enumerate(obj.modifiers)
                if item.type == "NODES"
                and item.node_group
                and item.node_group.get("masonpy_live")
            ),
            None,
        )
        if live_index is not None:
            obj.modifiers.move(len(obj.modifiers) - 1, live_index + 1)
        obj.update_tag()
        return {"FINISHED"}
