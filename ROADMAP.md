# MasonPy roadmap

The shared Wall → Shape → 3D pipeline, browser workbench, and Blender extension
are in place. The Blender workflow now includes live depth and backing, smooth
or staggered cage deformation, and edge-aware finishes with front coarsening.
See the [README](README.md) for current features.

## Performance

- Reuse existing occupancy for Ashlar analysis when the requested wrap mode
  matches the wall. Compare exact placements and events across the diagnostic
  seeds before making more of the frontier analysis incremental.
- Carry indexed polygons and source coordinates through sampling and projection.
  Let Blender consume polygons directly and triangulate for browser drawing and
  STL. Benchmark interior-cell fast paths and insert splits at sharp projection
  corners as needed.
- Profile Blender shell closure separately from cage and relief. Test a flat
  Solidify path against the current role, UV, bevel and shell contracts. Explore
  front-focused sampling with a coarser rear interior and a shared rim.
- Cache compact workbench responses by revision and build wireframe buffers on
  demand. Measure interactive browser performance before changing the renderer.

## Appearance and workflow

- Compare quarry-faced and drafted-margin finishes on rendered and printed
  samples. Use those samples to tune margins, grain, thickness, and bevels, and
  to scope picked, tooled, or weathered presets.
- Explore independent mortar surfaces, targeted arris wear, and selective
  chipping. Keep stone IDs, joints, and closed shells through geometry changes.
- Add a repeatable workflow for validating Blender modifier output at intended
  print scale. Scope fused export against actual slicer results while keeping
  separate-shell output available.

## Layout and reliability

- Keep new problem layouts as reproducible recipes in the diagnostic battery.
  Use recurring dead ends to decide whether bounded alternatives or backtracking
  are worth introducing.
- Treat regular coursed ashlar, intentional openings, and derived omissions as
  separate layout features with explicit support and occupancy rules.

Across changes, preserve whole stones at periodic seams, saved recipe behavior,
and per-stone identities. Keep geometry changes downstream of logical layout.
