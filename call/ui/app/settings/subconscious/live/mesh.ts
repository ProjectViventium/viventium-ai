// Shared by the GPU and plain views. The fabric is static anatomy, never an event source.
// An unchanging seed keeps the same folds when a context is lost or the window resizes.
type Point = [number, number, number];
type XY = [number, number];
type Segment = (a: Point, b: Point, weight: number) => void;

const contour: XY[] = [
  [0.11, 3.12],
  [0.33, 3.5],
  [0.89, 3.72],
  [1.32, 3.67],
  [1.59, 3.7],
  [2.16, 3.52],
  [2.56, 3.17],
  [2.81, 3.1],
  [3.18, 2.63],
  [3.26, 2.37],
  [3.56, 2.05],
  [3.8, 1.35],
  [3.76, 1.04],
  [3.89, 0.67],
  [3.8, 0.18],
  [3.55, -0.22],
  [3.54, -0.58],
  [3.21, -1.08],
  [2.76, -1.48],
  [2.5, -1.78],
  [1.87, -1.95],
  [1.25, -1.85],
  [0.87, -1.53],
  [0.48, -1.48],
  [0.18, -1.07],
  [0.1, -0.38],
  [0.14, 0.14],
  [0.07, 0.89],
  [0.15, 1.67],
  [0.08, 2.57],
];

// Smooth closed outline, with an indented medial wall and the lower temporal lobe.
function rim(t: number): XY {
  const i = Math.floor(t);
  const u = t - i;
  const at = (k: number) => contour[(i + k + contour.length) % contour.length];
  const axis = (j: number) => {
    const a = at(-1)[j],
      b = at(0)[j],
      c = at(1)[j],
      d = at(2)[j];
    return b + 0.5 * u * (c - a + u * (2 * a - 5 * b + 4 * c - d + u * (3 * (b - c) + d - a)));
  };
  return [axis(0), axis(1)];
}

export function lattice(line: Segment, fine = true) {
  let seed = 247;
  const rand = () => (seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0) / 4294967296;
  const rings = fine ? 19 : 10;
  const count = fine ? 108 : 60;
  for (const side of [-1, 1]) {
    let previous: Point[] = [];
    for (let row = 0; row <= rings; row++) {
      const ring: Point[] = [];
      const r = Math.sin((row / rings) * 1.41);
      for (let i = 0; i < count; i++) {
        // Staggered triangles wrap over the crown. Tighter spacing turns the silhouette into a fine rim.
        const angle = ((i + (row % 2) * 0.5 + (rand() - 0.5) * 0.6) * contour.length) / count;
        const [x, y] = rim(angle);
        const k = r + ((rand() - 0.5) * 0.75) / rings;
        const fold = Math.sin(angle * 1.6 + r * 7 + side * 0.2) * Math.sin(angle + r * 13);
        const warp = k * (1 - k) * 0.52;
        const point: Point = [
          side * (1.76 + k * (x - 1.76) + warp * Math.sin(4 * y + x + 3 * r)),
          1 + k * (y - 1) + warp * Math.sin(4 * x + y + 3 * r),
          -1.84 + 1.67 * Math.sqrt(Math.max(0, 1 - k * k)) + 0.31 * fold,
        ];
        ring.push(point);
      }
      if (row) {
        for (let i = 0; i < count; i++) {
          const p = ring[i];
          const s = row / rings;
          // Leave translucent space through the interior for the actual functional paths and their labels.
          const weight = Math.min(1, s * 4) * (0.04 + 0.14 * s + 0.39 * s ** 5) * (0.35 + rand());
          line(p, ring[(i + 1) % count], weight);
          if (rand() < 0.91) line(p, previous[i], weight * 0.76);
          if (rand() < 0.61)
            line(p, previous[(i + (row % 2 ? 1 : -1) + count) % count], weight * 0.66);
        }
      }
      previous = ring;
    }
    // Long branching fibres fan out from the midline. Their filaments are geometry, never pulsing lights.
    function branch(start: Point, angle: number, length: number, depth: number) {
      const distance = length / 6;
      let p = start;
      for (let j = 0; j < 6; j++) {
        angle += (rand() - 0.5) * 0.31;
        const next: Point = [
          p[0] + side * Math.cos(angle) * distance,
          p[1] + Math.sin(angle) * distance,
          p[2] + (rand() - 0.41) * 0.13,
        ];
        line(p, next, (0.1 + depth * 0.1) * (0.76 + rand() * 0.42));
        p = next;
        if (depth && (j === 3 || j === 5)) {
          const bend = (j === 3 ? 1 : -1) * (0.23 + rand() * 0.45);
          branch(p, angle + bend, length * 0.62, depth - 1);
        }
      }
    }
    for (let i = 0; i < 10; i++) {
      branch(
        [side * 0.28, -0.65 + i * 0.29, -1.2],
        (i - 4.2) * 0.14,
        1.28 - Math.abs(i - 4.5) * 0.059,
        fine ? 3 : 2
      );
    }
    for (let i = 0; i < (fine ? 25 : 11); i++) {
      // Bundles bend down into the stem below the paired lobes.
      const k = rand();
      let prev: Point = [0, 0, 0];
      for (let j = 0; j <= 26; j++) {
        const t = j / 26;
        const p: Point = [
          side * (0.09 + k * 0.35 + (1.65 + 0.72 * k) * t * t * t + Math.sin(t * 8 + k * 2) * 0.08),
          -2.5 + 2.38 * t + k * 0.38,
          -1.8 + 0.72 * t + 0.34 * k,
        ];
        if (j) line(prev, p, 0.08 + rand() * 0.2);
        prev = p;
      }
    }
  }
}

// A connection follows the same bend in both directions and in both renderers.
export function controls(a: Point, b: Point): [Point, Point] {
  const dx = b[0] - a[0];
  const dy = b[1] - a[1];
  const rise = Math.min(0.48, Math.abs(dx) * 0.18);
  function bend(p: Point, sign: number): Point {
    return [p[0] + sign * dx * 0.24, p[1] + sign * dy * 0.13 + rise, p[2] + 0.44];
  }
  return [bend(a, 1), bend(b, -1)];
}
