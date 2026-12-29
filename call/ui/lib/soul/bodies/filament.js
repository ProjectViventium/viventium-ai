/** Shared Soulface body. Draws from the same frame as the Field. */
import { activityLight, connectsActivityStrand } from '../filament/activity-performance.js';
import { PARTICLE_COUNT, createParticleField } from '../filament/atlas-particle-field.js';
import { UNIFORMS, applyParticles, heartSamples, makeUniforms, rng } from './common.js';

const TRACK = 64;
const TRACKS = PARTICLE_COUNT / TRACK;

/** The lab's activities in the v0.5 grammar; gathering has no v0.5 performance, so it searches and draws in. */
export const ENGINE_ACTIVITY = {
  present: 'present',
  listening: 'listening',
  thinking: 'thinking',
  searching: 'searching',
  gathering: 'searching',
  speaking: 'speaking',
  working: 'working',
  remembering: 'remembering',
  reflecting: 'reflecting',
  observing: 'observing',
  waiting: 'waiting',
  resting: 'resting',
  limited: 'degraded',
};

export const meta = {
  id: 'filament',
  name: 'Filament',
  engine: 'ideal v0.5 particle field',
  engineActivity: ENGINE_ACTIVITY,
  can: {
    breath: 'the strands breathe',
    attention: 'the hand swirls the strands',
    tension: 'strands tighten and tremble',
    speech: 'light travels along the strands',
    thinking: 'strands draw in',
    reach: 'strands release and return',
    droop: 'it sinks and loosens',
    squash: false,
    hush: 'stops turning; light flows inside',
    gaze: false,
    mouth: false,
  },
  heart: 'morph',
};

const pointVertex = /* glsl */ `
${UNIFORMS}
attribute float aBand;
attribute float aLight;
attribute float aSeed;
attribute float aLove;
varying float vBand;
varying float vAlpha;
varying float vLight;
varying float vSeed;
varying float vLove;
void main(){
  vLove = aLove * uHeart;
  vec4 mv = modelViewMatrix * vec4(position, 1.0);
  gl_Position = projectionMatrix * mv;
  float depth = clamp((position.z + 0.7) / 1.4, 0.0, 1.0);
  float big = step(0.955, aSeed);
  float size = (1.1 + depth * 0.6 + big * 0.75) * (uDark > 0.5 ? 1.0 : 1.23);
  float diameter = (size + aLight * 6.0) * uPixelRatio * (9.6 / -mv.z);
  gl_PointSize = max(1.25, diameter);
  vAlpha = (0.34 + depth * 0.58) * uFade * min(1.0, diameter * diameter / 1.5625);
  vBand = aBand;
  vLight = aLight;
  vSeed = aSeed;
}`;

const pointFragment = /* glsl */ `
${UNIFORMS}
varying float vBand;
varying float vAlpha;
varying float vLight;
varying float vSeed;
varying float vLove;
void main(){
  float r = length(gl_PointCoord - 0.5);
  float glow = smoothstep(0.0, 0.8, vLight);
  float core = 1.0 - smoothstep(mix(0.34, 0.08, glow), mix(0.5, 0.17, glow), r);
  float a = core + (1.0 - core) * glow * (uDark > 0.5 ? 0.55 : 0.38) * (1.0 - smoothstep(0.0, 0.5, r));
  if (a <= 0.0) discard;
  vec3 c2 = uDark > 0.5 ? mix(uColor, vec3(1.0), 0.32) : uColor * 0.8;
  vec3 col = vBand < 0.5 ? uColor : vBand < 1.5 ? uColor2 : c2;
  col *= uDark > 0.5 ? mix(0.62, 1.2, uLight) : mix(0.78, 1.0, uLight);
  col = mix(col, uDark > 0.5 ? vec3(1.0, 0.86, 0.45) : vec3(0.72, 0.5, 0.08), uGleam * step(0.86, fract(vSeed * 7.3)));
  col = mix(col, uLoveCol, vLove);
  vec3 lit = mix(mix(col, vec3(1.0), 0.55) * 0.9, vec3(1.0, 0.42, 0.52), vLove);
  col += vLight * (uDark > 0.5 ? lit * core : col * -0.23 * core);
  if (uDark < 0.5) col = mix(col, vec3(1.0), glow * (1.0 - smoothstep(0.04, 0.12, r)) * (1.0 - vLove));
  gl_FragColor = vec4(col, a * min(1.0, vAlpha * (1.0 + vLight * 0.8)));
}`;

const lineVertex = /* glsl */ `
${UNIFORMS}
attribute float aBand;
attribute float aAlpha;
attribute float aLove;
varying float vBand;
varying float vA;
varying float vLove;
void main(){
  vBand = aBand;
  vA = aAlpha;
  vLove = aLove * uHeart;
  gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
}`;

const lineFragment = /* glsl */ `
${UNIFORMS}
uniform float uLineCoverage;
varying float vBand;
varying float vA;
varying float vLove;
void main(){
  vec3 col = vBand < 0.5 ? uColor : vBand < 1.5 ? uColor2 : mix(uColor, vec3(1.0), uDark > 0.5 ? 0.3 : 0.0);
  col = mix(col, uLoveCol, vLove);
  if (uDark > 0.5) col = mix(col, vec3(1.0), smoothstep(1.0, 3.5, vA) * 0.7);
  else col *= 0.82;
  // on pearl the strands are ink-deep lines of the soul's colour, so they hold their own
  gl_FragColor = vec4(col * (uDark > 0.5 ? 1.0 : 0.82), vA * uFade * (uDark > 0.5 ? 0.3 : 0.58) * uLineCoverage);
}`;

/**
 * Love's little heart: half the strands let go of their lines and their motes gather, evenly, into a small filled heart
 * that beats with light from within (no seam down its middle, no concentric target); the other half keep their own
 * form, widen and turn round it. Then the motes spiral back and the lines return.
 */
const HEART_TRACKS = Math.round(TRACKS * 0.5);
const HEART_POINTS = heartSamples(HEART_TRACKS * TRACK, 29);
function heartTarget(i, out) {
  const j = i * 3;
  out[0] = HEART_POINTS[j] * 0.42;
  out[1] = HEART_POINTS[j + 1] * 0.42 + 0.02;
  out[2] = HEART_POINTS[j + 2] * 0.42 + 0.24;
  return out;
}

export function create(THREE) {
  const field = createParticleField({ form: 'filament' });
  const random = rng(19);
  const uniforms = makeUniforms(THREE);
  const group = new THREE.Group();
  // the v0.5 filament is drawn about two thirds the size of the other bodies; this matches their presence
  const SIZE = 1.35;

  // motes
  const pos = new Float32Array(PARTICLE_COUNT * 3);
  const band = new Float32Array(PARTICLE_COUNT);
  const light = new Float32Array(PARTICLE_COUNT);
  const seed = new Float32Array(PARTICLE_COUNT);
  const loves = new Float32Array(PARTICLE_COUNT);
  for (let i = 0; i < PARTICLE_COUNT; i++) {
    band[i] = Math.floor(i / TRACK) % 3;
    seed[i] = random();
    loves[i] = Math.floor(i / TRACK) < HEART_TRACKS ? 1 : 0;
  }
  const pointGeo = new THREE.BufferGeometry();
  pointGeo.setAttribute(
    'position',
    new THREE.BufferAttribute(pos, 3).setUsage(THREE.DynamicDrawUsage)
  );
  pointGeo.setAttribute('aBand', new THREE.BufferAttribute(band, 1));
  pointGeo.setAttribute(
    'aLight',
    new THREE.BufferAttribute(light, 1).setUsage(THREE.DynamicDrawUsage)
  );
  pointGeo.setAttribute('aSeed', new THREE.BufferAttribute(seed, 1));
  pointGeo.setAttribute('aLove', new THREE.BufferAttribute(loves, 1));
  const pointMat = new THREE.ShaderMaterial({
    uniforms,
    vertexShader: pointVertex,
    fragmentShader: pointFragment,
    transparent: true,
    depthWrite: false,
    blending: THREE.AdditiveBlending,
  });
  const points = new THREE.Points(pointGeo, pointMat);
  points.frustumCulled = false;
  group.add(points);

  // strands: each mote joined to the next on its track; long joins (a release in flight) are hidden
  const segs = PARTICLE_COUNT - TRACKS;
  const linePos = new Float32Array(segs * 6);
  const lineBand = new Float32Array(segs * 2);
  const lineAlpha = new Float32Array(segs * 2);
  const lineLove = new Float32Array(segs * 2);
  const segIndex = new Uint16Array(segs);
  for (let i = 1, k = 0; i < PARTICLE_COUNT; i++) {
    if (i % TRACK === 0) continue;
    segIndex[k] = i;
    lineBand[k * 2] = lineBand[k * 2 + 1] = band[i];
    lineLove[k * 2] = lineLove[k * 2 + 1] = loves[i];
    k++;
  }
  const lineGeo = new THREE.BufferGeometry();
  lineGeo.setAttribute(
    'position',
    new THREE.BufferAttribute(linePos, 3).setUsage(THREE.DynamicDrawUsage)
  );
  lineGeo.setAttribute('aBand', new THREE.BufferAttribute(lineBand, 1));
  lineGeo.setAttribute('aLove', new THREE.BufferAttribute(lineLove, 1));
  lineGeo.setAttribute(
    'aAlpha',
    new THREE.BufferAttribute(lineAlpha, 1).setUsage(THREE.DynamicDrawUsage)
  );
  const lineMat = new THREE.ShaderMaterial({
    uniforms,
    vertexShader: lineVertex,
    fragmentShader: lineFragment,
    transparent: true,
    depthWrite: false,
    blending: THREE.AdditiveBlending,
  });
  const lines = new THREE.LineSegments(lineGeo, lineMat);
  lines.frustumCulled = false;
  group.add(lines);

  let activity = 'present';
  let hold = 0;
  let lastMaterial = 0;
  let lastBurst = 0;
  const heart = [0, 0, 0];
  const v3 = new THREE.Vector3();

  return {
    meta,
    object: group,
    uniforms,
    update(frame, env) {
      applyParticles(uniforms, frame, env);
      const state = env.state ?? {};
      const blend = env.dark ? THREE.AdditiveBlending : THREE.NormalBlending;
      pointMat.blending = lineMat.blending = blend;

      const want = ENGINE_ACTIVITY[state.activity] ?? 'present';
      if (want !== activity) {
        field.retarget({ activity: want }, env.reduced);
        activity = want;
      }
      const hand = env.hand;
      // the hand arrives in the soul's units; the engine's are smaller by the group's scale, and its y runs down
      const hx = hand ? hand.x / group.scale.x : 0;
      const hy = hand ? (hand.y - group.position.y) / group.scale.y : 0;
      const pointer = hand && hand.presence > 0.2 ? { active: true, x: hx, y: -hy } : null;
      // Incoming sound gathers the strands. Only the reply sends a crest out.
      const hearing = activity === 'listening' ? frame.hear : 0;
      const audio = activity === 'listening' ? hearing : frame.speak;
      if (!env.reduced)
        field.step(env.dt, { pointer, audio, disposition: frame.bands ?? state.bands });
      else field.settle(frame.bands ?? state.bands, audio);

      // the hand's momentum: a moving hand carries the motes along its path and parts them in proportion to its speed
      // (softened at the centre, so strands bend in smooth curves instead of kinking); held still, they gather to it
      if (hand && hand.presence > 0.05 && !env.reduced) {
        const speed = Math.min(7, hand.speed);
        const reach = 0.06 + speed * 0.02;
        const still = hand.still ?? 0;
        for (const p of field.points) {
          const dx = p.x - hx;
          const dy = p.y + hy;
          const d2 = dx * dx + dy * dy;
          if (d2 > Math.max(reach, 0.12) * 6) continue;
          const fall = Math.exp(-d2 / reach) * hand.presence;
          const soft = Math.sqrt(d2) + 0.07;
          const k = fall * env.dt * 6;
          p.vx += ((dx / soft) * speed * 0.42 + (hand.vx / group.scale.x) * 0.5) * k;
          p.vy += ((dy / soft) * speed * 0.42 - (hand.vy / group.scale.y) * 0.5) * k;
          p.vz += k * speed * 0.18 * (p.z >= 0 ? 1 : -1);
          const near = Math.exp(-d2 / 0.12) * hand.presence * still;
          p.vx -= dx * near * env.dt * 16;
          p.vy -= dy * near * env.dt * 16;
          p.vz += near * env.dt * 1.6;
        }
      }
      // surprise: every mote is flung outward once, each its own way; the springs bring them home
      if (frame.burst > 0.3 && lastBurst <= 0.3 && !env.reduced) {
        for (const p of field.points) {
          v3.set(p.x, p.y, p.z);
          const r = v3.length() + 1e-3;
          const kick = 1.4 + seed[p.id] * 1.8;
          p.vx += (p.x / r) * kick;
          p.vy += (p.y / r) * kick;
          p.vz += (p.z / r) * kick;
        }
      }
      lastBurst = frame.burst;

      // it stops turning in wing and listening only: hold cancels the material's own rotation as it accrues
      const st = field.state;
      hold += (st.materialTime - lastMaterial) * 0.055 * (1 - (frame.turn ?? 1));
      lastMaterial = st.materialTime;
      group.rotation.y = hold;
      // a yawn stretches it; thinking and gathering draw it in a little more than v0.5 alone does
      // and recalling lets the strands reach out a little further
      const love = frame.heart ?? 0;
      const droop = frame.expression === 'sad' ? frame.accent : 0;
      const taut = frame.expression === 'angry' ? frame.accent : 0;
      const breadth = 0.8 + 0.2 * love - 0.12 * taut + 0.1 * frame.pulse;
      group.position.y = frame.lift * 0.14 - droop * 0.11;
      group.scale
        .set(
          breadth * (1 - frame.yawn * 0.06),
          1 + frame.yawn * 0.16 - droop * 0.1 - frame.pulse * 0.07,
          breadth
        )
        .multiplyScalar(SIZE * (1 - frame.inward * 0.1) * (1 + frame.reach * 0.08));

      const wave = (frame.inner ?? 0) > 0.01;
      const spiral = (frame.spiral ?? 0) * 3.4;
      // A bright tip and a soft tail travel on the thread itself, even when the hand bends it.
      // The shared flow clock slows with her energy and holds still under Reduce Motion.
      const current =
        (1 - love) *
        (1 - frame.rest * 0.75) *
        (1 - frame.inner * 0.8) *
        (1 - droop * 0.6) *
        (1 - audio);
      const front = 1.25 - ((frame.flow * 0.93) % 1) * 1.5;
      let tip = 0;
      for (let i = 0; i < PARTICLE_COUNT; i++) {
        const p = field.points[i];
        let x = p.x;
        let y = -p.y;
        let z = p.z;
        const u = (i % TRACK) / (TRACK - 1);
        const strand = Math.floor(i / TRACK);
        let charge = 0;
        if ((strand * 7) % TRACKS < TRACKS / 3) {
          if (i % TRACK === 0) {
            const cycle = frame.flow * (0.24 + 0.05 * Math.sin(strand)) + strand * 0.618;
            tip = (cycle - Math.floor(cycle)) * 1.3 - 0.1;
          }
          const d = tip - (strand % 2 ? 1 - u : u);
          const tail = Math.max(0, 1 - Math.abs(d) / (d > 0 ? 0.18 : 0.04));
          charge = tail * tail * current;
          const swell = Math.max(0, 1 - Math.abs(d) / 0.23);
          const width = 1 + swell * swell * 0.13 * current * frame.turn;
          x *= width;
          z *= width;
        }
        if (hearing > 0) {
          const band = Math.max(0, 1 - Math.abs(Math.abs(u * 2 - 1) - front) * 3);
          charge += hearing * band * band;
        }
        if (love > 0.001 && i < HEART_TRACKS * TRACK) {
          heartTarget(i, heart);
          const s = 1 + (frame.beat ?? 0) * 0.07;
          const a = spiral * (0.8 + Math.hypot(heart[0], heart[1]) * 1.4);
          const hx = heart[0] * s;
          const hy = heart[1] * s;
          const c = Math.cos(a);
          const sn = Math.sin(a);
          x += (hx * c - hy * sn - x) * love;
          y += (hx * sn + hy * c - y) * love;
          z += (heart[2] - z) * love;
        } else if (love > 0.001) {
          // the rest keeps its form, a little wider, and turns round the heart
          const a = love * 0.8 + spiral * 0.45;
          const c = Math.cos(a);
          const sn = Math.sin(a);
          const ex = 1 + 0.3 * love;
          const nx = (x * c + z * sn) * ex;
          z = (-x * sn + z * c) * ex;
          x = nx;
        }
        pos[i * 3] = x;
        pos[i * 3 + 1] = y;
        pos[i * 3 + 2] = z;
        let l = Math.max(0, activityLight(activity, i, st.time, audio, p.wave)) + charge * 1.55;
        if (wave)
          l +=
            Math.pow(
              0.5 + 0.5 * Math.sin(u * 12 - frame.t * 2.4 + Math.floor(i / TRACK) * 0.8),
              8
            ) * frame.inner;
        if (
          frame.spark > 0.01 &&
          (((Math.sin(i * 12.9898 + Math.floor(frame.t * 11) * 78.233) * 43758.5453) % 1) + 1) % 1 >
            0.94
        )
          l += frame.spark * 1.4;
        // the heart beats with light from within: brightest at its core
        const core =
          love && i < HEART_TRACKS * TRACK
            ? Math.max(0, 1 - Math.hypot(HEART_POINTS[i * 3], HEART_POINTS[i * 3 + 1]) / 0.5)
            : 0;
        light[i] = Math.min(1.6, l + (frame.beat ?? 0) * love * core * 0.9);
      }
      pointGeo.attributes.position.needsUpdate = true;
      pointGeo.attributes.aLight.needsUpdate = true;

      for (let k = 0; k < segs; k++) {
        const i = segIndex[k];
        const a = (i - 1) * 3;
        const b = i * 3;
        const dx = pos[a] - pos[b];
        const dy = pos[a + 1] - pos[b + 1];
        const dz = pos[a + 2] - pos[b + 2];
        const joined = connectsActivityStrand(activity, i) && dx * dx + dy * dy + dz * dz < 0.12;
        for (let j = 0; j < 3; j++) {
          linePos[k * 6 + j] = pos[a + j];
          linePos[k * 6 + 3 + j] = joined ? pos[b + j] : pos[a + j];
        }
        // the heart's strands let go of their lines while their motes form it, and take them back after
        const opacity = joined ? (loves[i] ? (1 - love) ** 3 : 1) : 0;
        lineAlpha[k * 2] = opacity * (1 + light[i - 1] * 1.8);
        lineAlpha[k * 2 + 1] = opacity * (1 + light[i] * 1.8);
      }
      lineGeo.attributes.position.needsUpdate = true;
      lineGeo.attributes.aAlpha.needsUpdate = true;
    },
    dispose() {
      pointGeo.dispose();
      pointMat.dispose();
      lineGeo.dispose();
      lineMat.dispose();
    },
  };
}
