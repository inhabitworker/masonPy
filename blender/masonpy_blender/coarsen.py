"""Use Blender's planar dissolve on front interiors while protecting the rest."""

import math

import bpy

from .build import FACE_ROLES
from .properties import masonry_object

NAME = "MasonPy · Coarsen Front"
MARKER = "masonpy_front_coarsen"
SAVED_SEAMS = "masonpy_saved_uv_seams"


def fence_group(restore):
    stage = "restore" if restore else "protect"
    for group in bpy.data.node_groups:
        if group.bl_idname == "GeometryNodeTree" and group.get(MARKER) == stage:
            return group

    label = "Restore UV Seams" if restore else "Protect Front Perimeter"
    group = bpy.data.node_groups.new("MasonPy · " + label, "GeometryNodeTree")
    try:
        build_fence(group, restore)
    except Exception:
        bpy.data.node_groups.remove(group)
        raise
    group[MARKER] = stage
    return group


def build_fence(group, restore):
    def node(kind, label, x, y, **settings):
        item = group.nodes.new(kind)
        item.label = label
        item.location = (x, y)
        for key, value in settings.items():
            setattr(item, key, value)
        return item

    def attribute(name, kind, x, y):
        item = node("GeometryNodeInputNamedAttribute", name, x, y, data_type=kind)
        item.inputs["Name"].default_value = name
        return item.outputs["Attribute"]

    def compare(operation, label, a, b, x, y, kind="INT"):
        item = node("FunctionNodeCompare", label, x, y, data_type=kind, operation=operation)
        group.links.new(a, next(s for s in item.inputs if s.name == "A" and s.enabled))
        next(s for s in item.inputs if s.name == "B" and s.enabled).default_value = b
        return item.outputs[0]

    def logic(operation, label, a, b, x, y):
        item = node("FunctionNodeBooleanMath", label, x, y, operation=operation)
        group.links.new(a, item.inputs[0])
        if b is not None:
            group.links.new(b, item.inputs[1])
        return item.outputs[0]

    def store(geometry, name, value, x):
        item = node("GeometryNodeStoreNamedAttribute", name, x, 340,
                    data_type="BOOLEAN", domain="EDGE")
        group.links.new(geometry, item.inputs["Geometry"])
        group.links.new(value, item.inputs["Value"])
        item.inputs["Name"].default_value = name
        return item.outputs["Geometry"]

    for direction in ("INPUT", "OUTPUT"):
        group.interface.new_socket(name="Geometry", in_out=direction, socket_type="NodeSocketGeometry")
    geometry = node("NodeGroupInput", "", -1020, 340).outputs[0]
    output = node("NodeGroupOutput", "", 770, 340)
    if restore:
        saved = attribute(SAVED_SEAMS, "BOOLEAN", -400, 0)
        seams = store(geometry, "uv_seam", saved, 110)
        remove = node("GeometryNodeRemoveAttribute", "Remove temporary seam backup", 365, 340)
        group.links.new(seams, remove.inputs["Geometry"])
        remove.inputs["Name"].default_value = SAVED_SEAMS
        group.links.new(remove.outputs["Geometry"], output.inputs["Geometry"])
        return

    seams = attribute("uv_seam", "BOOLEAN", -570, -465)
    roles = attribute("masonry_face_role", "INT", -1020, 0)
    front = compare("EQUAL", "Front face", roles, FACE_ROLES["front"], -810, 0)
    # Convert on the face domain explicitly before averaging across each edge.
    face_value = node("GeometryNodeFieldOnDomain", "Front-face membership", -590, 0,
                      domain="FACE", data_type="FLOAT")
    group.links.new(front, face_value.inputs["Value"])
    only_front = compare("GREATER_THAN", "Both incident faces are fronts",
                         face_value.outputs["Value"], .999, -365, 0, kind="FLOAT")
    neighbors = node("GeometryNodeInputMeshEdgeNeighbors", "Incident faces", -810, -255)
    manifold = compare("EQUAL", "Interior edge", neighbors.outputs["Face Count"], 2, -590, -255)
    allowed = logic("AND", "Dissolve candidates", only_front, manifold, -115, 0)
    protected = logic("NOT", "Protect rear, sides, backing, and rim", allowed, None, 105, 0)
    fence = logic("OR", "Keep existing UV seams", seams, protected, 340, 0)
    original = store(geometry, SAVED_SEAMS, seams, -135)
    group.links.new(store(original, "uv_seam", fence, 540), output.inputs["Geometry"])


def coarsen_modifiers(obj):
    return tuple(modifier for modifier in obj.modifiers
                 if (modifier.type == "DECIMATE" and modifier.name.startswith(NAME))
                 or (modifier.type == "NODES" and modifier.node_group
                     and modifier.node_group.get(MARKER)))


class MESH_OT_masonry_front_coarsening(bpy.types.Operator):
    """Add or remove an adjustable planar dissolve for finished masonry fronts."""

    bl_idname = "mesh.masonry_front_coarsening"
    bl_label = "Front Coarsening"
    bl_options = {"REGISTER", "UNDO"}

    remove: bpy.props.BoolProperty(name="Remove", options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        obj = masonry_object(context)
        return (context.mode == "OBJECT" and obj is not None and obj.library is None
                and obj.get("masonry_output") == "LIVE")

    def execute(self, context):
        obj = masonry_object(context)
        existing = coarsen_modifiers(obj)
        if self.remove:
            for modifier in existing:
                obj.modifiers.remove(modifier)
        elif not existing:
            protect, restore = fence_group(False), fence_group(True)
            obj.modifiers.new(protect.name, "NODES").node_group = protect
            dissolve = obj.modifiers.new(NAME, "DECIMATE")
            dissolve.decimate_type = "DISSOLVE"
            dissolve.angle_limit = math.radians(2)
            dissolve.delimit = {"SEAM", "MATERIAL", "UV"}
            dissolve.use_dissolve_boundaries = False
            obj.modifiers.new(restore.name, "NODES").node_group = restore
        return {"FINISHED"}
