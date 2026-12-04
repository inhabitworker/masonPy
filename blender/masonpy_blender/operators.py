"""Undoable Add Masonry and explicit regeneration without modifier management."""

import bpy
from bpy_extras.object_utils import AddObjectHelper, add_object_align_init

from .build import build_masonry
from .cage import cage_group, ensure_cage
from .mesh import apply_result
from .properties import masonry_object, option_properties, recipe_from
from .ui import draw_options
from .sampling import SETTING_NAMES, update_sampling
import json


def prepare(options, *, force_layout=False):
    """Generate and validate all islands before any scene datablocks are replaced."""
    return build_masonry(
        recipe_from(options),
        output=options.output,
        use_shape=options.use_shape,
        unit_scale=options.unit_scale,
        saved_layout=json.loads(getattr(options, "saved_layout", "") or "null"),
        force_layout=force_layout,
    )


class MESH_OT_add_masonry(bpy.types.Operator, AddObjectHelper):
    """Add labelled masonry at the cursor with an editable, saved generation recipe."""

    bl_idname = "mesh.add_masonry"
    bl_label = "Add Masonry"
    bl_options = {"REGISTER", "UNDO", "PRESET"}

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT" and context.scene.library is None

    def draw(self, context):
        draw_options(self.layout, self)
        if self.output in {"LIVE", "SURFACE"}:
            self.layout.prop(self, "add_deform_cage")
        self.layout.prop(self, "align")
        self.layout.prop(self, "location")
        self.layout.prop(self, "rotation")

    def execute(self, context):
        try:
            result = prepare(self)
            cage = cage_group() if self.add_deform_cage and self.output != "SOLID" else None
            obj = apply_result(
                context, self, result, matrix=add_object_align_init(context, self)
            )
            if cage is not None:
                ensure_cage(context, obj, cage)
        except (ValueError, TypeError, RuntimeError, OverflowError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        for selected in context.selected_objects:
            selected.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active = obj
        self.report({"INFO"}, f"Added {result[3]['stone_count']} masonry stones")
        return {"FINISHED"}


MESH_OT_add_masonry.__annotations__ = {
    **option_properties(),
    "add_deform_cage": bpy.props.BoolProperty(
        name="Add Deform Cage",
        description="Create a parented box that deforms the masonry before extrusion",
        default=False,
    ),
}


class MESH_OT_update_masonry_sampling(bpy.types.Operator):
    """Update UV sampling without regenerating masonry or replacing mesh edits."""

    bl_idname = "mesh.update_masonry_sampling"
    bl_label = "Apply Masonry Texture Mapping"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        obj = masonry_object(context)
        return context.mode == "OBJECT" and obj is not None and obj.library is None

    def execute(self, context):
        obj = masonry_object(context)
        try:
            update_sampling(obj.data, obj.masonry)
        except ValueError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        applied = json.loads(obj.masonry.applied_recipe)
        applied["texture"] = {name: getattr(obj.masonry, name) for name in SETTING_NAMES}
        obj.masonry.applied_recipe = json.dumps(applied, sort_keys=True)
        obj.update_tag()
        return {"FINISHED"}


class MESH_OT_regenerate_masonry(bpy.types.Operator):
    """Replace generated mesh and groups using saved settings; retain object placement."""

    bl_idname = "mesh.regenerate_masonry"
    bl_label = "Update Masonry"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        obj = masonry_object(context)
        return context.mode == "OBJECT" and obj is not None and obj.library is None

    force_layout: bpy.props.BoolProperty(name="Regenerate Layout", default=False)

    def execute(self, context):
        obj = masonry_object(context)
        try:
            result = prepare(obj.masonry, force_layout=self.force_layout)
            apply_result(context, obj.masonry, result, obj=obj)
        except (ValueError, TypeError, RuntimeError, OverflowError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        self.report({"INFO"}, f"Rebuilt {result[3]['stone_count']} masonry stones")
        return {"FINISHED"}
