# MasonPy Blender extension

**Add → Mesh → Masonry** generates a wall directly in the scene, with saved
settings and explicit regeneration. Live masonry adds a Geometry Nodes modifier. The extension
package is GPL-3.0-or-later.

## Install and use

Build the ZIP as described below, then use Blender Preferences → Get Extensions
→ menu → Install from Disk and select `dist/blender/masonpy_blender-0.4.0.zip`.
Enable **MasonPy Masonry**. The package targets **Blender 5.1–5.3 on macOS Apple Silicon**, including its Python 3.13 Pyclipper wheel; other platforms/Python
versions need matching wheels and testing before being advertised as supported.

1. In Object Mode choose Add → Mesh → Masonry (or search for Add Masonry).
2. Adjust the new object through Adjust Last Operation / F9.
3. Later, select the masonry or its backing and open the viewport sidebar's
   **Masonry** tab. Edit the saved settings and choose **Update Masonry**.

The width, height, generator catalogue, Shape settings and 3D settings use the
same defaults as the browser workbench: running bond, 104 × 60, mortar 0.2,
projected mapping, roundness 0.25 and depth 0.25. Blender defaults backing to
**None**. Grid unit defaults
to 0.1 Blender units; with metric scene scale 1 this gives 0.1 metres per unit.
Object placement starts at the 3D cursor and follows Blender's Add alignment
controls. Mesh coordinates are converted from core Y-up to Blender Z-up by a
rotation, preserving winding.

**Resolution** (default 1 sample per grid unit) creates shared-core 2D surface cells
before projection. Distortion warps their interiors using the existing shared
boundary movement; mortar and softening trim perimeter cells. Density is based
on physical spacing, so large and small stones have comparable detail. Interior
cells remain editable quads; clipped edges can have triangles or n-gons. Column
roundness maps the existing cells rather than adding dense corner strips. Higher
resolution improves curvature and relief sampling; resolution 0 selects legacy meshing.
The existing baked front chamfer retains its specialized meshing path.

The live modifier exposes **Level**, a Simple subdivision level defaulting to **0**.
It refines stones before their depth offsets, leaving backing coarse. No
Catmull–Clark option is exposed.

New default objects contain only stones, including in their underlying editable
mesh: there are no dormant core templates when Backing is None in the Masonry
panel. To add a live backing, choose Solid or Tube there and Update Masonry; its
live modifier controls then become available. With backing enabled, choosing None
in the modifier temporarily hides its templates; disabling backing in the Masonry
panel and updating removes them from the base mesh.

Updates retain a saved, versioned logical layout unless dimensions, pattern
or generator parameters change. **Regenerate Layout** explicitly reruns generation.
Add/F9 also reuses recent plain layout snapshots, and mapping-only updates reuse
the most recent styled surface. These caches contain no Blender datablocks.
Actual placements (including IDs, traits and wrapping) persist with each object,
so later styling does not depend on replaying the generator after reopening.
Updates still replace generated mesh edits and vertex weights.

**Live masonry** is the default. MasonPy generates the pattern, applies Shape
styling, projects the contours and prepares closed-shell connectivity. The
**MasonPy · Live Masonry** modifier positions the stone fronts, applies seeded
per-stone depth variation and controls the backing. With backing enabled, open the Modifiers tab for
**Stone Depth**, **Depth Variation**, **Detail Seed**, **Backing** and **Core
Thickness**. Distances use MasonPy grid units. The backing menu offers None,
Solid and Tube for columns. The tube thickness is capped just below the
projected section's inradius. The evaluated backing remains a separate island
within the same mesh. Live modifier edits survive a pattern rebuild. Changing
a corresponding draft setting in the Masonry panel and rebuilding replaces that
modifier value.

**2D surfaces** emits mapped stone fronts. **Baked extruded stones** produces
closed stone shells, supports the existing front chamfer, and creates an
optional separate backing object. Both live and baked geometry support flat and
column mapping. **Apply Shape styling** enables the shared mortar, distortion
and corner softening pass. Turn it off to use the original rectangular contours.

Recipes, applied settings and unapplied drafts survive saving/reopening a
`.blend`. The mesh remains ordinary Blender geometry even without the extension.
Rebuild preserves the object, placement, material slots and modifier stack, but
replaces its generated mesh, vertex weights and any direct mesh edits/shape keys.
It does not preserve topology-dependent modifier bindings. Rebuild is explicit;
loading a file or editing a field does not trigger generation. Undo/redo applies
normally. Invalid generation/geometry leaves the previous applied result intact;
partial failed construction is not silently inserted.

## Scene structure and labels

Each addition creates a **Masonry** collection containing one masonry mesh.
Baked output can also create a separate **Masonry · Core** mesh parented to it. Stones are
separate connected islands in the masonry mesh, not individual objects. Touching
stones retain separate vertices. Copied roots rebuild independently of their
original backing object.

| Selection / attribute | Meaning |
| --- | --- |
| `Stone 00000`, etc. vertex groups | Logical stone ID |
| `Masonry` vertex group | All stone vertices |
| `Extruded Stones` vertex group | Stone vertices in live output |
| `Front`, `Back`, `Sides`, `Bevel` vertex groups | Vertices incident to those face roles |
| `Core` vertex group on the backing | All backing vertices |
| `masonry_stone_id` face integer | Logical stone ID; -1 on the core |
| `masonry_face_role` face integer | Front 1, back 2, side 3, bevel 4, core 5 |
| `masonry_is_sneck` face boolean | Source stone's sneck classification |

Role groups intentionally overlap at shared boundaries. Face attributes identify
roles precisely, including on mapped and chamfered stones. The mesh's
`masonry_role_labels` custom property records the integer legend. The root's
`masonry_config`, `masonry_diagnostics`, and `masonry_stone_count` custom properties
retain the applied shared recipe, treatment reductions/fallbacks, and count.
These are triangle meshes, not subdivision-ready quad topology.

## Texture sampling

The **Texture mapping** panel provides **Continuous** sampling across the wall or
**Per stone** sampling with independent seeded offsets and optional random rotation.
**Texture size** is the number of grid units per texture repeat in both axes;
larger values produce larger features. Stones keep a consistent texture scale,
rather than stretching an entire image to fit each differently sized stone.
Use a repeating/seamless image; coordinates deliberately extend outside 0–1.

Choose **Apply Texture Mapping** to update sampling without generating the pattern
again or replacing mesh edits. The settings persist in the blend file and are
also applied on Rebuild. Older masonry needs one rebuild to acquire source UVs.
The maps are:

| UV map | Purpose |
| --- | --- |
| `MasonPy Texture` | Selected sampling mode; active and render UV map |
| `MasonPy Continuous` | Continuous source layout, scaled by Texture size |
| `MasonPy Stones` | Seeded offsets and optional rotations per logical stone |
| `MasonPy Source` | Original grid coordinates, retained for resampling |

For a Displace modifier, select your texture, set Coordinates to **UV**, and choose
`MasonPy Texture`. For a material, use a UV Map node with that name. Both alternative
maps remain available simultaneously for mixing effects. On a wrapped wall the
continuous map has a periodic seam; use an integer number of seamless image repeats
around the perimeter to match there. Per-stone sampling follows logical stone IDs
across wrap cuts. A full-circumference stone requires a UV seam of its own.

These are front-oriented sampling maps, not packed UV atlases or a full side/back
unwrap. Side faces inherit front coordinates through thickness. Live backing uses
neutral UVs; limit displacement to the **Front** vertex group to leave it and stone
backs fixed. No displacement modifier, image, subdivision or dense relief geometry
is added automatically. Fine physical relief still requires additional vertices;
use suitable subdivision before Displace. Front boundary normals on closed stones
can have sideways components, so UV sampling alone does not enforce front-only
displacement direction. Geometry Nodes front-direction displacement is separate work.

## Surface relief

Select a live wall and choose **Add Relief** in the **Masonry** sidebar. Existing
walls need **Update Masonry** once to add the relief attributes. The optional
**MasonPy · Relief** modifier runs immediately after Live Masonry, so it samples
the surface at the chosen subdivision level.

**Procedural** combines broad and grain noise. Size is in wall grid units and
the two Amount controls set their relative contributions. **Image** uses a
grayscale height image selected in the modifier. Set its color space to
**Non-Color**. **Continuous** uses the shared wall mapping and **Per Stone**
uses the seeded offsets and optional rotation from Texture Mapping. On wrapped
walls, image continuity across the seam requires a repeating image with a whole
number of repeats around the perimeter. Continuous procedural noise wraps around the column seam.

**Front Direction** follows the undeformed profile, while **Vertex Normals**
uses the incoming mesh normals. Both move only the stone fronts. **Strength**
is in object units, **Midlevel** is the neutral height, and **Inward Only** clips
positive offsets to zero. For shading, read the point attribute
`masonpy_relief_height` in the material to access the sampled height.

## Build and test

No packages are downloaded or installed at extension startup. The ZIP bundles
the MasonPy wheel built from this checkout and an unmodified Pyclipper wheel.
Use Python 3.10 or newer with pip and prepare the build environment, then acquire
the dependency once:

```sh
python3 -m pip install 'setuptools>=68' wheel
python3 -m pip download --only-binary=:all: --no-deps \
  --platform macosx_11_0_arm64 --python-version 313 --implementation cp --abi cp313 \
  --dest /tmp/masonpy-blender-deps pyclipper==1.4.0
```

From the project root:

```sh
python3 tools/build_blender_extension.py \
  --pyclipper-wheel /tmp/masonpy-blender-deps/pyclipper-1.4.0-cp313-cp313-macosx_10_13_universal2.whl
python3 tools/test_blender_extension.py
```

Both tools accept `--blender /absolute/path/to/Blender`. Building uses the existing
setuptools/wheel development environment and Blender's extension validate/build
commands. The test tool creates and verifies a temporary Blender profile before
saving any preferences, installs the ZIP there, and tests actual Blender mesh
connectivity, labels, defaults, styling, regeneration, failure isolation,
backing ownership, undo/redo and saved settings. It does not install into the
normal Blender profile.

For development, `build/blender/masonpy_blender/` is the prepared extension root,
including its wheels. A dedicated Blender local repository may link to this
staging folder. Keep editing `blender/masonpy_blender/` and `src/masonpy/`, rebuild
to refresh staging, then restart Blender after core/wheel changes. Reload Scripts
supports adapter module reloading. Source alone has no bundled wheels; installing
it directly does not establish a self-contained development setup.

## Boundaries

- `src/masonpy/configuration.py` owns shared defaults and recipe validation.
- `generators/` and `processing/` own logical generation and derived contours.
- `geometry/` owns projection, extrusion, semantic face roles and shell checks;
  `include_roles=True` opts into metadata without changing browser/export payloads.
- `blender/masonpy_blender/build.py` prepares independent indexed stone islands
  at Blender float32 precision, preserving labels and checking edge incidence.
- The other adapter modules own Blender meshes, properties, operators and UI.
  They do not import browser sessions or start a server.

Pyclipper remains the clipping/offset backend. Live depth/backing uses Geometry
Nodes; no cage, shrinkwrap or arbitrary target fitting is introduced. User modifiers
can consume the saved stone IDs, face groups and texture maps.

The Resolution control is the reciprocal of stored `surface_spacing`; existing
recipes keep their original density. Wireframe toggles in the web Shape and 3D
views show the surface cell boundaries without regenerating geometry.
