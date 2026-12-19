import { FACE_STATE_BY_ID } from './face-states.js';

const TAU = Math.PI * 2;
const clamp = (value, min, max) => Math.max(min, Math.min(max, value));
const smooth = (value) => {
  const t = clamp(value, 0, 1);
  return t * t * (3 - 2 * t);
};

/** Authored performance, never a classifier of text, people or backend intent.
 * Rocky/Roz: carry character in the whole body; Ava: controlled organic motion;
 * Her: leave room for the human; Yang: revisit a layer while retaining an anchor.
 * These transfers and timings are design hypotheses, not recognition results.
 * Study owns material; activity owns attention, topology and a finite gesture.
 * Material and breath clocks survive transitions. The camera does not move. */
const performances = {
  present: { drift: 0.38, breath: 6.8, amplitude: 0.021, release: 0.46, trace: 0.03 },
  listening: { drift: 0.19, breath: 7.2, amplitude: 0.017, release: 0.3, trace: 0.02 },
  thinking: { drift: 0.3, breath: 7.7, amplitude: 0.016, release: 0.63, trace: 0.07 },
  searching: { drift: 0.42, breath: 7.4, amplitude: 0.018, release: 0.58, trace: 0.08 },
  speaking: { drift: 0.24, breath: 6.3, amplitude: 0.017, release: 0.14, trace: 0.02 },
  working: { drift: 0.72, breath: 5.7, amplitude: 0.021, release: 0.78, trace: 0.19 },
  remembering: { drift: 0.24, breath: 8.2, amplitude: 0.019, release: 0.52, trace: 0.06 },
  reflecting: { drift: 0.13, breath: 8.9, amplitude: 0.015, release: 0.34, trace: 0.02 },
  observing: { drift: 0.16, breath: 7.5, amplitude: 0.014, release: 0.31, trace: 0.02 },
  waiting: { drift: 0.1, breath: 8.6, amplitude: 0.016, release: 0.28, trace: 0.01 },
  resting: { drift: 0.08, breath: 10.2, amplitude: 0.013, release: 0.23, trace: 0 },
  degraded: { drift: 0.12, breath: 8.4, amplitude: 0.014, release: 0.32, trace: 0.01 },
};
export const ACTIVITY_PERFORMANCES = Object.freeze(
  Object.fromEntries(Object.entries(performances).map(([id, value]) => [id, Object.freeze(value)]))
);

/** One finite episode. Progress can briefly anticipate and overshoot; the field
 * blends from its actual interrupted particles, never from an old canned pose.
 * Repeating a state does not reset this clock. Audio is a separate input. */
export function sampleActivityPerformance(activity, elapsed = Infinity) {
  if (!Object.hasOwn(FACE_STATE_BY_ID, activity)) return null;
  const motion = FACE_STATE_BY_ID[activity].motion;
  const { prepare, act, settle, anticipation, overshoot } = motion;
  const duration = prepare + act + settle;
  const time = Number.isNaN(elapsed) ? duration : Math.max(0, elapsed);
  let phase = 'hold',
    progress = 1,
    gesture = 0;
  if (time < prepare) {
    phase = 'prepare';
    const t = smooth(time / prepare);
    progress = -anticipation * t;
    gesture = -0.16 * t;
  } else if (time < prepare + act) {
    phase = 'act';
    const t = smooth((time - prepare) / act);
    progress = -anticipation + (1 + overshoot + anticipation) * t;
    gesture = Math.sin(t * Math.PI);
  } else if (time < duration) {
    phase = 'settle';
    const t = smooth((time - prepare - act) / settle);
    progress = 1 + overshoot * (1 - t);
  }
  return { ...ACTIVITY_PERFORMANCES[activity], activity, phase, progress, gesture, duration };
}

/** Deform one stable material point. No allocation besides the returned vector;
 * the caller samples performance once per integration step, not per particle.
 * Reduced motion keeps authored poses; silent speech keeps its intact material.
 * A selected activity denotes an explicit host state or Soul lab fixture only. */
export function performActivityPoint(
  point,
  u,
  v,
  performance,
  audio = 0,
  signalPhase = 0,
  waveCoordinate = u
) {
  let [x, y, z] = point;
  const { activity, gesture } = performance;
  const group = Math.floor(v * 24) % 3;
  const side = group - 1;
  const reach = Math.abs(u - 0.5) * 2;
  const inner = Math.sin(u * Math.PI);
  const signal = Number.isFinite(audio) ? clamp(audio, 0, 1) : 0;

  switch (activity) {
    case 'present':
      // A clear central anchor and open ends; no toroidal hole or orbiting camera.
      x += 0.025 * Math.sin(y * 3) * inner;
      y -= gesture * 0.025 * inner;
      break;
    case 'listening':
      // A shallow receiving cup: rims open toward input, inner material yields.
      x = x * 1.1 + Math.sign(x) * reach * 0.065;
      y = y * 0.9 - x * x * 0.22 + 0.06;
      z = z * 0.48 + Math.abs(x) * 0.19 - inner * 0.08;
      y -= gesture * 0.08 * reach;
      z += signal * 0.045 * inner;
      break;
    case 'thinking': {
      // Counter-folds gather into depth around an intact, held center.
      const turn = y * 1.35 + side * 0.23;
      const px = x * 0.64,
        pz = z * 0.95;
      x = px * Math.cos(turn) - pz * Math.sin(turn);
      z = px * Math.sin(turn) + pz * Math.cos(turn);
      y = y * 0.8 + side * 0.055 * inner;
      x *= 1 - gesture * 0.12 * inner;
      z += side * 0.08 * inner;
      break;
    }
    case 'searching': {
      // Explore a surrounding field while keeping an anchor. Outward rays
      // alternate with return paths; searching does not invent found results.
      const strand = Math.floor(v * 24),
        heading = (Math.floor(strand / 4) * TAU) / 6;
      if (strand % 4 === 0) {
        x *= 0.42;
        y *= 0.44;
        z *= 0.48;
        break;
      }
      const radius = 0.16 + u * 0.81;
      const turn = heading + 0.37 * Math.sin(signalPhase * 0.31 + u * 1.8);
      x = x * 0.28 + Math.cos(turn) * radius * 0.72;
      y = y * 0.28 + Math.sin(turn) * radius * 0.68;
      z = z * 0.4 + 0.15 * Math.sin(u * Math.PI + heading);
      break;
    }
    case 'speaking': {
      // Sound pressure follows material coordinates. Each crest crosses the
      // actual weave/cluster; there is no opening or separate decorative ring.
      // Speaking is a small local pressure wave, not a whole-body push.
      const carrier = signalPhase * 4.6 - waveCoordinate * TAU * 1.65;
      const envelope = 0.35 + 0.65 * Math.sin(u * Math.PI) ** 2;
      const pressure = signal * 0.064 * envelope;
      const radius = Math.hypot(x, y, z) || 1;
      const wave = pressure * Math.sin(carrier);
      x += wave * ((x / radius) * 0.64 + 0.12);
      z += wave * ((z / radius) * 0.6 + 0.12);
      y += wave * ((y / radius) * 0.36 + 0.04);
      break;
    }
    case 'working': {
      // Three linked headings, not an invented worker count or progress meter.
      const angle = (group * TAU) / 3 - Math.PI / 2;
      const branch = 0.13 + 0.21 * reach;
      x = x * 0.64 + Math.cos(angle) * branch * (1 + gesture * 0.22);
      y = y * 0.68 + Math.sin(angle) * branch;
      z = z * 0.68 + side * 0.1 * inner;
      break;
    }
    case 'remembering': {
      const strand = Math.floor(v * 24);
      if (strand % 4 < 2) {
        // The present stays anchored while connections explore beyond it.
        x *= 0.52;
        y *= 0.54;
        z *= 0.56;
        break;
      }
      const heading = (Math.floor(strand / 4) * TAU) / 6 + 0.24;
      const loose = strand % 4 === 3;
      // Motes follow a closed path: dim outward, luminous on the inward leg.
      // No particle respawn, wrap discontinuity or invented memory count.
      const phase = u * TAU + signalPhase * 0.64;
      const distance = loose ? 0.5 - 0.5 * Math.cos(phase) : u;
      const reachNow = 0.87 + 0.1 * Math.sin(signalPhase * 0.64 + heading);
      const radius = 0.1 + distance * reachNow;
      const bend = 0.38 * Math.sin(distance * Math.PI);
      const angle = heading + bend;
      const tx = Math.cos(angle) * radius;
      const ty = Math.sin(angle) * radius * 0.8;
      const tz = 0.15 * Math.sin(distance * Math.PI + heading);
      x = x * 0.1 + tx * 0.9;
      y = y * 0.1 + ty * 0.9;
      z = z * 0.18 + tz;
      break;
    }
    case 'reflecting': {
      // Two facing folds with a low center: a relation, not a thinking spiral.
      const fold = group === 0 ? -1 : 1;
      x = x * 0.79 + fold * 0.105 * inner;
      y = y * 0.65 + 0.12 + Math.abs(x) * 0.08;
      z = z * 0.53 - fold * x * 0.3 - gesture * 0.07 * inner;
      break;
    }
    case 'observing':
      // Forward-oriented shallow fan. Eye/capture permission stays independent.
      x = x * 1.12 + y * 0.13;
      y = y * 0.91 - 0.06;
      z = z * 0.24 + 0.18 * inner + gesture * 0.055 * reach;
      break;
    case 'waiting':
      // Hold an empty opening on one side without repeated beckoning.
      x = x * 0.77 - 0.09 + 0.15 * y * y;
      y = y * 0.98;
      z = z * 0.52 + Math.sign(x) * 0.1 * inner;
      x -= gesture * 0.035 * inner;
      break;
    case 'resting': {
      // Ends come home into a soft, held volume. Rest is release of tension,
      // not vertical compression. Material survives within the resting weave.
      const latitude = (u - 0.5) * Math.PI * 0.84 + 0.08 * Math.sin(v * TAU);
      const longitude = v * TAU + 0.34 * Math.sin(latitude);
      const breadth = Math.cos(latitude);
      const rx = 0.68 * breadth * Math.cos(longitude) + 0.08 * Math.sin(latitude);
      const ry = 0.43 * Math.sin(latitude) + 0.1 + 0.05 * breadth * Math.cos(longitude);
      const rz = 0.5 * breadth * Math.sin(longitude);
      x = x * 0.28 + rx * 0.72;
      y = y * 0.28 + ry * 0.72;
      z = z * 0.28 + rz * 0.72;
      break;
    }
    case 'degraded': {
      // One unresolved relation beside a viable anchor; no panic or sad face.
      const interrupted = group === 0;
      x = x * 0.65 - 0.1 + (interrupted ? 0.26 : -0.025) * inner;
      y = y * 0.77 + (interrupted ? 0.14 : -0.035) * inner;
      z = z * 0.55 + (interrupted ? -0.23 : 0.035) * inner;
      x -= gesture * 0.065 * inner;
      break;
    }
  }
  return [x, y, z];
}

/** Light follows the same material coordinates as motion. Bounded, stateless,
 * audio-gated for speech; recall is an explicit activity, never inferred data. */
export function activityLight(
  activity,
  index,
  time,
  audio = 0,
  waveCoordinate = (index % 64) / 63
) {
  const u = (index % 64) / 63,
    strand = Math.floor(index / 64);
  if (activity === 'speaking') {
    const level = Number.isFinite(audio) ? clamp(audio, 0, 1) : 0;
    // A broad, soft crest has continuous shoulders. The host owns the signal;
    // this material carrier never invents syllables or continues after silence.
    return level * (0.5 + 0.5 * Math.cos(time * 4.6 - waveCoordinate * TAU * 1.65)) ** 3;
  }
  if (activity === 'searching')
    return 0.6 * Math.max(0, Math.cos(time * 0.75 - u * TAU + Math.floor(strand / 4) * 0.7)) ** 8;
  if (activity === 'remembering') {
    if (strand % 4 === 3) return Math.max(0, -Math.sin(u * TAU + time * 0.64));
    if (strand % 4 === 2) return 0.5 * Math.max(0, Math.cos(time * 0.64 + u * TAU)) ** 8;
  }
  return 0;
}
export function connectsActivityStrand(activity, index) {
  return activity !== 'remembering' || Math.floor(index / 64) % 4 !== 3;
}
