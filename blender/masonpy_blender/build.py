"""Generate and index labelled masonry without importing Blender APIs."""

from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
import json
from masonpy.records import WallRecord
import math
import struct

from masonpy import Wall, WallGeometry, shape_wall
from masonpy.configuration import configuration
from masonpy.generators.catalog import get_generator_definition

FACE_ROLES = {"front": 1, "back": 2, "side": 3, "bevel": 4, "core": 5}
FRONT_RIM = "masonpy_front_rim"
RIM_POSITION = "masonpy_rim_position"
RIM_SCALE = "masonpy_rim_scale"
GROUP_NAMES = {
    "front": "Front",
    "back": "Back",
    "side": "Sides",
    "bevel": "Bevel",
    "core": "Core",
}


@dataclass
class IndexedMesh:
    """Connected triangles per stone, with disjoint IDs and semantic selections."""

    vertices: list = field(default_factory=list)
    faces: list = field(default_factory=list)
    stone_ids: list = field(default_factory=list)
    roles: list = field(default_factory=list)
    snecks: list = field(default_factory=list)
    groups: dict = field(default_factory=dict)
    offsets: list = field(default_factory=list)
    point_ids: list = field(default_factory=list)
    parts: list = field(default_factory=list)
    front_rim: set = field(default_factory=set)
    source_uvs: list = field(default_factory=list)
    texture_period: float = 0

    def live_stone(self, first_vertex, stone_id, vectors):
        """Attach projection data to one editable stone sheet."""
        count = len(vectors)
        self.offsets.extend(vectors)
        self.point_ids.extend([stone_id] * count)
        # Parts: front 0, back 1, solid backing 2, tube backing 3.
        self.parts.extend([0] * count)
        # The live modifier fills these groups on evaluated geometry only.
        self.groups.setdefault("Back", set())
        self.groups.setdefault("Sides", set())
        self.groups.setdefault("Extruded Stones", set()).update(
            range(first_vertex, first_vertex + count)
        )

    def live_backing(self, geometry, scale):
        """Provide backing connectivity and the inner rim's unit thickness vectors."""
        radius = geometry.inradius
        for kind, part in (("solid", 2), ("tube", 3)):
            first = len(self.vertices)
            surface = geometry.primitive_mesh(kind, radius / 2)
            self.append(surface.to_dict(include_roles=True, include_polygons=True), -1, scale, closed=True)
            self.source_uvs.extend([(0, 0)] * (len(self.vertices) - first))
            # Outer and inner rims lie at relative section scales 1 and 1/2.
            inner = set()
            if kind == "tube":
                inner = {
                    blender_point((x / 2, height, z / 2), scale)
                    for x, z in geometry.section
                    for height in (0, geometry.wall.height)
                }
            for index in range(first, len(self.vertices)):
                x, y, z = self.vertices[index]
                if (x, y, z) in inner:
                    # Start both rims on the outer profile. Nodes move the inner rim.
                    self.vertices[index] = (2 * x, 2 * y, z)
                    self.offsets.append((-2 * x / radius, -2 * y / radius, 0))
                else:
                    self.offsets.append((0, 0, 0))
                self.parts.append(part)
                self.point_ids.append(-1)


    def append(self, surface, stone_id, scale, *, closed, sneck=False):
        """Weld only this island at float32 host precision; validate its edge incidence."""
        raw = surface["vertices"]
        if not raw:
            return []
        extent = max(max(p[i] for p in raw) - min(p[i] for p in raw) for i in range(3))
        tolerance = max(extent * 1e-9, 1e-12)
        canonical, indices, seen = {}, [], {}
        for point in raw:
            if not all(math.isfinite(value) for value in point):
                raise ValueError(f"Stone {stone_id}: non-finite vertex")
            key = tuple(round(v / tolerance) for v in point)
            if key not in canonical:
                canonical[key] = blender_point(point, scale)
            converted = canonical[key]
            if converted not in seen:
                seen[converted] = len(self.vertices)
                self.vertices.append(converted)
            indices.append(seen[converted])
        edges = Counter()
        first = len(self.faces)
        for triangle, role in zip(
            surface.get("faces", surface["triangles"]),
            surface.get("polygon_roles", surface["face_roles"]), strict=True
        ):
            face = tuple(indices[i] for i in triangle)
            distinct = len(set(face))
            if distinct != len(face):
                # A short boundary edge can collapse when converted to float32.
                # Remove the zero-length step, including across the closing edge.
                face = tuple(point for i, point in enumerate(face) if point != face[i - 1])
            if distinct < 3:
                continue
            if distinct != len(face):
                raise ValueError(f"Stone {stone_id}: face boundary pinches at Blender precision")
            # Polygon boundary samples may be collinear; use the whole face area.
            points = [self.vertices[i] for i in face]
            normal = [sum((a[(j+1)%3]-b[(j+1)%3]) * (a[(j+2)%3]+b[(j+2)%3])
                          for a, b in zip(points, points[1:]+points[:1])) for j in range(3)]
            if sum(n * n for n in normal) == 0:
                raise ValueError(
                    f"Stone {stone_id}: face collapses at Blender precision"
                )
            for p, q in zip(face, face[1:] + face[:1]):
                edges[p, q] += 1
            self.faces.append(face)
            self.stone_ids.append(stone_id)
            self.roles.append(FACE_ROLES[role])
            self.snecks.append(bool(sneck))
            self.groups.setdefault(GROUP_NAMES[role], set()).update(face)
            self.groups.setdefault(
                f"Stone {stone_id:05d}" if stone_id >= 0 else "Core", set()
            ).update(face)
        if len(self.faces) == first:
            raise ValueError(f"Stone {stone_id}: empty mesh after precision conversion")
        for (p, q), count in edges.items():
            if count != 1 or (closed and edges[q, p] != 1):
                raise ValueError(
                    f"Stone {stone_id}: disconnected or inconsistently oriented shell at Blender precision"
                )
        # A surface may have boundary edges, but never more than two incident faces.
        self.groups.setdefault("Masonry" if stone_id >= 0 else "Core", set()).update(
            seen.values()
        )
        return [(a, b) for a, b in edges if not edges[b, a]]

    def mark_corners(self, boundary, *, full_ring):
        """Select distinct turns before column mapping can introduce apparent corners."""
        corners = self.groups.setdefault("Corners", set())
        previous = {b: a for a, b in boundary}
        for b, c in boundary:
            a = previous.get(b)
            if a is None:
                continue
            x, y = self.source_uvs[b]
            ax, ay = self.source_uvs[a][0] - x, self.source_uvs[a][1] - y
            cx, cy = self.source_uvs[c][0] - x, self.source_uvs[c][1] - y
            if full_ring:
                ax = math.remainder(ax, self.texture_period)
                cx = math.remainder(cx, self.texture_period)
            # Select turns of at least 45 degrees, skipping collinear grid points.
            length_product = math.hypot(ax, ay) * math.hypot(cx, cy)
            if length_product and ax * cx + ay * cy >= -length_product / math.sqrt(2):
                corners.add(b)


def blender_point(point, scale):
    x, y, z = point
    return struct.unpack("<3f", struct.pack("<3f", x * scale, -z * scale, y * scale))


class TextureProjection(WallGeometry):
    """Retain source layout coordinates before projection, extrusion and float32 conversion."""

    def __init__(self, *args, unit_scale, **kwargs):
        super().__init__(*args, **kwargs)
        self.unit_scale = unit_scale
        self.vectors = {}
        self.coordinates = {}

    def point(self, x, y, offset=0):
        point = super().point(x, y, offset)
        self.coordinates[blender_point(point, self.unit_scale)] = (x, y)
        if not offset:
            outer = super().point(x, y, 1)
            vector = tuple(b - a for a, b in zip(point, outer))
            self.vectors[blender_point(point, self.unit_scale)] = blender_point(
                vector, self.unit_scale
            )
        return point


def layout_key(recipe):
    return json.dumps({k: recipe[k] for k in ("generator", "width", "height", "parameters")}, sort_keys=True)


@lru_cache(maxsize=4)
def generate_layout(key):
    """Retain plain snapshots across Add/F9 redo; never cache Blender datablocks."""
    recipe = json.loads(key)
    wall = Wall(recipe["width"], recipe["height"])
    generator, _ = get_generator_definition(recipe["generator"]).create(recipe["parameters"])
    generator.generate(wall)
    return json.dumps(wall.to_dict(), sort_keys=True)


@lru_cache(maxsize=1)
def styled_layout(key, layout_json, shape_json):
    """Reuse the applied 2D surface for projection/output-only changes."""
    recipe = json.loads(key)
    wall = WallRecord.from_dict(dict(wall=json.loads(layout_json), generator=dict(
        id=recipe["generator"], parameters=recipe["parameters"]))).hydrate()["wall"]
    return wall, shape_wall(wall, **json.loads(shape_json))


def build_masonry(recipe, *, output="SOLID", use_shape=True, unit_scale=0.1, saved_layout=None, force_layout=False):
    """Build a complete recipe off-scene; construction failures leave scene state untouched."""
    recipe = configuration(recipe)
    if output not in {"SURFACE", "SOLID", "LIVE"}:
        raise ValueError("Unknown masonry output")
    if not math.isfinite(unit_scale) or unit_scale <= 0:
        raise ValueError("Grid unit scale must be finite and positive")
    key = layout_key(recipe)
    if force_layout:
        generate_layout.cache_clear()
    if saved_layout and saved_layout.get("version") != 1:
        raise ValueError("Unsupported saved layout version")
    if saved_layout and saved_layout.get("key") == key and not force_layout:
        layout = saved_layout["wall"]
    else:
        layout = json.loads(generate_layout(key))
    shape_settings = dict(recipe["shape"]) if use_shape else dict(surface_spacing=recipe["shape"]["surface_spacing"])
    if output != "SOLID":
        shape_settings["corner_softening"] = 0
    wall, source = styled_layout(key, json.dumps(layout, sort_keys=True), json.dumps(shape_settings, sort_keys=True))
    settings = dict(recipe["build"])
    primitive = settings.pop("primitive")
    thickness = settings.pop("tube_thickness")
    live = output == "LIVE"
    if output != "SOLID":
        settings.update(depth=0, depth_variation=0, bevel=0)
        primitive = "none"
    projection = TextureProjection(source, unit_scale=unit_scale, **settings)
    geometry = projection.to_dict(
        primitive=primitive,
        tube_thickness=thickness,
        include_roles=True,
        include_polygons=True,
    )
    stones, core = IndexedMesh(), IndexedMesh()
    stones.texture_period = wall.width if projection.mode == "projected" else 0
    sources = {s.id: s for s in wall.stones}
    for surface in geometry["stones"]:
        stone_id = surface["id"]
        first_vertex = len(stones.vertices)
        boundary = stones.append(
            surface,
            stone_id,
            unit_scale,
            closed=settings["depth"] > 0,
            sneck=sources[stone_id].traits.get("is_sneck", False),
        )
        stone = sources[stone_id]
        center = stone.x + stone.width / 2
        for vertex in stones.vertices[first_vertex:]:
            x, y = projection.coordinates[vertex]
            # Keep a wrap-crossing stone in one unwrapped texture island.
            if projection.mode == "projected":
                x += round((center - x) / wall.width) * wall.width
            stones.source_uvs.append((x, y))
        if output != "SOLID":
            stones.mark_corners(
                boundary, full_ring=bool(stones.texture_period and stone.width == wall.width)
            )
        if live:
            vectors = [projection.vectors[v] for v in stones.vertices[first_vertex:]]
            stones.live_stone(first_vertex, stone_id, vectors)
            stones.front_rim.update(tuple(sorted(edge)) for edge in boundary)
    if live and projection.mode == "projected" and recipe["build"]["primitive"] != "none":
        stones.live_backing(projection, unit_scale)
    core.append(geometry["primitive"], -1, unit_scale, closed=True)
    return (
        recipe,
        stones,
        core,
        {
            "layout": dict(version=1, key=key, wall=layout),
            "stone_count": len(wall.stones),
            "shape": source.statistics.to_dict() if use_shape else None,
            "geometry": geometry.get("statistics"),
            **({"core_inradius": projection.inradius if projection.mode == "projected" else 0}
               if live else {}),
        },
    )
