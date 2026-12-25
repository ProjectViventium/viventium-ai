/**
 * Colour of the soul, from affect. Pure: no DOM, no WebGL.
 *
 * Mixing keeps chroma: a straight OKLab blend between distant hues sags through grey, which made joy tan
 * and stress muddy (a recorded colour review). Each blend keeps the direction of the
 * OKLab mix but holds chroma at the linear mix of the two ends, so a change of feeling never turns to mud.
 *
 * Colour is a second voice (research brief §7): it reinforces a state that motion and shape already carry
 * and is never the only cue. Colours live in OKLab, a perceptual space, so a change of feeling fades
 * through soft, desaturated in-betweens instead of sweeping round the rainbow (Soul SF-007: no rainbow
 * decoration). Anchors sit around the valence/arousal circumplex; strength of feeling moves the colour
 * away from the neutral soul.
 */

export const clamp = (x, lo = 0, hi = 1) => Math.min(hi, Math.max(lo, x));

const toLinear = (c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
const toGamma = (c) => (c <= 0.0031308 ? 12.92 * c : 1.055 * Math.max(0, c) ** (1 / 2.4) - 0.055);

/** sRGB triplet in [0, 1] to OKLab [L, a, b] (Björn Ottosson). */
export function rgbToOklab([R, G, B]) {
  const r = toLinear(R);
  const g = toLinear(G);
  const b = toLinear(B);
  const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b);
  const m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b);
  const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
  return [
    0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s,
    1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s,
    0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s,
  ];
}

/** OKLab [L, a, b] to an sRGB triplet in [0, 1]. */
export function oklabToRgb([L, A, B]) {
  const l = (L + 0.3963377774 * A + 0.2158037573 * B) ** 3;
  const m = (L - 0.1055613458 * A - 0.0638541728 * B) ** 3;
  const s = (L - 0.0894841775 * A - 1.291485548 * B) ** 3;
  return [
    clamp(toGamma(4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s)),
    clamp(toGamma(-1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s)),
    clamp(toGamma(-0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s)),
  ];
}

export const hexToRgb = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
export function rgbToHex(rgb) {
  return `#${rgb
    .map((x) =>
      Math.round(clamp(x) * 255)
        .toString(16)
        .padStart(2, '0')
    )
    .join('')}`;
}
const lab = (hex) => rgbToOklab(hexToRgb(hex));
export const mixLab = (p, q, t) => p.map((v, i) => v + (q[i] - v) * t);
/**
 * Blend that never loses chroma on the way: OKLab direction, with chroma rising early (square root of t) so the
 * crossing from cool aqua to warm amber is a clear lime, never a khaki.
 */
export function mixKeep(p, q, t, from = 0.15) {
  const m = mixLab(p, q, t);
  const have = Math.hypot(m[1], m[2]);
  const cp = Math.hypot(p[1], p[2]);
  const cq = Math.hypot(q[1], q[2]);
  // only a crossing between distant hues needs chroma early; neighbours blend linearly
  const gap = Math.abs(
    ((Math.atan2(q[2], q[1]) - Math.atan2(p[2], p[1]) + 3 * Math.PI) % (2 * Math.PI)) - Math.PI
  );
  // and only from a middling strength (where the khaki lived) for the soul's own colour, so a faint pull (the soul
  // at rest) stays linear; a tint (play, curiosity, care, strain) takes its colour at once
  const cross = cq > cp ? clamp((gap - Math.PI / 3) / (Math.PI / 3)) * clamp((t - from) / 0.2) : 0;
  const want = cp + (cq - cp) * (t + (Math.sqrt(clamp(t)) - t) * cross);
  const k = have > 1e-6 ? want / have : 1;
  return [m[0], m[1] * k, m[2] * k];
}
export function rotateLab([L, a, b], degrees) {
  const r = (degrees * Math.PI) / 180;
  return [L, a * Math.cos(r) - b * Math.sin(r), a * Math.sin(r) + b * Math.cos(r)];
}
export const chroma = ([, a, b]) => Math.hypot(a, b);
export const hueOf = ([, a, b]) => ((Math.atan2(b, a) * 180) / Math.PI + 360) % 360;
const ease = (x, a, b) => {
  const t = clamp((x - a) / (b - a));
  return t * t * (3 - 2 * t);
};
/**
 * The soul never shows tan, khaki, beige or cream: in the warm band (about 40 to
 * 115 degrees) a light colour keeps the chroma of gold, amber or lime. Smooth in hue and lightness, so nothing jumps.
 */
export function clearOfTan(c) {
  const have = Math.hypot(c[1], c[2]);
  if (have < 1e-6) return c;
  const floor =
    0.118 * ease(hueOf(c), 36, 46) * (1 - ease(hueOf(c), 110, 120)) * ease(c[0], 0.6, 0.68);
  return have >= floor ? c : [c[0], (c[1] * floor) / have, (c[2] * floor) / have];
}

/** Anchors around the circumplex: angle (degrees, valence on x, arousal on y) -> colour. */
const WHEEL = [
  [0, lab('#57c7a4')], // content: sea green
  [35, lab('#ffc23d')], // joy: warm gold light
  [90, lab('#ff9a4d')], // alert: amber
  [150, lab('#ef4f63')], // anger, alarm: crimson rose
  [200, lab('#b86a8f')], // distress: dusky rose
  [225, lab('#6f8fb8')], // sadness: steel blue
  [270, lab('#7f9bb0')], // tiredness: slate
  [330, lab('#6fd0c0')], // calm: aqua green
  [360, lab('#57c7a4')],
];
const NEUTRAL = lab('#86cfe0'); // the soul at rest: pale aqua
const PLAY = lab('#e86fc4');
const CURIOUS = lab('#5cd6ea');
const WARM = lab('#f28fb0'); // care: a warm rose, never a beige
const STRAIN = lab('#ff6a3d'); // tension: a hot coral, never a mud
export const LOVE = lab('#e8335f'); // love: a romantic red-rose
/** A reaction's own colour on the small body of points, so it is told apart from the others and from her rest. */
export const OWN = {
  laugh: PLAY,
  spark: lab('#ffb21f'), // joy: gold
  heart: LOVE,
  surprise: lab('#9a6bff'), // violet
  sigh: lab('#93a5b8'), // a breath let go: pale slate
};
/** The little heart itself (love's moment): a romantic, maroon red; wine on pearl, a deep crimson glow on the sea. */
export const LOVE_PEAK = { dark: lab('#b3163c'), light: lab('#7d1431') };

function wheel(deg) {
  const d = ((deg % 360) + 360) % 360;
  for (let i = 0; i < WHEEL.length - 1; i++) {
    const [a0, c0] = WHEEL[i];
    const [a1, c1] = WHEEL[i + 1];
    if (d >= a0 && d <= a1) return mixKeep(c0, c1, (d - a0) / (a1 - a0));
  }
  return WHEEL[0][1];
}

/**
 * @param {{valence:number, arousal:number, play?:number, curiosity?:number, care?:number, tension?:number}} affect
 *   valence and arousal in [-1, 1]; the rest in [0, 1].
 * @returns {number[]} OKLab [L, a, b]
 */
export function soulColour({
  valence,
  arousal,
  play = 0,
  curiosity = 0,
  care = 0,
  tension = 0,
  love = 0,
}) {
  const v = clamp(valence, -1, 1);
  const a = clamp(arousal, -1, 1);
  const strength = clamp((Math.hypot(v, a) / Math.SQRT2 - 0.16) / 0.46) ** 0.7;
  let c = mixKeep(NEUTRAL, wheel((Math.atan2(a, v) * 180) / Math.PI), strength);
  c = mixKeep(c, PLAY, 0.62 * clamp((play - 0.55) / 0.45), 0);
  c = mixKeep(c, CURIOUS, 0.26 * clamp((curiosity - 0.6) / 0.4), 0);
  c = mixKeep(c, WARM, 0.14 * clamp((care - 0.6) / 0.4), 0);
  c = mixKeep(c, STRAIN, 0.5 * clamp(tension), 0);
  // love, at its fullest, is the colour of love: a romantic red-rose over whatever else is felt
  c = mixKeep(c, LOVE, 0.85 * clamp(love), 0);
  return c;
}

/** The page surface. Colour lives in the soul; the chrome stays neutral. */
export const SURFACE = {
  dark: { bg: '#0d0e11', text: '#f7f3ec', soft: '#b8bbc2', quiet: '#8b8f97', sand: '#e2c69c' },
  light: { bg: '#eef0f3', text: '#15171c', soft: '#555963', quiet: '#7a7f89', sand: '#8a6a3c' },
};
