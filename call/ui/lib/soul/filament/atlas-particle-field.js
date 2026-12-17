import { performActivityPoint, sampleActivityPerformance } from './activity-performance.js';
import { ATLAS_FORM_BY_ID, DEFAULT_STUDY, STUDY_BY_ID } from './atlas-studies.js';
import { DISPOSITION_KEYS, FACE_STATE_BY_ID } from './face-states.js';
import { VARIATION_BY_ID, variationPoint } from './field-expression.js';
import { TAU, clamp, mix, sampleFormPoint } from './presence-geometry.js';

const smooth = (x) => {
  const t = clamp(x, 0, 1);
  return t * t * (3 - 2 * t);
};
export const PARTICLE_COUNT = 1536;
const TRACK_LENGTH = 64;
const fract = (x) => x - Math.floor(x);

/** Stable material coordinates: the same motes survive every transformation. */
export function materialPoint(
  form,
  studyId,
  index,
  time,
  activity = 'present',
  performance = null,
  audio = 0,
  signalPhase = time,
  variation = 'original',
  out = []
) {
  const u = (index % TRACK_LENGTH) / (TRACK_LENGTH - 1),
    v = Math.floor(index / TRACK_LENGTH) / (PARTICLE_COUNT / TRACK_LENGTH);
  const w = fract(index * 0.754877666),
    s = STUDY_BY_ID[studyId] || STUDY_BY_ID[DEFAULT_STUDY];
  let x, y, z;
  if (form === 'filament') {
    const t = (u * 2 - 1) * (0.72 + 0.25 * Math.sin(v * 19 + 0.3) ** 2) + 0.1 * Math.sin(v * 11);
    const a = v * TAU + t * 2.7 + time * 0.055;
    const width = (0.2 + 0.38 * Math.max(0, 1 - t * t)) * (0.64 + 0.36 * Math.sin(v * 17) ** 2);
    x = Math.cos(a) * width + 0.1 * Math.sin(t * 3.4);
    y = t * 0.94;
    z = Math.sin(a) * width * 0.88 + 0.07 * Math.sin(t * 5 + v * TAU);
    x += 0.032 * Math.sin(time * 0.7 + t * 5 + v * TAU) * (1 - t * t);
  } else if (form === 'mantle') {
    x = (u * 2 - 1) * 1.04;
    z = (v - 0.5) * 1.36;
    y =
      0.2 +
      0.11 * Math.sin(u * 7 + v * 4 - time * 0.4) +
      0.042 * Math.sin(u * 15 - v * 8 - time * 0.27);
    y += z * 0.27 + 0.02 * Math.cos(time * 0.7 + u * 5);
  } else if (form === 'murmuration') {
    const group = Math.floor(v * 24) % 3,
      a = u * TAU * 2 + v * 13 + time * 0.14;
    const rendezvous = 0.5 + 0.5 * Math.sin(time * 0.32),
      spread = 0.18 + 0.22 * rendezvous;
    const heading = (group * TAU) / 3 + time * 0.06,
      r = 0.14 + 0.23 * Math.sin(u * Math.PI);
    x = Math.cos(heading) * spread + Math.cos(a) * r;
    y = Math.sin(heading) * spread + Math.sin(a) * r * 0.65 + (u - 0.5) * 0.65;
    z = Math.sin(a + group) * r + 0.12 * Math.cos(u * 9 + time * 0.23);
  } else if (form === 'ink') {
    const inward = studyId === 'anxious',
      cross = studyId === 'nervous';
    const r = 0.06 + Math.pow(u, inward ? 1.8 : 0.8) * (inward ? 0.67 : 0.91);
    const angle = v * TAU + (inward ? -1 : 1) * u * (cross ? 3.3 : 5.8) + time * s.pace * 0.48;
    x = Math.cos(angle) * r;
    y = Math.sin(angle) * r * (cross ? 0.69 : 0.84);
    z = 0.2 * Math.sin(angle * 2 + u * 3) + 0.11 * Math.cos(v * TAU);
    const agitation = (cross ? 0.085 : 0.035) * Math.sin(time * s.pace * 1.3 + u * 9 + v * 17);
    x += agitation * Math.sin(v * TAU * 3);
    y += agitation * Math.cos(v * TAU * 2);
    if (cross) {
      x += 0.1 * Math.sin(u * 10 + time * 0.6);
      y += 0.08 * Math.cos(u * 7 - time * 0.7);
    }
  } else {
    const pose = { ...FACE_STATE_BY_ID.present.pose, width: 1, height: 1, offsetX: 0, offsetY: 0 };
    [x, y, z] = sampleFormPoint(form, u, v, time * 0.25, pose);
  }
  if (form === 'filament' && variation !== 'original')
    ({ x, y, z } = variationPoint({ id: index, x, y, z }, variation, time));
  const waveCoordinate =
    form === 'filament' && !['sidereal', 'nebula'].includes(variation)
      ? u
      : Math.hypot(x, y, z) * 0.72;
  const attitude =
    performance || sampleActivityPerformance(activity) || sampleActivityPerformance('present');
  out[0] = x;
  out[1] = y;
  out[2] = z;
  const point = performActivityPoint(out, u, v, attitude, audio, signalPhase, waveCoordinate);
  out[0] = point[0];
  out[1] = point[1];
  out[2] = point[2];
  out[3] = u;
  out[4] = v;
  out[5] = w;
  out[6] = waveCoordinate;
  return out;
}

/** Presentation-only simulator: explicit enum in, stable particle identities out.
 * No network, timers, random source, DOM or cognitive inference. The host owns
 * scheduling, permissions and truthful activity selection. Units are seconds. */
export function createParticleField({
  study = DEFAULT_STUDY,
  form,
  activity = 'present',
  variation = 'original',
} = {}) {
  if (!Object.hasOwn(STUDY_BY_ID, study)) study = DEFAULT_STUDY;
  if (!Object.hasOwn(FACE_STATE_BY_ID, activity)) activity = 'present';
  if (!Object.hasOwn(ATLAS_FORM_BY_ID, form)) form = STUDY_BY_ID[study].form;
  if (!Object.hasOwn(VARIATION_BY_ID, variation)) variation = 'original';
  let currentStudy = study,
    currentForm = form,
    currentActivity = activity,
    currentVariation = variation;
  let time = 0,
    materialTime = 0,
    breathPhase = 0,
    elapsed = 4,
    transitionSerial = 0;
  const initial = sampleActivityPerformance(activity);
  let drift = initial.drift;
  // Only the particle owns its position. Reuse a single target through every integration step.
  const target = [];
  const origin = new Float64Array(PARTICLE_COUNT * 3);
  const points = Array.from({ length: PARTICLE_COUNT }, (_, id) => {
    const [x, y, z, , , , wave] = materialPoint(
      currentForm,
      currentStudy,
      id,
      0,
      currentActivity,
      initial,
      0,
      0,
      currentVariation,
      target
    );
    return { id, x, y, z, wave, vx: 0, vy: 0, vz: 0 };
  });
  function retarget(
    {
      study = currentStudy,
      form = currentForm,
      activity = currentActivity,
      variation = currentVariation,
    } = {},
    immediate = false
  ) {
    if (
      !Object.hasOwn(STUDY_BY_ID, study) ||
      !Object.hasOwn(FACE_STATE_BY_ID, activity) ||
      !Object.hasOwn(ATLAS_FORM_BY_ID, form) ||
      !Object.hasOwn(VARIATION_BY_ID, variation)
    )
      return false;
    if (
      study === currentStudy &&
      form === currentForm &&
      activity === currentActivity &&
      variation === currentVariation
    )
      return false;
    currentStudy = study;
    currentForm = form;
    currentActivity = activity;
    currentVariation = variation;
    elapsed = immediate ? 4 : 0;
    transitionSerial++;
    const performance = sampleActivityPerformance(activity, elapsed);
    for (const p of points) {
      const j = p.id * 3;
      origin[j] = p.x;
      origin[j + 1] = p.y;
      origin[j + 2] = p.z;
      if (immediate) {
        [p.x, p.y, p.z, , , , p.wave] = materialPoint(
          form,
          study,
          p.id,
          materialTime,
          activity,
          performance,
          0,
          time,
          currentVariation,
          target
        );
        p.vx = p.vy = p.vz = 0;
        continue;
      }
      const a = p.id * 0.61803398875 * TAU,
        r = Math.hypot(p.x, p.y) + 0.24;
      // Release and swirl use the same material. Retargeting never resets position,
      // identity or clocks; interruptions keep the actual current velocity.
      const release = Math.max(0, 1 - Math.hypot(p.x, p.y, p.z) / 1.5) * performance.release;
      p.vx += ((p.x / r) * 0.85 - Math.sin(a) * 0.52) * release;
      p.vy += ((p.y / r) * 0.85 + Math.cos(a) * 0.52) * release;
      p.vz += Math.sin(a * 0.7) * 0.45 * release;
      const speed = Math.hypot(p.vx, p.vy, p.vz);
      if (speed > 2.2) {
        p.vx *= 2.2 / speed;
        p.vy *= 2.2 / speed;
        p.vz *= 2.2 / speed;
      }
    }
    return true;
  }
  function bands(value) {
    return Object.fromEntries(
      DISPOSITION_KEYS.map((key) => [
        key,
        Number.isFinite(value?.[key]) ? (clamp(value[key], 0, 100) - 50) / 50 : 0,
      ])
    );
  }
  function shapedTarget(id, band, audio, performance) {
    materialPoint(
      currentForm,
      currentStudy,
      id,
      materialTime,
      currentActivity,
      performance,
      audio,
      time,
      currentVariation,
      target
    );
    const breath = 1 + Math.sin(breathPhase) * (performance.amplitude + band.drive * 0.004);
    const inward = Math.max(0, -band.mood) * Math.max(0, band.vigilance) * 0.16;
    const outward = Math.max(0, -band.mood) * Math.max(0, band.drive) * 0.15;
    target[0] *=
      1 + band.openness * 0.11 - band.vigilance * 0.04 + band.connection * 0.035 + outward - inward;
    target[2] *= 1 + outward * 0.7 - inward * 0.4;
    target[0] +=
      0.027 *
      Math.max(0, band.energy) *
      band.vigilance *
      Math.sin(materialTime * 1.2 + target[1] * 5);
    target[2] += 0.024 * band.drive * Math.sin(target[1] * 3 + materialTime * 0.4);
    target[1] -= band.mood * 0.025;
    target[2] *= 1 + band.care * 0.035;
    target[0] += 0.012 * band.play * Math.sin(materialTime * 0.7 + target[1] * 4);
    target[2] += 0.014 * band.curiosity * Math.sin(materialTime * 0.5 + target[0] * 3);
    // Feelings modulate an activity; they cannot select or invent an activity.
    const energy = 1 + band.energy * 0.025;
    for (let i = 0; i < 3; i++) target[i] = target[i] * breath * energy;
  }
  function step(seconds, { pointer = null, audio = 0, disposition = {} } = {}) {
    const total = clamp(Number.isFinite(seconds) ? seconds : 0, 0, 0.1);
    if (total === 0) return;
    const steps = Math.max(1, Math.ceil(total / (1 / 90))),
      dt = total / steps,
      band = bands(disposition);
    const signal = Number.isFinite(audio) ? clamp(audio, 0, 1) : 0;
    const hasPointer = pointer?.active && Number.isFinite(pointer.x) && Number.isFinite(pointer.y);
    for (let n = 0; n < steps; n++) {
      time += dt;
      elapsed += dt;
      const performance = sampleActivityPerformance(currentActivity, elapsed);
      drift += (performance.drift - drift) * (1 - Math.exp(-dt * 2.4));
      materialTime += dt * drift * (1 + band.energy * 0.28 + band.drive * 0.1);
      breathPhase += (dt * TAU) / (performance.breath - band.energy * 1.25);
      const settled = smooth(elapsed / performance.duration),
        spring = 10 + settled * 24,
        damping = Math.exp(-(3.6 + settled * 3.8) * dt);
      for (const p of points) {
        shapedTarget(p.id, band, signal, performance);
        const j = p.id * 3;
        p.wave = target[6];
        if (performance.phase !== 'hold')
          for (let axis = 0; axis < 3; axis++)
            target[axis] = mix(origin[j + axis], target[axis], performance.progress);
        let fx = (target[0] - p.x) * spring,
          fy = (target[1] - p.y) * spring,
          fz = (target[2] - p.z) * spring;
        // Soft pressure keeps repeated releases inside the viewing volume.
        const radius = Math.hypot(p.x, p.y, p.z),
          pressure = Math.max(0, radius - 1.05) * 65;
        if (radius) {
          fx -= (p.x / radius) * pressure;
          fy -= (p.y / radius) * pressure;
          fz -= (p.z / radius) * pressure;
        }
        if (hasPointer) {
          const dx = p.x - pointer.x,
            dy = p.y - pointer.y,
            d2 = dx * dx + dy * dy;
          const local = Math.exp(-d2 / 0.07) * (0.9 + band.connection * 0.15);
          // Local material pressure only; never camera tilt or whole-body parallax.
          fx += -dy * local * 2;
          fy += dx * local * 2;
          fz += local * 0.16;
        }
        p.vx = (p.vx + fx * dt) * damping;
        p.vy = (p.vy + fy * dt) * damping;
        p.vz = (p.vz + fz * dt) * damping;
        p.x += p.vx * dt;
        p.y += p.vy * dt;
        p.z += p.vz * dt;
      }
    }
  }
  function settle(disposition = {}, audio = 0) {
    elapsed = 4;
    const band = bands(disposition),
      performance = sampleActivityPerformance(currentActivity);
    for (const p of points) {
      shapedTarget(p.id, band, audio, performance);
      [p.x, p.y, p.z, , , , p.wave] = target;
      p.vx = p.vy = p.vz = 0;
    }
  }
  return {
    points,
    retarget,
    step,
    settle,
    get state() {
      const { phase, duration, trace } = sampleActivityPerformance(currentActivity, elapsed);
      return {
        study: currentStudy,
        form: currentForm,
        activity: currentActivity,
        variation: currentVariation,
        time,
        materialTime,
        elapsed,
        phase,
        duration,
        trace,
        transitionSerial,
      };
    },
  };
}
