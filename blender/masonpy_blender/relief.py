"""Optional front relief evaluated after Live Masonry and its subdivision."""

import math as constants

import bpy

from .properties import masonry_object
from .sampling import CONTINUOUS, STONES

NAME = "MasonPy · Relief"


def build_relief(group):
    """Build a native height sampler and apply its scalar along the selected direction."""

    def socket(name, kind, default=None, *, minimum=None, description=""):
        item = group.interface.new_socket(
            name=name, in_out="INPUT", socket_type="NodeSocket" + kind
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
    source = menu("Source", ("Procedural", "Image"), -1250, 200)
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
    socket("Strength", "Float", 0.015, description="Relief height in object units")
    midpoint = socket("Midlevel", "Float", 0.5, minimum=0)
    midpoint.max_value = 1
    socket("Inward Only", "Bool", False, description="Clamp outward relief to zero")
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
    height = switch("FLOAT", source.outputs[0], procedural, image_sample, 530, 180)
    signed = math(
        "MULTIPLY",
        math("SUBTRACT", height, inputs["Midlevel"], 760, 180),
        inputs["Strength"],
        960,
        180,
    )
    displacement = switch(
        "FLOAT",
        inputs["Inward Only"],
        signed,
        math("MINIMUM", signed, 0, 1150, 0),
        1360,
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
    mask, _ = attribute("masonpy_relief_front", "FLOAT", 900, -980)
    front = math(
        "MULTIPLY", exists, math("GREATER_THAN", mask, 0.9999, 1140, -930), 1350, -780
    )
    store = node(
        "GeometryNodeStoreNamedAttribute",
        "Height for materials",
        1560,
        490,
        data_type="FLOAT",
        domain="POINT",
    )
    connect(inputs["Geometry"], store.inputs["Geometry"])
    connect(front, store.inputs["Selection"])
    store.inputs["Name"].default_value = "masonpy_relief_height"
    connect(height, store.inputs["Value"])
    position = node("GeometryNodeSetPosition", "Move the front only", 1950, 490)
    connect(store.outputs["Geometry"], position.inputs["Geometry"])
    connect(front, position.inputs["Selection"])
    connect(vector_scale(vector, displacement, 1670, -180), position.inputs["Offset"])
    output = node("NodeGroupOutput", "", 2200, 490)
    connect(position.outputs["Geometry"], output.inputs["Geometry"])


def relief_group():
    """Share the generated node group across masonry objects."""
    for group in bpy.data.node_groups:
        if group.bl_idname == "GeometryNodeTree" and group.get("masonpy_relief") == 1:
            return group
    group = bpy.data.node_groups.new(NAME, "GeometryNodeTree")
    try:
        build_relief(group)
    except Exception:
        bpy.data.node_groups.remove(group)
        raise
    group["masonpy_relief"] = 1
    return group


class MESH_OT_add_masonry_relief(bpy.types.Operator):
    """Add optional image or procedural surface relief after Live Masonry."""

    bl_idname = "mesh.add_masonry_relief"
    bl_label = "Add Relief"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        obj = masonry_object(context)
        return (
            context.mode == "OBJECT"
            and obj is not None
            and obj.library is None
            and "masonpy_relief_front" in obj.data.attributes
            and not any(
                m.type == "NODES"
                and m.node_group
                and m.node_group.get("masonpy_relief")
                for m in obj.modifiers
            )
        )

    def execute(self, context):
        obj = masonry_object(context)
        group = relief_group()
        modifier = obj.modifiers.new(NAME, "NODES")
        modifier.node_group = group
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
        return {"FINISHED"}
