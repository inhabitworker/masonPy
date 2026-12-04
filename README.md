# MasonPy

MasonPy generates procedural masonry for Blender, a local browser workbench, and
Python scripts. It builds a repeatable stone layout on an integer grid, then
shapes and projects the stones for editing, visualization, or export.

## Blender

Build and install the [MasonPy extension](blender/README.md), then choose
**Add → Mesh → Masonry**. The extension generates editable stone surfaces and
adds live thickness, subdivision, and optional column backing in Blender.

- Generate ashlar and running, stack, English, or Flemish brick bonds. Use F9 for
  the new object's settings or the **Masonry** sidebar to update a saved recipe.
- Edit a parented box cage for continuous deformation or stepped, upright
  stones. Staggered stones can translate at their original size or scale to fit
  a taper.
- Add quarry-faced, procedural, or image relief with an adjustable edge margin.
  Coarsen nearly flat front faces after relief and use the labelled rim for bevels.

The [Blender guide](blender/README.md) covers installation, modifier order,
texture maps, and existing-file upgrades.

## Browser workbench

Use Python 3.10 or newer. From the repository root:

```sh
python3 -m pip install -e .
python3 -m masonpy.app --open
```

The workbench opens at `http://127.0.0.1:8000`. Generate or step through a wall,
then use **Shape** to adjust mortar gaps, distortion, corner softening, and
sampling. **3D** maps the same stones to a flat wall or rounded column and adds
optional depth, chamfers, and backing. Playback and the layout inspector let
you revisit individual placement decisions. The 2D views work offline, and the
3D view uses WebGL2 and pinned Three.js modules served from a CDN.

Export the recipe as JSON, the wall or shaped contours as SVG, or a current 3D
build as binary STL. STL validates the individual closed shells. Test fit and
contacting shells in your slicer. Exact wall history is held in the workbench
session. The browser exports its own 3D build, while Blender cage and relief
effects are part of the Blender scene.

## Python library

```python
from masonpy import RunningBondGenerator, Wall, WallGeometry, shape_wall

wall = Wall(24, 12)
RunningBondGenerator().generate(wall)
shaped = shape_wall(wall, joint_width=0.2, surface_spacing=1)
mesh = WallGeometry(shaped, mode="flat", depth=0.25).to_dict()
```

**Wall → Shape → 3D** is the shared pipeline. Wall owns occupancy and stone IDs.
Shape derives a separate set of fractional contours and sampled cells. Geometry
maps those cells into 3D. The browser and Blender consume the Python core
directly and manage their own interfaces and editable state.

## Development

```sh
PYTHONPATH=src python3 -m unittest discover -s tests -q
node --test tests/browser_modules.test.mjs
PYTHONPATH=src python3 -m masonpy.diagnostics --suite quick --output /tmp/masonpy-battery
```

See the [technical guide](DOC.md) for generation rules, data contracts, and the
diagnostic battery, and the [roadmap](ROADMAP.md) for follow-up work.
