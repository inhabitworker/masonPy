"""Add operator controls and persistent selected-object settings."""

import bpy
from masonpy.generators.catalog import get_generator_definition

from .build import RIM_POSITION
from .cage import cage_modifier, owned_cage
from .coarsen import coarsen_modifiers
from .properties import masonry_object, snapshot
from .relief import GROUP_VERSION as RELIEF_VERSION, relief_modifier


def draw_options(layout, options):
    """Use the same core-backed fields in the redo region and the object panel."""
    layout.use_property_split = True
    layout.use_property_decorate = False
    layout.prop(options, "generator")
    layout.prop(options, "width")
    layout.prop(options, "height")
    layout.prop(options, "unit_scale")
    row = layout.row(align=True)
    row.prop_enum(options, "output", "LIVE")
    row.prop_enum(options, "output", "SURFACE")
    if options.output == "SOLID":
        layout.label(text="Saved baked geometry")
    definition = get_generator_definition(options.generator)
    box = layout.box()
    box.label(text="Wall pattern")
    for parameter in definition.parameters:
        if not parameter.advanced or options.show_advanced:
            box.prop(options, "gen_" + parameter.id)
    box = layout.box()
    box.prop(options, "surface_resolution")
    box.prop(options, "use_shape")
    column = box.column()
    column.enabled = options.use_shape
    for name in ("joint_width", "distortion"):
        column.prop(options, name)
    if options.show_advanced:
        column.prop(options, "shape_seed")
        column.prop(options, "variation_scale")
    box = layout.box()
    box.label(text="Mapping")
    box.prop(options, "mode")
    column = box.column()
    column.enabled = options.mode == "projected"
    column.prop(options, "roundness")
    if options.surface_spacing == 0:
        column.prop(options, "resolution")
    box = layout.box()
    box.label(text="Texture mapping")
    box.prop(options, "texture_mode")
    box.prop(options, "texture_size")
    column = box.column()
    column.enabled = options.texture_mode == "STONE"
    column.prop(options, "texture_seed")
    column.prop(options, "texture_rotation")
    if getattr(options, "is_masonry", False):
        box.operator("mesh.update_masonry_sampling", text="Apply Texture Mapping")
    if options.output == "LIVE":
        box = layout.box()
        box.prop(options, "subdivision_level")
        if options.mode == "projected":
            box.prop(options, "primitive")
    layout.prop(options, "show_advanced")


class VIEW3D_PT_masonry(bpy.types.Panel):
    """Keep object recipes available after the Add operator's redo panel disappears."""

    bl_label = "Masonry"
    bl_idname = "VIEW3D_PT_masonry"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Masonry"

    def draw(self, context):
        layout = self.layout
        obj = masonry_object(context)
        if obj is None:
            layout.operator("mesh.add_masonry", icon="MESH_CUBE")
            layout.label(text="Select masonry to edit its recipe")
            return
        options = obj.masonry
        column = layout.column()
        column.enabled = context.mode == "OBJECT" and obj.library is None
        column.label(text=f"{obj.name}: {obj.get('masonry_stone_count', 0)} stones")
        draw_options(column, options)
        dirty = snapshot(options) != options.applied_recipe
        column.label(
            text="Settings changed — update to apply"
            if dirty
            else "Generated geometry is current",
            icon="INFO",
        )
        column.operator("mesh.regenerate_masonry", icon="FILE_REFRESH")
        if obj.get("masonry_output") in {"LIVE", "SURFACE"}:
            has_cage = owned_cage(obj) is not None and cage_modifier(obj) is not None
            column.operator("mesh.masonry_cage", icon="MESH_CUBE",
                            text="Select Deform Cage" if has_cage else "Add Deform Cage")
        if obj.get("masonry_output") == "LIVE":
            finish = column.box()
            finish.label(text="Front Finish")
            relief = relief_modifier(obj)
            if RIM_POSITION not in obj.data.attributes:
                finish.label(text="Update Masonry for new relief controls", icon="INFO")
            elif relief is None:
                row = finish.row(align=True)
                row.operator("mesh.add_masonry_relief").quarry_face = False
                row.operator("mesh.add_masonry_relief", text="Add Quarry Face").quarry_face = True
            elif relief.node_group.get("masonpy_relief") < RELIEF_VERSION:
                finish.operator("mesh.add_masonry_relief", text="Update Relief Controls")
            coarsening = coarsen_modifiers(obj)
            if coarsening:
                dissolve = next((m for m in coarsening if m.type == "DECIMATE"), None)
                if dissolve is not None:
                    finish.prop(dissolve, "angle_limit", text="Front Coarsening Angle")
                finish.operator("mesh.masonry_front_coarsening", text="Remove Front Coarsening").remove = True
            else:
                finish.operator("mesh.masonry_front_coarsening", text="Add Front Coarsening").remove = False
        column.operator("mesh.regenerate_masonry", text="Regenerate Layout").force_layout = True
        column.label(text="Updates retain layout; replace mesh edits and weights", icon="INFO")
