/** Polygon edges for surface inspection, excluding render-only triangulation diagonals. */
export function surfaceEdges(data) {
  const lines = [], seen = new Set();
  for (const face of data.faces ?? data.triangles) {
    for (let i = 0; i < face.length; i++) {
      const a = data.vertices[face[i]], b = data.vertices[face[(i+1)%face.length]];
      const key = [a.join(","), b.join(",")].sort().join("|");
      if (seen.has(key)) continue;
      seen.add(key);
      lines.push(...a, ...b);
    }
  }
  return lines;
}
