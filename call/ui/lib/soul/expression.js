/**
 * The Motion slot (how). One expression layer between the State slot and any Body:
 * state -> targets -> smoothed channels + finite gestures -> one frame every body reads.
 *
 * Authored once. A new behaviour edits a profile here; a new body only declares how it shows the
 * channels. Feelings are resolved here into shared channels (joy, sorrow, anger, hush), so no body
 * defines a feeling on its own. Pure: no DOM, no WebGL, so it is testable in Node.
 *
 * Grounding (research brief): motion carries feeling before colour (speed tracks arousal, jitter reads
 * as tension, coherence as pleasantness); every task gets forethought and a reaction (anticipate, act,
 * settle); three kinds of motion are layered: continuous (breath, drift), cyclic (thinking, scanning),
 * one-off (gestures).
 */
import { LOVE, OWN, clamp, clearOfTan, mixKeep, rotateLab, soulColour } from './palette.js';
import { FEELINGS, PARTICIPATION } from './state.js';

/** name: [min, max, default, settling time in seconds] */
export const CHANNELS = {
  breathRate: [0.05, 0.7, 0.22, 2.4],
  breathDepth: [0, 1, 0.5, 1.6],
  energy: [0, 1, 0.5, 0.9],
  valence: [-1, 1, 0, 1.2],
  tension: [0, 1, 0.2, 0.6],
  openness: [0, 1, 0.55, 0.7],
  coherence: [0, 1, 0.72, 0.9],
  inward: [0, 1, 0, 0.6],
  reach: [0, 1, 0, 0.8],
  scan: [0, 1, 0, 0.6],
  lift: [-1, 1, 0, 0.9],
  light: [0, 1, 0.62, 0.6],
  colL: [0, 1, 0.8, 1.1],
  colA: [-0.4, 0.4, -0.06, 1.1],
  colB: [-0.4, 0.4, -0.04, 1.1],
  attnX: [-1, 1, 0, 0.28],
  attnY: [-1, 1, 0, 0.28],
  attnStrength: [0, 1, 0.35, 0.4],
  speak: [0, 1, 0, 0.06],
  hear: [0, 1, 0, 0.09],
  work: [0, 1, 0, 1.0],
  rest: [0, 1, 0, 1.4],
  gap: [0, 1, 0, 0.8],
  play: [0, 1, 0.4, 1.2],
  joy: [0, 1, 0, 1.0],
  sorrow: [0, 1, 0, 1.0],
  anger: [0, 1, 0, 0.8],
  hush: [0, 1, 0, 0.6],
  bounce: [0, 1, 0, 0.9],
  turn: [0, 1, 1, 0.7],
  drift: [0, 1, 0, 1.1],
  inner: [0, 1, 0, 0.8],
  love: [0, 1, 0, 1.2],
};

/**
 * Activity grammar: what each activity does to the shared channels. This is a reading of the state
 * language (steady is resting water, workers a murmuration, speaking travels through the body, remembering
 * reaches out and pulls in, resting looks rested), open to correction.
 */
export const ACTIVITY = {
  present: {
    openness: 0.55,
    coherence: 0.72,
    attnStrength: 0.35,
    breathRate: 0.22,
    breathDepth: 0.5,
    light: 0.62,
  },
  listening: {
    openness: 0.86,
    coherence: 0.82,
    attnStrength: 0.95,
    breathRate: 0.17,
    breathDepth: 0.42,
    light: 0.68,
  },
  thinking: {
    openness: 0.42,
    coherence: 0.9,
    inward: 0.72,
    attnStrength: 0.1,
    breathRate: 0.26,
    breathDepth: 0.38,
    light: 0.66,
  },
  searching: {
    openness: 0.72,
    coherence: 0.5,
    attnStrength: 0.7,
    breathRate: 0.3,
    breathDepth: 0.4,
    scan: 1,
    light: 0.66,
  },
  gathering: {
    openness: 0.5,
    coherence: 0.78,
    inward: 0.86,
    reach: 0.55,
    attnStrength: 0.45,
    breathRate: 0.3,
    breathDepth: 0.36,
    light: 0.64,
  },
  speaking: {
    openness: 0.7,
    coherence: 0.76,
    attnStrength: 0.8,
    breathRate: 0.24,
    breathDepth: 0.34,
    light: 0.7,
  },
  working: {
    openness: 0.6,
    coherence: 0.62,
    inward: 0.2,
    work: 0.9,
    attnStrength: 0.25,
    breathRate: 0.32,
    breathDepth: 0.4,
    light: 0.64,
  },
  remembering: {
    openness: 0.6,
    coherence: 0.74,
    inward: 0.45,
    reach: 1,
    attnStrength: 0.2,
    breathRate: 0.2,
    breathDepth: 0.45,
    light: 0.6,
  },
  reflecting: {
    openness: 0.4,
    coherence: 0.94,
    inward: 0.5,
    attnStrength: 0.05,
    breathRate: 0.12,
    breathDepth: 0.6,
    light: 0.5,
  },
  observing: {
    openness: 0.58,
    coherence: 0.9,
    attnStrength: 1,
    breathRate: 0.15,
    breathDepth: 0.3,
    light: 0.74,
  },
  waiting: {
    openness: 0.5,
    coherence: 0.78,
    inward: 0.05,
    attnStrength: 0.6,
    breathRate: 0.2,
    breathDepth: 0.3,
    lift: 0.12,
    tension: 0.16,
    light: 0.58,
  },
  resting: {
    openness: 0.4,
    coherence: 0.92,
    inward: 0.12,
    rest: 1,
    attnStrength: 0,
    breathRate: 0.09,
    breathDepth: 0.75,
    light: 0.36,
  },
  limited: {
    openness: 0.3,
    coherence: 0.32,
    inward: 0.1,
    gap: 0.9,
    attnStrength: 0.2,
    breathRate: 0.2,
    breathDepth: 0.25,
    light: 0.42,
  },
};

/**
 * Brief reactions, authored once as prepare -> act -> settle (forethought, then the reaction, then rest).
 * Durations in seconds; `pre` and `peak` are deltas added to the frame. `shift` is the short storm that
 * carries the soul from one activity to the next (a particle storm between states).
 */
export const GESTURES = {
  // surprise draws back a touch, then jumps towards you as it bursts (some of its mesh
  // particles burst outwards as it bounces towards you out of surprise)
  surprise: {
    prepare: 0.12,
    act: 0.18,
    settle: 1.0,
    pre: { pulse: -0.26, light: -0.06, toward: -0.15 },
    peak: { pulse: 0.8, light: 0.4, lift: 0.24, sat: 0.16, burst: 1, toward: 1, startle: 1 },
  },
  success: {
    prepare: 0.22,
    act: 0.42,
    settle: 1.2,
    pre: { pulse: -0.18, light: -0.06 },
    peak: { pulse: 0.5, lift: 0.56, light: 0.4, sat: 0.22, burst: 0.35, toward: 0.25 },
  },
  failure: {
    prepare: 0.16,
    act: 0.46,
    settle: 1.5,
    pre: { pulse: 0.06 },
    peak: { pulse: -0.42, lift: -0.52, light: -0.3, shake: 0.4, sat: -0.16 },
  },
  partial: {
    prepare: 0.2,
    act: 0.36,
    settle: 1.0,
    pre: { pulse: -0.1 },
    peak: { pulse: 0.2, lift: 0.15, light: 0.14, gap: 0.45 },
  },
  acknowledge: {
    prepare: 0.1,
    act: 0.22,
    settle: 0.5,
    pre: { lift: 0.06 },
    peak: { lift: -0.16, pulse: 0.08 },
  },
  shift: {
    prepare: 0.05,
    act: 0.2,
    settle: 0.6,
    pre: {},
    peak: { coherence: -0.42, pulse: 0.07, light: 0.04 },
  },
};

/**
 * Moments: longer surprises that a feeling at its peak sets off, the Easter eggs of a thing people stare at
 * (if love maxes out, it bursts, and a little heart shape with slow pulses in a romantic, maroon red appears for a
 * bit before it spirals back into its original body shape).
 * Each fires once on the way up to its peak and then rests (cooldown, seconds) so it stays a surprise.
 */
/** Activities during which no moment starts by itself (a surprise never interrupts work); the lab can still start one. */
export const BUSY_ACTIVITIES = new Set([
  'thinking',
  'searching',
  'gathering',
  'working',
  'remembering',
]);

export const MOMENTS = {
  heart: {
    expression: 'love',
    duration: 8.6,
    cooldown: 40,
    peak: (b) => (b.care ?? 0) >= 95 && (b.connection ?? 0) >= 95,
  },
  yawn: { expression: 'tired', duration: 5.4, cooldown: 30, peak: (b) => (b.energy ?? 50) <= 12 },
  spark: {
    expression: 'energized',
    duration: 3.2,
    cooldown: 12,
    peak: (b) => (b.energy ?? 50) >= 94,
  },
  // a breath let go: a small sadness on every body, and on the points a breath in and a long one out
  sigh: { expression: 'sad', duration: 6.4, cooldown: 0, peak: null },
  // Use only the feeling system's structured bands. No interpretation of chat or audio.
  sad: {
    expression: 'sad',
    duration: 6.4,
    cooldown: 22,
    peak: (b) => b.mood < 20 && b.vigilance < 80,
  },
  angry: {
    expression: 'angry',
    duration: 4.4,
    cooldown: 18,
    peak: (b) => b.mood < 20 && b.vigilance >= 80,
  },
  stressed: {
    expression: 'stressed',
    duration: 3.5,
    cooldown: 18,
    peak: (b) => b.mood >= 20 && b.mood < 40 && b.vigilance >= 80,
  },
  laugh: {
    expression: 'laugh',
    duration: 3.5,
    cooldown: 12,
    peak: (b) => b.mood >= 80 && b.play >= 85,
  },
  surprise: { expression: 'surprise', duration: 3.2, cooldown: 0, peak: null },
  gleam: { duration: 3.0, cooldown: 12, peak: (b) => (b.mood ?? 50) >= 96 },
  // discoveries, not feelings: a circle drawn round it with the hand whirls it (the host starts it with a direction);
  // after a long rest it sometimes dreams, its colour wandering slowly with light flowing inside
  whirl: { duration: 2.6, cooldown: 2, peak: null },
  dream: { duration: 16, cooldown: 900, peak: null },
};
/** A hard feeling that lasts stays on her: the first that fits, held softly under whatever else she does. */
const LASTING = [
  ['angry', MOMENTS.angry.peak],
  ['stressed', MOMENTS.stressed.peak],
  ['sad', (b) => b.mood < 40 && b.vigilance < 80],
  ['yawn', MOMENTS.yawn.peak],
];
const HELD = 0.52; // (how strongly)
const STILL = 0.52; // (a still pose is the middle of its performance)
/** What a real reaction adds at size 1 small, 2 clear, 3 strong: its strength and its share of the full time. */
const SIZES = [, [0.56, 0.6], [0.82, 0.85], [1, 1]];
/** The levels of a feeling at its height: a preview in Settings shows her with them, a reaction moves her towards them. */
export const levelsOf = (expression) =>
  expression === 'surprise'
    ? { ...FEELINGS.curious, play: 96, mood: 90, energy: 90 }
    : FEELINGS[expression];
function towards(bands, expression, weight) {
  const to = levelsOf(expression);
  const mixed = {};
  for (const id of Object.keys(to)) mixed[id] = (bands[id] ?? 50) * (1 - weight) + to[id] * weight;
  return mixed;
}
/** Seconds of rest before a dream may come (it then rests for MOMENTS.dream.cooldown). */
export const DREAM_AFTER = 90;
const acts = Object.fromEntries(
  Object.entries(MOMENTS)
    .filter(([, m]) => m.expression)
    .map(([id, m]) => [m.expression, id])
);
// Silent Settings previews use the same two level channels as a call. Each group
// of syllables has its own stresses and space for a breath. No audio source.
const phrases = {
  listening: [
    [0, 0.21, 0.5],
    [0.26, 0.36, 0.68],
    [0.69, 0.22, 0.28],
    [0.92, 0.42, 0.6],
    [1.86, 0.21, 0.38],
    [2.11, 0.3, 0.65],
    [2.49, 0.18, 0.26],
    [2.7, 0.46, 0.56],
    [3.22, 0.34, 0.32],
  ],
  speaking: [
    [0, 0.28, 0.34],
    [0.33, 0.16, 0.14],
    [0.51, 0.31, 0.37],
    [0.86, 0.19, 0.18],
    [1.16, 0.3, 0.27],
    [1.88, 0.21, 0.28],
    [2.12, 0.14, 0.16],
    [2.3, 0.28, 0.36],
    [2.64, 0.15, 0.13],
    [2.85, 0.22, 0.25],
    [3.12, 0.42, 0.33],
  ],
};
export const durationOf = (name) => (phrases[name] ? 4 : MOMENTS[acts[name]].duration);
export function voicePreview(activity, clock) {
  const phrase = phrases[activity];
  if (!Array.isArray(phrase)) return;
  const start = clock();
  const listening = activity === 'listening';
  const input = { activity, audio: { in: 0, out: 0 } };
  return (reduced) => {
    const seconds = clock() - start;
    let level = 0;
    for (const [onset, length, peak] of phrase) {
      if (seconds < onset) break;
      const phase = (seconds - onset) / length;
      if (phase < 1) {
        // Quick onset, softer release. The expression engine smooths both channels.
        level = Math.max(0.055, peak * Math.min(phase * 5, (1 - phase) * 1.6, 1));
        break;
      }
      // Bridge adjacent syllables like the call meter. Release during a breath.
      level = seconds - onset - length < 0.09 ? 0.055 : 0;
    }
    if (reduced) level = listening ? 0.52 : 0.24;
    input.activity = level ? activity : 'present';
    input.audio[listening ? 'in' : 'out'] = level;
    return input;
  };
}
const ramp = (x, a, b) => smooth(clamp((x - a) / (b - a)));
/** Levels a moment adds at `e` seconds into it. */
export function momentLevels(kind, e) {
  if (kind === 'heart') {
    // burst out, gather into a heart, hold with a slow heartbeat (lub-dub every 1.25 s), then spiral home
    const burst = e < 0.7 ? Math.sin((e / 0.7) * Math.PI) * 0.9 : 0;
    const heart = ramp(e, 0.45, 1.7) * (1 - ramp(e, 6.6, 8.6));
    const t = Math.max(0, e - 1.7) % 1.25;
    const beat =
      (Math.exp(-((t - 0.1) ** 2) / 0.004) + 0.6 * Math.exp(-((t - 0.36) ** 2) / 0.005)) * heart;
    return { heart, beat, spiral: ramp(e, 6.6, 8.6), burst };
  }
  if (kind === 'yawn') return { yawn: ramp(e, 0, 1.6) * (1 - ramp(e, 2.8, 5.4)) };
  if (kind === 'spark') return { spark: ramp(e, 0, 0.2) * (1 - ramp(e, 1.8, 3.2)) };
  if (kind === 'gleam') return { gleam: ramp(e, 0, 0.4) * (1 - ramp(e, 1.6, 3.0)) };
  if (kind === 'whirl') return { whirl: ramp(e, 0, 0.25) * (1 - ramp(e, 0.6, 2.6)) };
  if (kind === 'dream') return { dream: ramp(e, 0, 3) * (1 - ramp(e, 12, 16)) };
  return {};
}

/**
 * Motion styles: the "plug in an animation" slot. Same meaning, different performance.
 * tau scales settling times; spring adds second-order follow-through; anticipate and peak scale gestures;
 * squash lets bodies that can deform squash and stretch; alien adds phase-shifted, irrational rhythm;
 * rhythm scales the speed of cyclic body motion (speech, tremor, shake).
 */
export const MOTION = {
  fluid: {
    tau: 1.25,
    spring: 0,
    damping: 1,
    anticipate: 1.15,
    peak: 0.85,
    overshoot: 0,
    squash: 0,
    alien: 0,
    flow: 0.9,
    rhythm: 0.85,
  },
  spring: {
    tau: 0.85,
    spring: 1,
    damping: 0.55,
    anticipate: 1,
    peak: 1,
    overshoot: 0.22,
    squash: 0.35,
    alien: 0,
    flow: 1,
    rhythm: 1,
  },
  cartoon: {
    tau: 0.6,
    spring: 1,
    damping: 0.42,
    anticipate: 1.6,
    peak: 1.25,
    overshoot: 0.38,
    squash: 1,
    alien: 0,
    flow: 1.1,
    rhythm: 1.15,
  },
  alien: {
    tau: 1.05,
    spring: 0,
    damping: 1,
    anticipate: 1,
    peak: 1,
    overshoot: 0.1,
    squash: 0.2,
    alien: 1,
    flow: 1.25,
    rhythm: 0.75,
  },
};

const SPRING_CHANNELS = new Set(['attnX', 'attnY', 'lift', 'openness']);

/** Map Light's nine bands (0–100) to affect. Tension counts from vigilance's own natural level. */
export function affect(bands = {}) {
  const n = (k) => clamp((bands[k] ?? 50) / 100);
  const energy = clamp(0.55 * n('energy') + 0.25 * n('drive') + 0.2 * n('play'));
  // Care and connection warm a mood that is not low. They never hide one that is.
  const warmth = (n('care') + n('connection') - 1) * 0.2;
  const valence = clamp((n('mood') - 0.5) * 1.6 + warmth * clamp((n('mood') - 0.3) / 0.2), -1, 1);
  const tension = clamp((n('vigilance') - 0.6) / 0.4);
  return {
    energy,
    arousal: energy * 2 - 1,
    valence,
    tension,
    openness: n('openness'),
    play: n('play'),
    curiosity: n('curiosity'),
    care: n('care'),
    connection: n('connection'),
    drive: n('drive'),
  };
}

/** Targets for every channel from the State slot alone. `t` (seconds) only drives cyclic scanning. */
export function targetsFor(state, t = 0) {
  const f = affect(state.bands);
  const act = ACTIVITY[state.activity] ?? ACTIVITY.present;
  const T = {};
  for (const [k, [, , d]] of Object.entries(CHANNELS)) T[k] = d;
  Object.assign(T, act);
  const rest = act.rest ?? 0;
  const p = PARTICIPATION.find((x) => x.id === state.participation) ?? PARTICIPATION[0];
  T.energy = f.energy;
  T.valence = f.valence;
  T.tension = clamp((act.tension ?? 0) + f.tension * 0.9 * (1 - rest * 0.7));
  T.openness = clamp(act.openness * 0.7 + f.openness * 0.3 + f.valence * 0.08);
  T.coherence = clamp(act.coherence - f.tension * 0.35 + Math.max(0, f.valence) * 0.06);
  // care deepens and slows the breath; connection turns the soul towards you
  T.breathRate = clamp(
    act.breathRate * (0.75 + f.energy * 0.6) * (1 + f.tension * 0.35) * (1 - (f.care - 0.6) * 0.25),
    0.05,
    0.7
  );
  T.breathDepth = clamp(act.breathDepth + (f.care - 0.6) * 0.3);
  T.lift = clamp((act.lift ?? 0) + f.valence * 0.35 + (f.energy - 0.5) * 0.2 - rest * 0.15, -1, 1);
  T.light = clamp(act.light * (0.8 + f.energy * 0.3) + f.valence * 0.06);
  T.play = f.play;
  const distress = Math.max(0, -f.valence) * (1 - rest);
  T.joy = Math.max(0, f.valence) * (1 - rest);
  T.anger = clamp(distress * clamp((f.tension - 0.35) / 0.45));
  T.sorrow = clamp(distress - T.anger);
  T.hush = p.hush;
  T.turn = p.turn ?? 1;
  T.drift = p.drift ?? 0;
  T.inner = p.inner ?? 0;
  // love: care and connection both near their top
  T.love = clamp((Math.min(f.care, f.connection) - 0.8) / 0.2);
  // play above its nature becomes motion, not only colour: a small hop and sway that every body shows
  // listening only never hops: it sits still, like a fly on the wall
  T.bounce = clamp((f.play - 0.5) / 0.5) * (1 - rest) * (1 - p.hush);
  const [L, A, B] = soulColour({
    valence: f.valence,
    arousal: f.arousal,
    play: f.play,
    curiosity: f.curiosity,
    care: f.care,
    tension: f.tension,
    // Closeness lasts for hours. Its red takes the whole face only where she is fully expressive too (a moment of love,
    // or a nature that rests there); otherwise a few kind words would leave her red, which reads as anger.
    love: T.love * clamp((f.openness - 0.8) / 0.04),
  });
  const muted = 1 - rest * 0.35;
  [T.colL, T.colA, T.colB] = clearOfTan([L, A * muted, B * muted]);

  const a = state.attention ?? {};
  if ((a.strength ?? 0) > 0.01) {
    T.attnX = clamp(a.x ?? 0, -1, 1);
    T.attnY = clamp(a.y ?? 0, -1, 1);
    T.attnStrength = Math.max(T.attnStrength * 0.6, clamp(a.strength));
  } else {
    T.attnX = 0;
    T.attnY = 0;
  }
  if (act.scan) {
    T.attnX = Math.sin(t * 0.9) * 0.75;
    T.attnY = Math.sin(t * 0.53) * 0.25;
  }
  // listening only leans in: it attends more, and (in the flow clock and the bodies) moves more quietly
  T.attnStrength = clamp(T.attnStrength + (f.connection - 0.5) * 0.45 + p.hush * 0.15);
  T.speak = p.speaks ? clamp(state.audio?.out ?? 0) : 0;
  T.hear = clamp(state.audio?.in ?? 0);
  T.work = clamp(Math.max(act.work ?? 0, state.workload ?? 0));
  return T;
}

const smooth = (x) => x * x * (3 - 2 * x);

/**
 * Deltas a gesture adds at `elapsed` seconds, or null once it has settled. With reduced motion the timing
 * stays and the size halves (so peak speed drops too), and there is no shake.
 */
export function gestureDeltas(kind, elapsed, style = MOTION.fluid, reduced = false) {
  const g = GESTURES[kind];
  if (!g) return null;
  const prep = g.prepare * style.anticipate;
  const act = g.act * (style.alien ? 1.3 : 1);
  const settle = g.settle;
  const amp = (reduced ? 0.5 : 1) * style.peak;
  if (elapsed >= prep + act + settle) return null;
  const out = {};
  const keys = new Set([...Object.keys(g.pre), ...Object.keys(g.peak)]);
  for (const key of keys) {
    if (reduced && key === 'shake') continue;
    const pre = (g.pre[key] ?? 0) * style.anticipate * (reduced ? 0.5 : 1);
    const peak = (g.peak[key] ?? 0) * amp;
    let v;
    if (elapsed < prep) v = pre * smooth(elapsed / prep);
    else if (elapsed < prep + act) v = pre + (peak - pre) * smooth((elapsed - prep) / act);
    else {
      const s = (elapsed - prep - act) / settle;
      const wobble = style.overshoot * Math.sin(s * Math.PI * 2.5) * (1 - s);
      v = peak * (1 - smooth(s)) - peak * wobble;
    }
    out[key] = v;
  }
  if (style.alien && kind !== 'shift')
    out.hueShift = 38 * Math.sin(Math.min(1, elapsed / (prep + act)) * Math.PI) * amp;
  return out;
}

/**
 * The live expression. step() returns one frame: smoothed channels plus gesture deltas, a shared breath
 * phase and a flow clock that speeds up with energy (so motion speed never jumps).
 */
export function createExpression({ motion = 'fluid', reduced = false } = {}) {
  const base = {};
  const vel = {};
  for (const [k, [, , d]] of Object.entries(CHANNELS)) {
    base[k] = d;
    vel[k] = 0;
  }
  const gestures = [];
  let style = MOTION[motion] ?? MOTION.fluid;
  let motionId = MOTION[motion] ? motion : 'fluid';
  let now = 0;
  let breathPhase = 0;
  let flow = 0;
  let hueWay = 0;
  let restFor = 0;
  let spin = 0;
  const moments = [];
  let lasting, posed;
  const takes = new Map();
  let sample;
  // Make the signature pose discoverable, then shuffle pairs. Sample the inflection
  // just once per performance. Never roll a new value on a repaint.
  function take(kind, body) {
    const key = body + '/' + kind;
    const pair = takes.get(key) ?? [0, 1];
    if (!pair.length) {
      const first = Number(Math.random() < 0.5);
      pair.push(first, 1 - first);
    }
    const variant = pair.shift();
    takes.set(key, pair);
    return { kind, variant, inflection: 0.86 + Math.random() * 0.28 };
  }
  const restUntil = {};
  const atPeak = {};
  const frame = {
    ...base,
    breath: 0,
    pulse: 0,
    shake: 0,
    hueShift: 0,
    flow: 0,
    spin: 0,
    t: 0,
    squash: 0,
    alien: 0,
    rhythm: 1,
    motion: motionId,
    reduced,
    burst: 0,
    heart: 0,
    beat: 0,
    spiral: 0,
    yawn: 0,
    spark: 0,
    gleam: 0,
  };
  /** One moment at a time. A feeling's own moment waits for the one playing to end; the lab's (prompted) replaces it. */
  function startMoment(kind, prompted = true, dir = 1, body) {
    if (reduced || !MOMENTS[kind] || (restUntil[kind] ?? -1) > now) return false;
    if (moments.length && !prompted) return false;
    moments.length = 0;
    moments.push({ ...take(kind, body), t0: now, dir: Math.sign(dir) || 1 });
    restUntil[kind] = now + MOMENTS[kind].cooldown;
    return true;
  }

  return {
    frame,
    get rehearsing() {
      return !!sample;
    },
    get animating() {
      return !!sample || gestures.length > 0 || moments.length > 0;
    },
    get motion() {
      return motionId;
    },
    setMotion(id) {
      if (!MOTION[id]) return;
      style = MOTION[id];
      motionId = id;
      for (const k of Object.keys(vel)) vel[k] = 0;
    },
    setReduced(value) {
      reduced = !!value;
      posed = undefined;
      if (reduced) {
        gestures.length = 0;
        moments.length = 0;
      }
    },
    rehearse(name, body, clock = () => now) {
      const kind = acts[name];
      if (!kind) return;
      // Use the host's monotonic clock through a scroll or a late frame. Returning
      // to the preview should show the landing at the same time as its Stop button.
      const start = clock();
      sample = { ...take(kind, body), elapsed: () => clock() - start };
      return { variant: sample.variant, elapsed: sample.elapsed };
    },
    react(kind) {
      if (reduced || !GESTURES[kind]) return false;
      if (kind === 'surprise') startMoment('surprise');
      if (kind === 'shift') {
        for (let i = gestures.length - 1; i >= 0; i--)
          if (gestures[i].kind === 'shift') gestures.splice(i, 1);
      }
      if (gestures.length >= 4) gestures.shift();
      gestures.push({ kind, t0: now });
      return true;
    },
    /**
     * What she really feels, as it happens (call/soul.py). It replaces what plays, and neither work nor a rest holds it
     * back. Under Reduce Motion: one still pose, until the host clears it.
     */
    feel(kind, size = 2, body) {
      if (!MOMENTS[kind]?.expression || !SIZES[size]) return false;
      const [strength, share] = SIZES[size];
      // (a sadness that shows is already more than a sigh: the sound in it never cuts it short)
      if (kind === 'sigh' && (posed ?? (moments[0]?.felt && moments[0]))?.kind === 'sad')
        return false;
      if (reduced) {
        posed = { kind, strength };
        return true;
      }
      // The same one again while it still shows (her Feelings, then her own laugh): it goes on, at the greater size.
      const on = moments[0];
      if (on?.felt && on.kind === kind && now - on.t0 < on.duration * 0.6) {
        on.strength = Math.max(on.strength, strength);
        return true;
      }
      moments.length = 0;
      moments.push({
        ...take(kind, body),
        t0: now,
        dir: 1,
        felt: true,
        strength,
        duration: MOMENTS[kind].duration * share,
      });
      restUntil[kind] = now + MOMENTS[kind].cooldown; // (the same one never starts by itself right after)
      if (kind === 'surprise') gestures.push({ kind, t0: now });
      return true;
    },
    get active() {
      return gestures.map((g) => g.kind);
    },
    /** End every gesture and moment now (the lab and QA); their rests (cooldowns) remain unless `rests` is true (QA). */
    clear(rests = false) {
      sample = posed = undefined;
      gestures.length = 0;
      moments.length = 0;
      if (rests) {
        for (const k of Object.keys(restUntil)) delete restUntil[k];
        for (const k of Object.keys(atPeak)) delete atPeak[k];
      }
    },
    /** Start a moment now (rehearsals and the lab); a moment at rest says no. */
    moment: startMoment,
    get moments() {
      return moments.map((m) => m.kind);
    },
    step(state, dt) {
      const d = reduced ? 0 : clamp(dt, 0, 0.1);
      now += d;
      // What she feels colours every body: while it shows, her levels move towards that feeling's own. Nearly all the
      // way, also when it is small or lasts: half way, a low mood with some energy left is plum, not blue. How small
      // or how soft it is, the pose says.
      const quiet = state.participation === 'listen' || state.activity === 'resting';
      if (quiet && moments[0]?.felt) moments.length = gestures.length = 0;
      const low = sample ? undefined : LASTING.find(([, holds]) => holds(state.bands ?? {}))?.[0];
      if (lasting?.kind !== low)
        lasting = low && { ...take(low, state.body), kind: low, strength: HELD, shown: 0 };
      const real = posed ?? moments.find((m) => m.felt && now - m.t0 < m.duration * 0.76);
      const shows = sample || quiet ? undefined : (real ?? lasting);
      const felt = shows
        ? towards(
            state.bands ?? {},
            MOMENTS[shows.kind].expression,
            (4 + (shows.strength ?? 1)) / 5
          )
        : state.bands;
      const T = targetsFor({ ...state, bands: felt }, now);
      const own = state.body === 'field' && OWN[(sample ?? shows)?.kind];
      if (own) [T.colL, T.colA, T.colB] = own;
      // Keep activity and colour current in a still pose. Repainting the same state must not
      // advance a breath, a turn, or a queued surprise when Reduce Motion is enabled.
      if (reduced) Object.assign(base, T, { breathDepth: 0 });
      for (const [k, [lo, hi, , tau]] of Object.entries(CHANNELS)) {
        if (k === 'colA' || k === 'colB') continue; // the hue moves as one colour, below
        const target = T[k];
        if (style.spring && SPRING_CHANNELS.has(k)) {
          // second-order follow-through; sub-stepped so a long frame can never go unstable
          const w = (2 * Math.PI) / (tau * style.tau * 2.2);
          const n = Math.max(1, Math.ceil((w * d) / 0.25));
          const h = d / n;
          for (let i = 0; i < n; i++) {
            vel[k] += (w * w * (target - base[k]) - 2 * style.damping * w * vel[k]) * h;
            base[k] += vel[k] * h;
          }
          if (base[k] < lo || base[k] > hi) {
            base[k] = clamp(base[k], lo, hi);
            vel[k] = 0;
          }
          continue;
        }
        // Follow a hand promptly. Keep the slower release and the natural breath.
        const tracking =
          state.attention?.strength > 0.01 &&
          (k === 'attnX' || k === 'attnY' || k === 'attnStrength');
        base[k] += (target - base[k]) * (1 - Math.exp(-d / (tracking ? 0.07 : tau * style.tau)));
      }
      // colour changes as one colour: round the hue circle at its own chroma, never straight through the grey middle,
      // where a change from aqua to gold passed as beige (#c6c19e)
      {
        const kc = 1 - Math.exp(-d / ((own ? 0.2 : CHANNELS.colA[3]) * style.tau));
        // the hue turns quickly and the intensity follows at its own pace, so in-between hues (lime on the way from
        // aqua to gold) flash past instead of lingering
        const kh = 1 - Math.exp(-d / ((own ? 0.1 : 0.32) * style.tau));
        const c0 = Math.hypot(base.colA, base.colB);
        const c1 = Math.hypot(T.colA, T.colB);
        if (c0 < 0.02 || c1 < 0.02) {
          base.colA += (T.colA - base.colA) * kc;
          base.colB += (T.colB - base.colB) * kc;
        } else {
          const h0 = Math.atan2(base.colB, base.colA);
          let dh = ((Math.atan2(T.colB, T.colA) - h0 + 3 * Math.PI) % (2 * Math.PI)) - Math.PI;
          // near-opposite hues: keep the way already taken, so a wavering target cannot reverse the sweep
          if (Math.abs(dh) > 0.92 * Math.PI && hueWay && Math.sign(dh) !== hueWay)
            dh += hueWay * 2 * Math.PI;
          if (Math.abs(dh) > 1e-4) hueWay = Math.sign(dh);
          const h = h0 + dh * kh;
          const c = c0 + (c1 - c0) * kc;
          base.colA = c * Math.cos(h);
          base.colB = c * Math.sin(h);
        }
      }
      breathPhase += d * Math.PI * 2 * base.breathRate;
      const alienBreath = style.alien ? 0.32 * Math.sin(breathPhase * 1.618 + 1.3) : 0;
      const dFlow =
        d *
        (0.35 + base.energy * 1.1 + base.tension * 0.6) *
        style.flow *
        (reduced ? 0.2 : 1) *
        (1 - base.hush * 0.4);
      flow += dFlow;
      // it turns only while it takes part fully; wing and listening only hold their heading (no jump: spin is integrated)
      spin += dFlow * 0.11 * base.turn;

      // a feeling reaching its peak sets off its moment, once on the way up
      const bands = state.bands ?? {};
      restFor = state.activity === 'resting' ? restFor + d : 0;
      if (restFor > DREAM_AFTER && !moments.length) startMoment('dream', false);
      for (const [kind, m] of Object.entries(MOMENTS)) {
        if (sample || !m.peak || state.participation !== 'talk') continue;
        const at = m.peak(bands);
        // once per time at the peak, as soon as nothing else plays and it is not at work
        if (!at) atPeak[kind] = false;
        else if (
          !atPeak[kind] &&
          !BUSY_ACTIVITIES.has(state.activity) &&
          startMoment(kind, false, 1, state.body)
        )
          atPeak[kind] = true;
      }

      const sum = {
        pulse: 0,
        shake: 0,
        lift: 0,
        light: 0,
        sat: 0,
        gap: 0,
        coherence: 0,
        hueShift: 0,
        burst: 0,
        toward: 0,
        startle: 0,
      };
      const elapsed = sample && (reduced ? MOMENTS[sample.kind].duration * 0.52 : sample.elapsed());
      if (sample?.kind === 'surprise') {
        if (reduced) sum.burst = 0.8;
        else Object.assign(sum, gestureDeltas('surprise', elapsed, style));
      }
      for (let i = gestures.length - 1; i >= 0; i--) {
        const deltas = gestureDeltas(gestures[i].kind, now - gestures[i].t0, style, reduced);
        if (!deltas) {
          gestures.splice(i, 1);
          continue;
        }
        for (const [k, v] of Object.entries(deltas)) sum[k] = (sum[k] ?? 0) + v;
      }

      const lv = { heart: 0, beat: 0, spiral: 0, yawn: 0, spark: 0, gleam: 0, whirl: 0, dream: 0 };
      // At a peak, a still silhouette can express the same feeling without a pulse or a jump.
      let still;
      if (reduced && !sample && state.participation === 'talk') {
        const kind = Object.keys(MOMENTS).find(
          (k) => MOMENTS[k].expression && MOMENTS[k].peak?.(bands)
        );
        if (kind) still = { kind };
        if (MOMENTS.heart.peak(bands)) lv.heart = 1;
        else if (MOMENTS.yawn.peak(bands)) lv.yawn = 1;
        else if (MOMENTS.spark.peak(bands)) lv.spark = 1;
      }
      let whirlDir = 1;
      // A rehearsal has its own lifespan and never changes the conversation's cooldowns.
      if (sample) {
        const { burst, ...levels } = momentLevels(sample.kind, elapsed);
        if (burst) sum.burst += burst;
        Object.assign(lv, levels);
      }
      for (let i = moments.length - 1; i >= 0; i--) {
        const e = now - moments[i].t0;
        if (moments[i].kind === 'whirl') whirlDir = moments[i].dir;
        if (e > (moments[i].duration ?? MOMENTS[moments[i].kind].duration)) {
          moments.splice(i, 1);
          continue;
        }
        const full =
          e *
          (MOMENTS[moments[i].kind].duration /
            (moments[i].duration ?? MOMENTS[moments[i].kind].duration));
        for (const [k, v] of Object.entries(momentLevels(moments[i].kind, full))) {
          if (k === 'burst') sum.burst += v;
          else lv[k] = Math.max(lv[k], v);
        }
      }

      // a whirl spins it with the hand that drew the circle; a dream wanders its hue and lets light flow inside
      if (T.turn) spin += d * lv.whirl * 4.2 * whirlDir;
      sum.hueShift += lv.dream * 38 * Math.sin(now * 0.31);
      Object.assign(frame, base);
      frame.inner = Math.max(base.inner, lv.dream * 0.8);
      frame.breath = (Math.sin(breathPhase) + alienBreath) * base.breathDepth;
      frame.pulse = sum.pulse;
      frame.shake = clamp(sum.shake);
      frame.lift = clamp(base.lift + sum.lift, -1, 1);
      frame.light = clamp(base.light + sum.light);
      frame.gap = clamp(base.gap + sum.gap);
      frame.coherence = clamp(base.coherence + sum.coherence);
      frame.hueShift = sum.hueShift;
      // a reaction can intensify or drain colour (chroma) and, in alien motion, turn it briefly
      const [cl, ca, cb] = rotateLab(
        [base.colL, base.colA * (1 + sum.sat), base.colB * (1 + sum.sat)],
        sum.hueShift
      );
      frame.colL = cl;
      frame.colA = ca;
      frame.colB = cb;
      // while the little heart holds, the body round it warms to a romantic rose (the heart itself is the deep wine)
      if (lv.heart > 0.001)
        [frame.colL, frame.colA, frame.colB] = mixKeep([cl, ca, cb], LOVE, lv.heart * 0.6, 0);
      [frame.colL, frame.colA, frame.colB] = clearOfTan([frame.colL, frame.colA, frame.colB]);
      Object.assign(frame, lv);
      frame.burst = clamp(sum.burst) * (reduced ? 0.5 : 1);
      frame.toward = clamp(sum.toward, -1, 1) * (reduced ? 0.3 : 1);
      // a surprise itself (only a surprise), for bodies that answer it with something of their own (the tree's birds)
      frame.startle = clamp(sum.startle);
      frame.spin = spin;
      frame.flow = flow;
      frame.t = now;
      frame.squash = style.squash;
      frame.alien = style.alien;
      frame.rhythm = style.rhythm * (reduced ? 0.5 : 1);
      frame.motion = motionId;
      frame.reduced = reduced;
      frame.bands = felt;
      // Hers in Talk and in Wing. Listening only sits still. Under a passing one, a hard feeling that lasts stays.
      const playing = state.participation === 'talk' || moments[0]?.felt ? moments[0] : undefined;
      const act =
        sample ?? (quiet ? undefined : posed) ?? still ?? playing ?? (quiet ? undefined : lasting);
      const held = act && act === lasting && !reduced;
      // A reaction of the kind that lasts anyway (a sigh in a low hour) rises out of that look and falls back into it.
      const same =
        !held &&
        !reduced &&
        lasting &&
        MOMENTS[act?.kind]?.expression === MOMENTS[lasting.kind].expression;
      if (same) lasting.variant = act.variant;
      // Its performance goes round slowly, so it lives (the leaves fall, a tear runs), and it comes in softly.
      if (lasting)
        lasting.shown = held ? lasting.shown + d : same ? Math.min(lasting.shown + d, 1.5) : 0;
      frame.expression = act ? (MOMENTS[act.kind].expression ?? null) : null;
      frame.variant = act?.variant ?? 0;
      frame.inflection = reduced ? 1 : (act?.inflection ?? 1);
      const phase = act
        ? reduced
          ? STILL
          : held
            ? (act.shown / (MOMENTS[act.kind].duration * 3)) % 1
            : clamp((elapsed ?? now - act.t0) / (act.duration ?? MOMENTS[act.kind].duration))
        : 0;
      frame.phase = phase;
      const passing = ramp(phase, 0, 0.14) * (1 - ramp(phase, 0.76, 1)) * (act?.strength ?? 1);
      const accent = held
        ? HELD * ramp(act.shown, 0, 1.5)
        : Math.max(same ? HELD * ramp(lasting.shown, 0, 1.5) : 0, passing);
      frame.accent = accent;
      frame.sigh = act?.kind === 'sigh' ? passing : 0;
      if (frame.expression && !reduced) {
        // A short upbeat and a softer answer carry through even on abstract bodies.
        const alt = frame.variant;
        const beat = Math.sin((phase * (alt ? 4 : 3) + 0.1) * Math.PI);
        const weight = accent * frame.inflection;
        switch (frame.expression) {
          case 'laugh':
            frame.bounce += weight * 0.34;
            frame.pulse += weight * Math.abs(beat) * 0.48;
            frame.lift += weight * (0.16 + 0.1 * beat);
            break;
          case 'sad':
            frame.lift -= weight * (alt ? 0.42 : 0.28);
            frame.light *= 1 - weight * 0.2;
            break;
          case 'angry':
            frame.pulse += weight * (alt ? Math.max(0, beat) * 0.34 : 0.22);
            frame.tension = clamp(frame.tension + weight * 0.2);
            break;
          case 'energized':
            if (alt) {
              frame.pulse += weight * 0.44 * Math.max(0, beat);
              frame.lift += weight * 0.23 * beat;
            }
            break;
          case 'surprise':
            if (alt) frame.lift += weight * beat * 0.23;
            break;
          case 'tired':
            if (alt) frame.lift -= weight * (0.14 + 0.12 * beat);
            break;
          case 'stressed':
            frame.shake = clamp(frame.shake + weight * (alt ? 0.08 : Math.abs(beat) * 0.16));
            break;
          case 'love':
            if (alt) frame.lift += weight * beat * 0.12;
            break;
        }
        frame.lift = clamp(frame.lift, -1, 1);
      }
      return frame;
    },
  };
}
