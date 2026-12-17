/** Activity attitudes. Audio policy and emotional disposition are separate inputs.
 * Descriptions apply across bodies; material belongs to atlas-studies.js; authored activity performance is separate.
 * These are authored design hypotheses, not psychological diagnoses. */
const palettes = {
  pearl: {
    dark: [
      [115, 195, 235],
      [166, 154, 251],
      [231, 252, 255],
    ],
    light: [
      [23, 93, 134],
      [101, 63, 164],
      [34, 123, 144],
    ],
  },
  aqua: {
    dark: [
      [75, 211, 219],
      [147, 157, 247],
      [208, 255, 246],
    ],
    light: [
      [13, 111, 125],
      [93, 64, 158],
      [15, 123, 102],
    ],
  },
  violet: {
    dark: [
      [149, 145, 245],
      [95, 210, 232],
      [241, 222, 255],
    ],
    light: [
      [98, 63, 170],
      [20, 112, 139],
      [137, 61, 157],
    ],
  },
  iris: {
    dark: [
      [181, 139, 238],
      [109, 199, 243],
      [255, 211, 228],
    ],
    light: [
      [114, 57, 163],
      [28, 96, 154],
      [170, 62, 111],
    ],
  },
  jade: {
    dark: [
      [76, 212, 180],
      [114, 182, 241],
      [220, 255, 207],
    ],
    light: [
      [16, 109, 81],
      [36, 98, 150],
      [91, 119, 28],
    ],
  },
  amber: {
    dark: [
      [207, 178, 145],
      [174, 150, 224],
      [248, 229, 203],
    ],
    light: [
      [139, 91, 47],
      [111, 64, 151],
      [132, 93, 37],
    ],
  },
};
const definitions = [
  {
    id: 'present',
    label: 'Present',
    description:
      'Open threads retain a clear center and breathe slowly. Available without asking for attention.',
    palette: 'pearl',
    signature: 'Open ends, balanced center, unhurried material drift and breath.',
    speed: 0.035,
    light: 1.16,
    breath: 0.012,
    breathRate: 0.85,
    fold: 0.06,
    flow: 0.16,
    pose: [1, 1, 1, 1, 0.15, -0.25, 0.58, 0, 0, 0, 1],
  },
  {
    id: 'listening',
    label: 'Listening',
    description:
      'The edges open into a shallow receiving cup. Inner material yields to input; silence stays quiet.',
    palette: 'aqua',
    signature: 'Open receiving rims, shallow depth, a brief yielding gesture and a quiet hold.',
    speed: 0.043,
    light: 1.3,
    breath: 0.018,
    breathRate: 0.9,
    fold: 0.03,
    flow: 0.23,
    pose: [0.95, 1.13, 0.7, 1.34, 0.05, -0.14, 0.32, 0, -0.035, 0.04, -1],
  },
  {
    id: 'thinking',
    label: 'Thinking',
    description: 'Counter-folds gather around a retained center, drawing the material into depth.',
    palette: 'violet',
    signature: 'Inward counter-braid, gathered depth, deliberate preparation and a held center.',
    speed: 0.085,
    light: 1.32,
    breath: 0.012,
    breathRate: 1.04,
    fold: 0.25,
    flow: 0.45,
    pose: [0.7, 0.82, 1.28, 0.36, 1.25, -0.53, 0.85, 0.04, 0.035, 0.15, -1],
  },
  {
    id: 'searching',
    label: 'Searching',
    description:
      'Fine tendrils sweep outward through an open field, then return to the held center.',
    palette: 'violet',
    signature:
      'Six reaching arcs and a slow travelling search light; a held center survives the sweep.',
    speed: 0.065,
    light: 1.3,
    breath: 0.016,
    breathRate: 0.85,
    fold: 0.12,
    flow: 0.42,
    pose: [1.1, 0.95, 0.7, 1.12, 0.35, -0.12, 0.38, 0, 0, 0.14, 1],
  },
  {
    id: 'speaking',
    label: 'Speaking',
    description:
      'Sound waves travel through the existing filaments. Pressure and light follow audio, leaving the weave quiet in silence.',
    palette: 'iris',
    signature: 'Travelling crests along an intact weave; no opening silhouette.',
    speed: 0.083,
    light: 1.34,
    breath: 0.016,
    breathRate: 1.05,
    fold: 0.09,
    flow: 0.53,
    pose: [1.13, 0.91, 0.85, 1.13, -0.3, 0.11, 0.38, 0, 0, 0.04, 1],
  },
  {
    id: 'working',
    label: 'Working',
    description:
      'Linked groups take separate headings while retaining a shared anchor. Their count is symbolic.',
    palette: 'aqua',
    signature: 'Linked directional groups separate and settle; purposeful material flow remains.',
    speed: 0.11,
    light: 1.35,
    breath: 0.016,
    breathRate: 0.97,
    fold: 0.2,
    flow: 0.64,
    pose: [1.15, 0.8, 1.15, 0.8, 1.8, -0.08, 0.58, 0, 0, 0.37, 1],
  },
  {
    id: 'remembering',
    label: 'Remembering',
    description:
      'Threads reach beyond an anchored center. Light and loose particles return along curved connections.',
    palette: 'amber',
    signature: 'An anchored present, reaching connections and inward gathering particles.',
    speed: 0.05,
    light: 1.28,
    breath: 0.018,
    breathRate: 0.77,
    fold: 0.15,
    flow: 0.37,
    pose: [0.7, 1.28, 1.2, 0.64, -0.65, 0.24, 0.53, -0.03, -0.08, 0.17, -1],
  },
  {
    id: 'reflecting',
    label: 'Reflecting',
    description: 'Two inward-facing folds form a quiet relation around a lowered center.',
    palette: 'iris',
    signature: 'Paired facing folds, slow inward settling, a low center and quiet breath.',
    speed: 0.026,
    light: 1.19,
    breath: 0.015,
    breathRate: 0.67,
    fold: 0.21,
    flow: 0.17,
    pose: [1.04, 0.65, 1.35, 0.55, 0.8, 0.03, 1.03, 0, 0.13, 0.24, -1],
  },
  {
    id: 'observing',
    label: 'Observing',
    description:
      'A shallow fan orients forward and holds. This activity does not grant vision or open the eye.',
    palette: 'jade',
    signature: 'Shallow forward fan, brief orientation and a steady field of attention.',
    speed: 0.047,
    light: 1.28,
    breath: 0.011,
    breathRate: 0.91,
    fold: 0.025,
    flow: 0.26,
    pose: [1.14, 1.02, 0.4, 1.48, 0.0, 0.0, 0.1, 0, -0.03, 0.025, 1],
  },
  {
    id: 'waiting',
    label: 'Waiting',
    description: 'A poised body holds an open space on one side without repeating a demand.',
    palette: 'amber',
    signature: 'Open-sided space, a held lean and sparse material motion; no beckoning loop.',
    speed: 0.016,
    light: 1.15,
    breath: 0.014,
    breathRate: 0.7,
    fold: 0.11,
    flow: 0.1,
    pose: [0.82, 1.12, 0.8, 1.08, 0.32, 0.38, 0.6, 0.1, 0, 0.11, 1],
  },
  {
    id: 'resting',
    label: 'Resting',
    description:
      'Open ends settle into a soft rounded weave. Long breaths maintain a relaxed volume without flattening it.',
    palette: 'pearl',
    signature: 'Soft enclosing curves, released tension, long breath and quiet material drift.',
    speed: 0.008,
    light: 0.95,
    breath: 0.01,
    breathRate: 0.55,
    fold: 0.035,
    flow: 0.025,
    pose: [1.1, 0.48, 0.67, 0.7, 0.0, -0.08, 0.6, 0, 0.18, 0.055, 1],
  },
  {
    id: 'degraded',
    label: 'Limited',
    description:
      'One strand relation remains out of alignment beside a viable anchor. No alarm flashing or invented distress.',
    palette: 'amber',
    signature: 'Interrupted alignment, retained anchor, short withdrawal and a held posture.',
    speed: 0.017,
    light: 1.02,
    breath: 0.011,
    breathRate: 0.69,
    fold: 0.28,
    flow: 0.08,
    pose: [0.77, 0.87, 0.8, 0.45, 0.68, -0.37, 0.57, -0.09, 0.12, 0.3, -1],
  },
];
const phrases = {
  present: { prepare: 0.18, act: 0.65, settle: 0.85, anticipation: 0.025, overshoot: 0.025 },
  listening: { prepare: 0.18, act: 0.54, settle: 0.74, anticipation: 0.035, overshoot: 0.025 },
  thinking: { prepare: 0.24, act: 0.92, settle: 0.9, anticipation: 0.045, overshoot: 0.045 },
  searching: { prepare: 0.22, act: 0.98, settle: 0.94, anticipation: 0.035, overshoot: 0.04 },
  speaking: { prepare: 0.16, act: 0.53, settle: 0.65, anticipation: 0.025, overshoot: 0.035 },
  working: { prepare: 0.2, act: 0.9, settle: 0.8, anticipation: 0.04, overshoot: 0.04 },
  remembering: { prepare: 0.26, act: 1.12, settle: 1.0, anticipation: 0.035, overshoot: 0.055 },
  reflecting: { prepare: 0.25, act: 1.0, settle: 1.2, anticipation: 0.025, overshoot: 0.025 },
  observing: { prepare: 0.16, act: 0.55, settle: 0.7, anticipation: 0.035, overshoot: 0.02 },
  waiting: { prepare: 0.2, act: 0.7, settle: 1.05, anticipation: 0.025, overshoot: 0.015 },
  resting: { prepare: 0.28, act: 1.12, settle: 1.3, anticipation: 0.02, overshoot: 0.015 },
  degraded: { prepare: 0.18, act: 0.72, settle: 1.05, anticipation: 0.02, overshoot: 0.015 },
};
export const POSE_KEYS = Object.freeze([
  'width',
  'height',
  'depth',
  'aperture',
  'twist',
  'roll',
  'pitch',
  'offsetX',
  'offsetY',
  'lobes',
  'direction',
]);
function freezeDeep(value) {
  for (const child of Object.values(value))
    if (child && typeof child === 'object') freezeDeep(child);
  return Object.freeze(value);
}
export const FACE_STATES = freezeDeep(
  definitions.map((s) => ({
    ...s,
    motion: phrases[s.id],
    colors: palettes[s.palette],
    pose: Object.fromEntries(POSE_KEYS.map((k, i) => [k, s.pose[i]])),
  }))
);
export const FACE_STATE_BY_ID = Object.freeze(
  Object.fromEntries(FACE_STATES.map((s) => [s.id, s]))
);
export const DEFAULT_FACE_STATE = 'listening';
export const FACE_STATE_ALIASES = Object.freeze({
  idle: 'present',
  ready: 'present',
  talk: 'listening',
  wing: 'listening',
  listen: 'listening',
  'listen-only': 'listening',
  'listening-only': 'listening',
});
export const DISPOSITION_KEYS = Object.freeze([
  'energy',
  'mood',
  'drive',
  'curiosity',
  'vigilance',
  'care',
  'connection',
  'openness',
  'play',
]);
