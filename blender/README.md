# MasonPy for Blender

MasonPy creates labelled masonry that can be edited with Blender modifiers. The
extension ZIP targets Blender **5.1–5.3** on **macOS Apple Silicon**. Build the ZIP
below, then use **Preferences → Get Extensions → Install from Disk** and
choose `dist/blender/masonpy_blender-0.4.4.zip`.

## Generate and edit

1. In Object Mode, choose **Add → Mesh → Masonry**. Use F9 to change the pattern,
   dimensions, grid unit, mapping, and surface resolution.
2. Choose **Live masonry** for editable stone sheets with a Geometry Nodes
   modifier for depth, variation, and optional column backing. Choose
   **2D surfaces** for sheets you can thicken yourself.
3. Later, select the masonry and open the viewport sidebar's **Masonry** tab.
   **Update Masonry** applies the recipe while reusing the saved layout when
   dimensions and pattern settings are the same. **Regenerate Layout** runs
   generation again.

**Grid unit** sets the physical size of one layout unit. **Resolution** sets the
number of initial samples per grid unit. Zero selects legacy meshing.
**Level** adds Simple subdivision before Live Masonry builds the shells.
It increases the density of both caps and doubles rim segments per level.
Positive **Stone Depth** makes individual closed shells. Zero leaves sheets.

Recipes, pending edits, and modifier settings persist in the blend file.
Updating keeps the object, placement, material slots, and modifier stack.
It replaces generated geometry, vertex weights, and direct mesh edits.
Rebind any user modifier that depends on the previous vertex topology.

## Deform, finish, and simplify

**Add Deform Cage** is available in F9 and the Masonry sidebar. Edit the eight
corners of the parented wire box in Edit Mode. The cage runs before extrusion.
Turn on **Stagger Stones** to move each stone as a unit and keep its orientation.
**Scale Stones** defaults on in staggered mode. Turn it off to keep each stone's
original size. The backing continues to deform smoothly. An update keeps the
edited cage and its initial bounds. To fit a cage to a substantially changed
wall, delete the old cage object and add a new one.

Under **Masonry → Front Finish**, choose **Add Relief** or **Add Quarry Face**.
The quarry preset uses raised angular centres with a dressed margin.
Procedural and image relief use the same edge controls.

- **Edge Margin** sets the flat band. **Edge Fade** controls the transition
  into the rough face. Both use grid units.
- **Strength** uses grid units by default. **Front Direction** follows the
  depth vector, including cage deformation. **Vertex Normals** follows the
  evaluated mesh normals. **Limit Inward Depth** uses the local stone depth
  and **Minimum Thickness** to bound inward travel.
- Add **Front Coarsening** to dissolve nearly planar interior edges after
  relief. Its angle starts at 2°. Keep its three modifiers together.
  Coarsening reduces the evaluated front mesh while preserving the rim,
  rear, sides, and backing on closed stones. Use **Level** to control
  subdivision cost upstream.

Use **Update Masonry** on older walls to acquire the latest geometry and
attributes. **Update Relief Controls** upgrades an older Relief modifier in
place and retains its object-unit strength and unrestricted edges.

For Blender-native bevels, use a **Vertices** Bevel limited to the **Corners**
vertex group before Live Masonry. For the exposed front edge, use an **Edges**
Bevel limited by the `masonpy_front_rim` weight after Live Masonry. Bevel width
uses scene distance. Check it against the shallowest varied stone.

## Texture maps and selections

**Apply Texture Mapping** updates UVs without replacing the mesh. UV size is
in grid units. Per-stone sampling uses seeded offsets and optional rotations.
Continuous images on columns close at the seam when the image repeats a whole
number of times around the perimeter.

| UV map | Use |
| --- | --- |
| `MasonPy Texture` | Active map for materials and modifiers |
| `MasonPy Continuous` | Continuous wall coordinates at the chosen texture size |
| `MasonPy Stones` | Per-stone sampling at the same texture scale |
| `MasonPy Source` | Original wall coordinates for resampling |

Stones are separate connected mesh islands in one masonry object. Face
attributes `masonry_stone_id`, `masonry_face_role`, and `masonry_is_sneck`
identify them. Face roles are front 1, back 2, side 3, bevel 4, and core 5.
Groups include `Stone 00000` and up, `Corners`, and `Front`, `Back`, and
`Sides`. Live geometry carries the front-rim edge weight. Materials can read
`masonpy_edge_distance`, `masonpy_relief_mask`, and `masonpy_relief_height`
after the Relief modifier. Set Strength to zero to use these for shading alone.

## Build and test

From the repository root, prepare the Python build tools and Blender's Pyclipper
wheel:

```sh
python3 -m pip install 'setuptools>=68' wheel
python3 -m pip download --only-binary=:all: --no-deps \
  --platform macosx_11_0_arm64 --python-version 313 --implementation cp --abi cp313 \
  --dest /tmp/masonpy-blender-deps pyclipper==1.4.0

python3 tools/build_blender_extension.py \
  --pyclipper-wheel /tmp/masonpy-blender-deps/pyclipper-1.4.0-cp313-cp313-macosx_10_13_universal2.whl
python3 tools/test_blender_extension.py
```

Both scripts accept `--blender /absolute/path/to/Blender`. The build stages the
extension and its wheels in `build/blender/masonpy_blender/` and writes the ZIP
under `dist/blender/`. The ZIP contains its dependencies. The tests install it
into a temporary Blender profile.
