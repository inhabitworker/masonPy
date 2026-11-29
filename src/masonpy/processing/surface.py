"""Early per-stone quad grids, warped in 2D before contour trimming and projection."""

from bisect import bisect_right
import math

from .field import PRECISION
from .validation import area2, clipper, fixed_path

MAX_SURFACE_CELLS = 250_000


def knots(lo, hi, spacing, extra=()):
    """Wall-aligned scores plus mandatory boundary junctions, in unwrapped coordinates."""
    return sorted(
        {
            lo,
            hi,
            *[v for v in extra if lo < v < hi],
            *[
                i * spacing
                for i in range(math.floor(lo / spacing) + 1, math.ceil(hi / spacing))
            ],
        }
    )


def sample_surfaces(source, contours, spacing, topology=None, boundaries=None):
    """Warp a reference grid using shared boundary movement, then trim its perimeter.

    Coons interpolation extends the existing boundary warp into the stone interior.
    Mortar and corner softening only clip boundary cells. No triangulation diagonals
    are propagated through the interior. Logical stones and occupancy are untouched.
    """
    lib = clipper()
    targets = {s.id: s for s in contours}
    warped = {s.id: s for s in boundaries} if boundaries else {}
    refs = {s.id: s for s in topology.stones} if topology else {}
    result, total = {}, 0
    for stone in source.stones:
        x0, y0 = stone.x, stone.y
        x1, y1 = x0 + stone.width, y0 + stone.height
        sides = [[], [], [], []]  # bottom, right, top, left
        if topology:
            for ref, moved in zip(refs[stone.id].vertices, warped[stone.id].vertices):
                p = topology.vertices[ref.vertex]
                x, y = p.x + ref.period * source.width, p.y
                if y == y0:
                    sides[0].append((x, moved))
                if x == x1:
                    sides[1].append((y, moved))
                if y == y1:
                    sides[2].append((x, moved))
                if x == x0:
                    sides[3].append((y, moved))
            sides = [sorted(side) for side in sides]
        if (stone.width / spacing + 1) * (
            stone.height / spacing + 1
        ) > MAX_SURFACE_CELLS:
            raise ValueError(
                "Surface sampling exceeds 250,000 cells; increase surface spacing"
            )
        xs = knots(
            x0, x1, spacing, [v for side in (sides[0], sides[2]) for v, _ in side]
        )
        ys = knots(
            y0, y1, spacing, [v for side in (sides[1], sides[3]) for v, _ in side]
        )
        total += (len(xs) - 1) * (len(ys) - 1)
        if total > MAX_SURFACE_CELLS:
            raise ValueError(
                "Surface sampling exceeds 250,000 cells; increase surface spacing"
            )

        def interpolate(side, value):
            """Evaluate one piecewise linear shared boundary."""
            i = max(
                0, min(bisect_right([p[0] for p in side], value) - 1, len(side) - 2)
            )
            a, b = side[i], side[i + 1]
            t = (value - a[0]) / (b[0] - a[0])
            return tuple(a[1][j] * (1 - t) + b[1][j] * t for j in (0, 1))

        def point(x, y):
            """Extend boundary motion into the reference grid without new junctions."""
            if not topology:
                return round(x * PRECISION), round(y * PRECISION)
            u, v = (x - x0) / stone.width, (y - y0) / stone.height
            bottom, right, top, left = (
                interpolate(side, value) for side, value in zip(sides, (x, y, x, y))
            )
            a, b = sides[0][0][1], sides[0][-1][1]
            d, c = sides[2][0][1], sides[2][-1][1]
            return tuple(
                round(
                    PRECISION
                    * (
                        (1 - v) * bottom[j]
                        + v * top[j]
                        + (1 - u) * left[j]
                        + u * right[j]
                        - (
                            (1 - u) * (1 - v) * a[j]
                            + u * (1 - v) * b[j]
                            + u * v * c[j]
                            + (1 - u) * v * d[j]
                        )
                    )
                )
                for j in (0, 1)
            )

        grid = [[point(x, y) for x in xs] for y in ys]
        contour = fixed_path(targets[stone.id])
        faces = []
        for row in range(len(ys) - 1):
            for col in range(len(xs) - 1):
                cell = [
                    grid[row][col],
                    grid[row][col + 1],
                    grid[row + 1][col + 1],
                    grid[row + 1][col],
                ]
                # Reject a folded warp rather than silently filling overlapping cells.
                if any(
                    (cell[(i + 1) % 4][0] - cell[i][0])
                    * (cell[(i + 2) % 4][1] - cell[(i + 1) % 4][1])
                    - (cell[(i + 1) % 4][1] - cell[i][1])
                    * (cell[(i + 2) % 4][0] - cell[(i + 1) % 4][0])
                    <= 0
                    for i in range(4)
                ):
                    raise ValueError(
                        f"Stone {stone.id}: surface grid folds; reduce distortion"
                    )
                engine = lib.Pyclipper()
                engine.PreserveCollinear = True
                engine.AddPath(cell, lib.PT_SUBJECT, True)
                engine.AddPath(contour, lib.PT_CLIP, True)
                for face in engine.Execute(
                    lib.CT_INTERSECTION, lib.PFT_NONZERO, lib.PFT_NONZERO
                ):
                    if area2(face) < 0:
                        face.reverse()
                    if area2(face):
                        faces.append(
                            tuple((x / PRECISION, y / PRECISION) for x, y in face)
                        )
        if not faces:
            raise ValueError(f"Stone {stone.id}: sampling produced no surface")
        result[stone.id] = tuple(faces)
    return result
