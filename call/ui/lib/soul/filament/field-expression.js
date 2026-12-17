/** Presentation variations. No new particle population, cognition or camera. */
export const PARTICIPATIONS = Object.freeze(['talk', 'wing', 'listen', 'quiet']);
export function participationPoint(p, mode) {
  const { x, y, z } = p;
  if (mode === 'wing') return [x * 0.88 + y * 0.2, y * 0.94, z * 0.72 - x * 0.14];
  if (mode === 'listen') return [x * 1.09, y * 0.94 - x * x * 0.2, z * 0.47 + Math.abs(x) * 0.15];
  if (mode === 'quiet')
    return [
      x * 0.73 + 0.085 * Math.sin(y * 3.4),
      y * 0.88 + 0.12 * x * x,
      z * 0.64 + 0.1 * Math.sin(y * 3),
    ];
  return [x, y, z];
}
export const FILAMENT_VARIATIONS = Object.freeze([
  { id: 'original', name: 'Original', note: 'The existing weave.', stride: 1, threads: true },
  {
    id: 'air',
    name: 'Open breath',
    note: 'Eight strands. More space between thoughts.',
    stride: 3,
    threads: true,
  },
  {
    id: 'current',
    name: 'Quiet current',
    note: 'Loose parallel threads share one slow tide.',
    stride: 3,
    threads: true,
  },
  {
    id: 'chorus',
    name: 'Three voices',
    note: 'Three distinct bundles remain in relation.',
    stride: 2,
    threads: true,
  },
  {
    id: 'starlit',
    name: 'Starlit',
    note: 'Fine filaments with rare, slowly breathing points of light.',
    stride: 2,
    threads: true,
    celestial: true,
  },
  {
    id: 'sidereal',
    name: 'Sidereal',
    note: 'A few bright stars. A deep, slowly turning field.',
    stride: 1,
    threads: false,
    celestial: true,
  },
  {
    id: 'nebula',
    name: 'Nebula',
    note: 'Luminous dust gathers along dark, open channels.',
    stride: 1,
    threads: false,
    celestial: true,
  },
  {
    id: 'iris',
    name: 'Inner light',
    note: 'Iris-like fibers. An irregular, breathing center.',
    stride: 1,
    threads: true,
    celestial: true,
    segments: 24,
  },
  {
    id: 'motes',
    name: 'Unbound',
    note: 'Sparse particles, with only implied threads.',
    stride: 4,
    threads: false,
  },
]);
export const VARIATION_BY_ID = Object.freeze(
  Object.fromEntries(FILAMENT_VARIATIONS.map((v) => [v.id, v]))
);
// Stable local detail at multiple scales; never resample noise each frame.
const grain = (n, s = 1) => {
  const v = Math.sin(n * 127.1 + s * 311.7) * 43758.5453;
  return v - Math.floor(v);
};
export function variationPoint(p, id, time) {
  if (id === 'original' || id === 'air' || id === 'starlit' || id === 'motes') return p;
  const i = p.id || 0,
    t = time * 0.026;
  let a, b, c;
  if (id === 'sidereal' || id === 'nebula') {
    a = grain(i, 2);
    b = grain(i, 3);
    c = grain(i, 4);
  }
  if (id === 'sidereal') {
    const r = Math.pow(a, 0.66) * 1.03,
      arm = i % 3,
      angle = arm * 2.094 + r * 4.2 + (b - 0.5) * 0.8 + t;
    return {
      id: i,
      x: Math.cos(angle) * r * 0.9 + p.x * 0.2,
      y: Math.sin(angle) * r * 0.66 + p.y * 0.24,
      z: (c - 0.5) * 0.66 + p.z * 0.3,
    };
  }
  if (id === 'nebula') {
    const u = (a - 0.5) * 2,
      v = (b - 0.5) * 2,
      flow = Math.sin(u * 2.8 + t) + 0.23 * Math.sin(u * 7.1 - t);
    return {
      id: i,
      x: u * 0.75 + p.x * 0.25,
      y: v * 0.22 + flow * 0.32 + p.y * 0.32,
      z: (c - 0.5) * 1.2 + p.z * 0.35,
    };
  }
  if (id === 'iris') {
    const strand = Math.floor(i / 24),
      u = (i % 24) / 23,
      angle = (strand / 64) * Math.PI * 2 + 0.075 * Math.sin(u * 9 + strand * 2) + t;
    const r = 0.05 + u * (0.8 + 0.11 * Math.sin(strand * 2.3)) + 0.025 * Math.sin(u * 23 + strand);
    const breath = 1 + 0.025 * Math.sin(time * 0.7);
    return {
      id: i,
      x: Math.cos(angle) * r * breath + p.x * 0.22,
      y: Math.sin(angle) * r * 0.84 * breath + p.y * 0.18,
      z: 0.26 * Math.cos(u * 3.4) + p.z * 0.32,
    };
  }
  const strand = Math.floor((p.id || 0) / 64),
    v = strand / 24;
  if (id === 'current')
    return {
      x: p.x * 0.4 + 0.11 * Math.sin(p.y * 3 + time * 0.17 + v),
      y: p.y,
      z: p.z * 0.65,
      id: p.id,
    };
  if (id === 'chorus') {
    const group = (strand % 3) - 1;
    return {
      x: p.x * 0.48 + group * 0.28,
      y: p.y * 0.82 + Math.sin(group) * 0.13,
      z: p.z * 0.52,
      id: p.id,
    };
  }
  return p;
}

const clamp01 = (value) => Math.max(0, Math.min(1, value));
function rgbToHsl(rgb) {
  const [r, g, b] = rgb.map((v) => v / 255),
    max = Math.max(r, g, b),
    min = Math.min(r, g, b),
    d = max - min,
    l = (max + min) / 2;
  let h = 0;
  if (d)
    h =
      (max === r ? (g - b) / d + (g < b ? 6 : 0) : max === g ? (b - r) / d + 2 : (r - g) / d + 4) /
      6;
  return [h, d === 0 ? 0 : d / (1 - Math.abs(2 * l - 1)), l];
}
function hslToRgb(h, s, l) {
  const hue = (p, q, t) => {
    t = ((t % 1) + 1) % 1;
    return t < 1 / 6
      ? p + (q - p) * 6 * t
      : t < 0.5
        ? q
        : t < 2 / 3
          ? p + (q - p) * (2 / 3 - t) * 6
          : p;
  };
  const q = l < 0.5 ? l * (1 + s) : l + s - l * s,
    p = 2 * l - q;
  return [hue(p, q, h + 1 / 3), hue(p, q, h), hue(p, q, h - 1 / 3)].map((v) => Math.round(v * 255));
}
/** Continuous presentation mapping. No emotion classifier or state inference.
 * Daylight has its own spectral pigments, rather than dimmed night RGB.
 * Feeling values gently change light/tension while retaining the chosen face. */
export function fieldPalette(base, disposition = {}, theme = 'dark') {
  const value = (key) => clamp01(Number.isFinite(disposition[key]) ? disposition[key] / 100 : 0.5);
  const mood = value('mood') * 2 - 1,
    energy = value('energy'),
    drive = value('drive'),
    vigilance = value('vigilance');
  const warmth = (value('care') - 0.5) * 0.05 + Math.max(0, mood) * 0.035;
  const pressure = clamp01(Math.max(0, -mood) * (energy + drive) * 0.7 * (1 - vigilance * 0.45));
  const guarded = Math.max(0, -mood) * vigilance * 0.25;
  return base.map((rgb, index) => {
    let [h, s, l] = rgbToHsl(rgb);
    const hot = [0.99, 0.89, 0.07][index],
      cool = [0.68, 0.61, 0.77][index];
    const turn = (from, to, t) => from + (((to - from + 1.5) % 1) - 0.5) * t;
    h = turn(h, hot, pressure);
    h = turn(h, cool, guarded);
    h += warmth + (value('play') - 0.5) * 0.035 + (value('curiosity') - 0.5) * 0.02;
    s = theme === 'light' ? Math.max(0.7, Math.min(0.9, s + 0.12)) : Math.min(0.94, s + 0.06);
    l =
      theme === 'light'
        ? 0.36 + index * 0.017 + energy * 0.025
        : Math.min(0.87, Math.max(0.54, l) + (energy - 0.5) * 0.07);
    return hslToRgb(h, s, l);
  });
}
