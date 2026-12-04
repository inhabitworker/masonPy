"""Editable box-cage deformation in Blender, upstream of stone depth."""

import bpy

from .live import set_input
from .properties import masonry_object

NAME = "MasonPy · Deform Cage"
REST = "masonpy_cage_rest"
MARKER = "masonpy_cage_deform"
DIRECTIONS = ("X", "Y", "Z")


class CageGraph:
    """Build the vector fields shared by the box sampler and modifier."""

    def __init__(self, tree):
        self.tree = tree

    def socket(self, name, kind, *, output=False, description=""):
        return self.tree.interface.new_socket(
            name=name, socket_type="NodeSocket" + kind,
            in_out="OUTPUT" if output else "INPUT", description=description,
        )

    def node(self, kind, label, x, y, **settings):
        node = self.tree.nodes.new(kind)
        node.label = label
        node.location = (x, y)
        for key, value in settings.items():
            setattr(node, key, value)
        return node

    def connect(self, value, socket):
        if isinstance(value, bpy.types.NodeSocket):
            self.tree.links.new(value, socket)
        else:
            socket.default_value = value

    def attribute(self, name, data_type, x, y):
        node = self.node("GeometryNodeInputNamedAttribute", name, x, y, data_type=data_type)
        node.inputs["Name"].default_value = name
        return node.outputs

    def vector(self, operation, label, x, y, a, b=None):
        node = self.node("ShaderNodeVectorMath", label, x, y, operation=operation)
        self.connect(a, node.inputs[0])
        if b is not None:
            self.connect(b, node.inputs[1])
        return node.outputs["Value" if operation == "LENGTH" else "Vector"]

    def combine(self, label, x, y, xyz):
        node = self.node("ShaderNodeCombineXYZ", label, x, y)
        for axis, value in zip(DIRECTIONS, xyz):
            self.connect(value, node.inputs[axis])
        return node.outputs[0]

    def switch(self, label, kind, x, y, condition, off, on):
        node = self.node("GeometryNodeSwitch", label, x, y, input_type=kind)
        for name, value in (("Switch", condition), ("False", off), ("True", on)):
            self.connect(value, node.inputs[name])
        return node.outputs[0]


def build_box_field(tree):
    """Interpolate corner displacement and measure the local stretch along each axis."""
    graph = CageGraph(tree)
    graph.socket("Cage", "Geometry")
    graph.socket("Position", "Vector")
    graph.socket("Displacement", "Vector", output=True)
    graph.socket("Axis Scale", "Vector", output=True)
    inputs = graph.node("NodeGroupInput", "Box and sample position", -1000, 450).outputs
    output = graph.node("NodeGroupOutput", "", 2600, 450)
    rest = graph.attribute(REST, "FLOAT_VECTOR", -1000, 140)["Attribute"]
    position = graph.node("GeometryNodeInputPosition", "Edited corners", -1000, -50).outputs[0]
    delta = graph.vector("SUBTRACT", "Corner displacement", -780, -50, position, rest)

    def sample(index, value, x, y):
        node = graph.node("GeometryNodeSampleIndex", f"Corner {index}", x, y,
                          data_type="FLOAT_VECTOR", domain="POINT")
        graph.connect(inputs["Cage"], node.inputs["Geometry"])
        graph.connect(value, node.inputs["Value"])
        node.inputs["Index"].default_value = index
        return node.outputs["Value"]

    lo, hi = (sample(i, rest, -760, 450 - j * 250) for j, i in enumerate((0, 7)))
    span = graph.vector("SUBTRACT", "Rest dimensions", -530, 300, hi, lo)
    relative = graph.vector("SUBTRACT", "Position from lower corner", -530, 540, inputs["Position"], lo)
    uvw = graph.vector("DIVIDE", "Box coordinates", -320, 540, relative, span)

    def separate(value, label, x, y):
        node = graph.node("ShaderNodeSeparateXYZ", label, x, y)
        graph.connect(value, node.inputs[0])
        return tuple(node.outputs[axis] for axis in DIRECTIONS)

    factors = separate(uvw, "Axis coordinates", -110, 540)
    dimensions = separate(span, "Axis dimensions", -110, 300)
    corners = [sample(i, delta, -530, 0 - i * 215) for i in range(8)]

    def blend(a, b, factor, label, x, y):
        node = graph.node("ShaderNodeMix", label, x, y, data_type="VECTOR", clamp_factor=False)
        graph.connect(factor, next(s for s in node.inputs if s.name == "Factor" and s.enabled))
        graph.connect(a, next(s for s in node.inputs if s.name == "A" and s.enabled))
        graph.connect(b, next(s for s in node.inputs if s.name == "B" and s.enabled))
        return next(s for s in node.outputs if s.enabled)

    def interpolate(fixed_axis=None, side=None, y=0):
        values = corners
        for axis, factor in enumerate(factors):
            pairs = zip(values[::2], values[1::2])
            if axis == fixed_axis:
                values = [pair[side] for pair in pairs]
            else:
                values = [blend(a, b, factor, f"Interpolate {DIRECTIONS[axis]}",
                                130 + axis * 205, y - i * 210)
                          for i, (a, b) in enumerate(pairs)]
        return values[0]

    graph.connect(interpolate(y=550), output.inputs["Displacement"])
    scales = []
    for axis, (label, dimension) in enumerate(zip(DIRECTIONS, dimensions)):
        y = -410 - axis * 920
        low = interpolate(axis, 0, y)
        high = interpolate(axis, 1, y - 450)
        change = graph.vector("SUBTRACT", f"{label} displacement change", 790, y, high, low)
        rest_axis = graph.combine(f"{label} rest span", 790, y - 210,
                                  [dimension if j == axis else 0 for j in range(3)])
        deformed_axis = graph.vector("ADD", f"{label} deformed span", 1000, y, rest_axis, change)
        length = graph.vector("LENGTH", f"{label} deformed length", 1210, y, deformed_axis)
        ratio = graph.node("ShaderNodeMath", f"{label} stretch", 1420, y, operation="DIVIDE")
        graph.connect(length, ratio.inputs[0])
        graph.connect(dimension, ratio.inputs[1])
        scales.append(ratio.outputs[0])
    graph.connect(graph.combine("Axis stretch", 1680, -410, scales), output.inputs["Axis Scale"])


def build_modifier(tree, field):
    graph = CageGraph(tree)
    graph.socket("Geometry", "Geometry")
    graph.socket("Geometry", "Geometry", output=True)
    graph.socket("Cage", "Object").hide_in_modifier = True
    graph.socket("Stagger Stones", "Bool", description="Move each stone as a unit and keep its orientation")
    scale = graph.socket("Scale Stones", "Bool", description="In staggered mode, resize each stone along the masonry axes")
    scale.default_value = True
    inputs = graph.node("NodeGroupInput", "Cage controls", -1150, 610).outputs
    output = graph.node("NodeGroupOutput", "", 1950, 610)
    cage = graph.node("GeometryNodeObjectInfo", "Cage in masonry space", -930, 380, transform_space="RELATIVE")
    graph.connect(inputs["Cage"], cage.inputs["Object"])
    box = cage.outputs["Geometry"]
    position = graph.node("GeometryNodeInputPosition", "Sheet position", -1150, 40).outputs[0]

    def evaluate(at, label, x, y):
        node = graph.node("GeometryNodeGroup", label, x, y, node_tree=field)
        graph.connect(box, node.inputs["Cage"])
        graph.connect(at, node.inputs["Position"])
        return node.outputs

    smooth = evaluate(position, "Per-vertex deformation", -110, 180)["Displacement"]
    stone_id = graph.attribute("masonry_stone_id", "INT", -1150, -240)["Attribute"]

    def per_stone_total(value, label, kind, x, y):
        node = graph.node("GeometryNodeAccumulateField", label, x, y, data_type=kind, domain="POINT")
        graph.connect(stone_id, node.inputs["Group ID"])
        graph.connect(value, node.inputs["Value"])
        return node.outputs["Total"]

    total = per_stone_total(position, "Sum of stone positions", "FLOAT_VECTOR", -900, -160)
    count = per_stone_total(1, "Points per stone", "INT", -900, -440)
    center = graph.vector("DIVIDE", "Stone point centroid", -665, -170, total, count)
    at_center = evaluate(center, "Deformation at stone center", -440, -180)
    relative = graph.vector("SUBTRACT", "Position from stone center", -440, -430, position, center)
    stretch = graph.vector("SUBTRACT", "Change in scale", -215, -225, at_center["Axis Scale"], (1, 1, 1))
    resize = graph.vector("MULTIPLY", "Scale change around center", 0, -420, relative, stretch)
    extra = graph.switch("Optional stone scaling", "VECTOR", 215, -345, inputs["Scale Stones"], (0, 0, 0), resize)
    stagger = graph.vector("ADD", "Staggered displacement", 425, -320, at_center["Displacement"], extra)
    is_stone = graph.node("FunctionNodeCompare", "Exclude backing", -680, -650,
                          data_type="INT", operation="GREATER_EQUAL")
    graph.connect(stone_id, next(s for s in is_stone.inputs if s.name == "A" and s.enabled))
    stagger_stones = graph.node("FunctionNodeBooleanMath", "Stagger stone islands", -435, -650, operation="AND")
    graph.connect(is_stone.outputs[0], stagger_stones.inputs[0])
    graph.connect(inputs["Stagger Stones"], stagger_stones.inputs[1])
    use_stagger = stagger_stones.outputs[0]
    deformation = graph.switch("Deformation mode", "VECTOR", 670, 180, use_stagger, smooth, stagger)

    offsets = graph.attribute("masonpy_unit_offset", "FLOAT_VECTOR", -675, -930)
    offset = offsets["Attribute"]
    end = graph.vector("ADD", "Stone depth endpoint", -440, -950, position, offset)
    end_delta = evaluate(end, "Deform depth endpoint", -215, -935)["Displacement"]
    offset_change = graph.vector("SUBTRACT", "Depth displacement change", 20, -930, end_delta, smooth)
    smooth_offset = graph.vector("ADD", "Deformed depth vector", 230, -920, offset, offset_change)
    new_offset = graph.switch("Keep staggered depth direction", "VECTOR", 460, -880, use_stagger, smooth_offset, offset)
    store = graph.node("GeometryNodeStoreNamedAttribute", "Update live depth vectors", 720, 610,
                       data_type="FLOAT_VECTOR", domain="POINT")
    graph.connect(inputs["Geometry"], store.inputs["Geometry"])
    graph.connect("masonpy_unit_offset", store.inputs["Name"])
    graph.connect(new_offset, store.inputs["Value"])
    graph.connect(offsets["Exists"], store.inputs["Selection"])

    move = graph.node("GeometryNodeSetPosition", "Deform stone surfaces", 1210, 610)
    graph.connect(store.outputs[0], move.inputs["Geometry"])
    graph.connect(deformation, move.inputs["Offset"])
    size = graph.node("GeometryNodeAttributeDomainSize", "Check cage point count", 970, 240, component="MESH")
    graph.connect(box, size.inputs["Geometry"])
    valid = graph.node("FunctionNodeCompare", "Require eight cage corners", 1220, 200,
                       data_type="INT", operation="EQUAL")
    for name, value in (("A", size.outputs["Point Count"]), ("B", 8)):
        graph.connect(value, next(s for s in valid.inputs if s.name == name and s.enabled))
    result = graph.switch("Bypass missing or changed cage", "GEOMETRY", 1510, 610, valid.outputs[0],
                          inputs["Geometry"], move.outputs["Geometry"])
    graph.connect(result, output.inputs["Geometry"])


def cage_group():
    for group in bpy.data.node_groups:
        if group.bl_idname == "GeometryNodeTree" and group.get(MARKER) == 1:
            return group
    field = bpy.data.node_groups.new("MasonPy · Box Interpolation", "GeometryNodeTree")
    group = bpy.data.node_groups.new(NAME, "GeometryNodeTree")
    try:
        build_box_field(field)
        build_modifier(group, field)
    except Exception:
        bpy.data.node_groups.remove(group)
        bpy.data.node_groups.remove(field)
        raise
    group[MARKER] = 1
    return group


def cage_modifier(obj):
    return next((modifier for modifier in obj.modifiers
                 if modifier.type == "NODES" and modifier.node_group
                 and modifier.node_group.get(MARKER)), None)


def owned_cage(obj):
    return next((child for child in obj.children if child.type == "MESH"
                 and child.masonry_owner == obj and child.get(MARKER)), None)


def ensure_cage(context, obj, group=None):
    """Create or reconnect the owned box without binding to stone topology."""
    modifier = cage_modifier(obj)
    group = modifier.node_group if modifier is not None else group or cage_group()
    box = owned_cage(obj)
    created = box is None
    if created:
        bounds = zip(*(vertex.co for vertex in obj.data.vertices))
        # Give a flat wall usable depth while keeping each long axis close to the wall.
        minimum_padding = obj.masonry.unit_scale * 0.5
        limits = []
        for axis in bounds:
            low, high = min(axis), max(axis)
            padding = max((high - low) * 0.02, minimum_padding)
            limits.append((low - padding, high + padding))
        points = [(x, y, z) for z in limits[2] for y in limits[1] for x in limits[0]]
        faces = [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4),
                 (1, 3, 7, 5), (3, 2, 6, 7), (2, 0, 4, 6)]
        mesh = bpy.data.meshes.new(NAME)
        mesh.from_pydata(points, [], faces)
        rest = mesh.attributes.new(REST, "FLOAT_VECTOR", "POINT")
        rest.data.foreach_set("vector", [component for point in points for component in point])
        mesh.update()
        box = bpy.data.objects.new(NAME, mesh)
        collection = obj.users_collection[0] if obj.users_collection else context.collection
        collection.objects.link(box)
        box.parent = obj
        box.masonry_owner = obj
        box[MARKER] = True
        box.display_type = "WIRE"
        box.show_in_front = True
        box.hide_render = True

    new_modifier = modifier is None
    if new_modifier:
        modifier = obj.modifiers.new(NAME, "NODES")
        modifier.node_group = group
    try:
        socket = next(item for item in group.interface.items_tree if item.name == "Cage")
        set_input(modifier, socket.identifier, box)
        if new_modifier:
            # A surface may already have a user-supplied Solidify or other depth modifier.
            obj.modifiers.move(len(obj.modifiers) - 1, 0)
        obj.update_tag()
    except Exception:
        if new_modifier:
            obj.modifiers.remove(modifier)
        if created:
            mesh = box.data
            bpy.data.objects.remove(box, do_unlink=True)
            bpy.data.meshes.remove(mesh)
        raise
    return box


class MESH_OT_masonry_cage(bpy.types.Operator):
    """Add the deformation cage or select it for editing."""

    bl_idname = "mesh.masonry_cage"
    bl_label = "Add or Select Deform Cage"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        obj = masonry_object(context)
        return (context.mode == "OBJECT" and obj is not None and obj.library is None
                and obj.get("masonry_output") in {"LIVE", "SURFACE"})

    def execute(self, context):
        obj = masonry_object(context)
        try:
            box = ensure_cage(context, obj)
        except (RuntimeError, TypeError, ValueError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        box.hide_set(False)
        for selected in context.selected_objects:
            selected.select_set(False)
        box.select_set(True)
        context.view_layer.objects.active = box
        return {"FINISHED"}
