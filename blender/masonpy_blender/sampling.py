"""UV sampling for existing generated geometry; independent of stone tessellation."""

import hashlib
import math
import random

SOURCE = "MasonPy Source"
CONTINUOUS = "MasonPy Continuous"
STONES = "MasonPy Stones"
ACTIVE = "MasonPy Texture"
SETTING_NAMES = ("texture_mode", "texture_size", "texture_seed", "texture_rotation")


def write_source_uv(mesh, indexed):
    if not indexed.source_uvs:
        return
    layer = mesh.uv_layers.new(name=SOURCE)
    values = []
    for polygon in mesh.polygons:
        anchor = indexed.source_uvs[polygon.vertices[0]][0]
        for index in polygon.loop_indices:
            u, v = indexed.source_uvs[mesh.loops[index].vertex_index]
            if indexed.texture_period:
                u += round((anchor - u) / indexed.texture_period) * indexed.texture_period
            values.extend((u, v))
    layer.data.foreach_set("uv", values)


def update_sampling(mesh, options):
    """Keep both sampling alternatives available to named UV nodes and modifiers."""
    source = mesh.uv_layers.get(SOURCE)
    if source is None:
        raise ValueError("Rebuild Masonry once to generate source texture coordinates")
    size = options.texture_size
    if not math.isfinite(size) or size <= 0:
        raise ValueError("Texture size must be finite and positive")
    ids = mesh.attributes["masonry_stone_id"]
    continuous, stones, transforms = [], [], {}
    for polygon in mesh.polygons:
        stone_id = ids.data[polygon.index].value
        if stone_id not in transforms:
            seed = hashlib.sha256(f"{options.texture_seed}:{stone_id}".encode()).digest()
            rng = random.Random(seed)
            angle = rng.random() * math.tau if options.texture_rotation else 0
            transforms[stone_id] = (math.cos(angle), math.sin(angle), rng.random(), rng.random())
        cosine, sine, dx, dy = transforms[stone_id]
        for index in polygon.loop_indices:
            u, v = (c / size for c in source.data[index].uv)
            continuous.extend((u, v))
            stones.extend((cosine * u - sine * v + dx, sine * u + cosine * v + dy)
                          if stone_id >= 0 else (u, v))
    active = continuous if options.texture_mode == "CONTINUOUS" else stones
    for name, values in ((CONTINUOUS, continuous), (STONES, stones), (ACTIVE, active)):
        layer = mesh.uv_layers.get(name)
        if layer is None:
            layer = mesh.uv_layers.new(name=name)
        layer.data.foreach_set("uv", values)
    mesh.uv_layers.active_index = list(mesh.uv_layers.keys()).index(ACTIVE)
    mesh.uv_layers[ACTIVE].active_render = True
    spacing = mesh.attributes.get("masonpy_texture_size") or mesh.attributes.new("masonpy_texture_size", "FLOAT", "POINT")
    spacing.data.foreach_set("value", [size] * len(mesh.vertices))
    mesh.update()
