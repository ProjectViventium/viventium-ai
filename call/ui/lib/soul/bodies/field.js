/** Field: the Filament heritage. Crisp points on living strands, like looking into stars. */
import {
  HAND,
  HEART,
  NOISE,
  UNIFORMS,
  applyParticles,
  heartSamples,
  makeUniforms,
  rng,
} from './common.js';

export const meta = {
  id: 'field',
  name: 'Field',
  can: {
    breath: 'density swells',
    attention: 'flow turns to you',
    tension: 'turbulence',
    speech: 'waves travel through it',
    thinking: 'gathers inward',
    reach: 'strands reach out',
    droop: 'sinks',
    squash: 'cartoon only',
    hush: 'settles: the flow slows and smooths',
    gaze: false,
    mouth: false,
  },
  // The same strands gather into a heart, carry a bright current or break into a shower.
  heart: 'morph',
};

const vertexShader = /* glsl */ `
${UNIFORMS}
attribute vec4 aSeed;
attribute vec3 aHeart;
uniform float uBreathTail,uSmall,uSigh;
uniform vec4 uOwn; // how far along each is: laugh, joy, sigh, sadness
varying float vAlpha;
varying float vKind;
varying float vTone;
varying float vGlow;
varying float vGold;
varying float vCharge;
varying float vLove;
${NOISE}
${HAND}
${HEART}
void main(){
  vec3 d = normalize(position);
  float kind = aSeed.z;
  // it turns only while it takes part (uSpin stops in wing and listening only)
  d = rotY(d, uSpin);
  d = rotX(d, sin(uFlow * 0.07 + aSeed.y * 6.2831) * 0.05 * (1.0 - uCoherence * 0.6));
  // A breath rolls up through the strands. The outer dust follows the crest a little later.
  float breath = mix(uBreath, uBreathTail, smoothstep(-0.9, 1.1, d.y + d.x * 0.24));
  float r = 1.0 + breath * 0.088 + uPulse * 0.34 * (1.0 - uLaugh) + (uOpenness - 0.55) * 0.42 - uInward * 0.3 * (0.45 + 0.55 * aSeed.x) - uRest * 0.05;
  float chaos = ((1.0 - uCoherence) * 0.42 + uTension * 0.3) * (1.0 - uHush * 0.55);
  float n = snoise(d * 1.6 + vec3(0.0, uFlow * 0.3, aSeed.y * 3.0));
  vec3 p = d * (r + n * chaos * 0.55);
  if (uTension > 0.001) {
    vec3 jit = vec3(snoise(d * 7.0 + vec3(uTime * 2.6)), snoise(d * 7.0 + vec3(17.0, uTime * 2.6, 0.0)), snoise(d * 7.0 + vec3(31.0, 0.0, uTime * 2.6)));
    p += jit * uTension * 0.045;
  }
  float front = d.z;
  float voice = sin(front * 8.0 - uTime * 8.5 * uRhythm) * uSpeak;
  float ear = sin(-front * 6.0 - uTime * 5.0) * uHear;
  p += d * (voice * 0.095 + ear * 0.05);
  vec3 att = normalize(vec3(uAttn.x * 0.9, uAttn.y * 0.9, 1.0));
  float facing = max(0.0, dot(d, att));
  p += att * pow(facing, 3.0) * uAttn.z * 0.3;
  p.xy += uAttn.xy * uAttn.z * 0.09;
  p += d * uScan * max(0.0, sin(dot(d, vec3(0.7, 0.2, 0.68)) * 10.0 - uTime * 3.0)) * 0.06;
  float reacher = step(0.8, fract(aSeed.y * 13.37));
  float reachWave = 0.5 + 0.5 * sin(uTime * 1.1 + aSeed.y * 40.0);
  p += d * reacher * uReach * reachWave * (0.35 + 0.9 * aSeed.w);
  p.y += uLift * 0.16 - uRest * 0.04 - uSorrow * 0.07 * (1.0 - d.y) + uJoy * 0.04 * (1.0 + d.y);
  p.x += sin(uTime * 38.0 * uRhythm + aSeed.x * 9.0) * uShake * 0.035;
  p.xy *= vec2(1.0 + uPulse * uSquash * 0.25, 1.0 - uPulse * uSquash * 0.18);
  if (kind > 1.5) {
    float rr = 1.25 + aSeed.x * 0.45 + uBreathTail * 0.056 + uPulse * 0.2 - uInward * 0.25;
    p = rotY(d, uSpin * 0.3) * rr;
    p.y += uLift * 0.1;
  }
  // a yawn: one long slow stretch, then everything settles a little lower
  p.y *= 1.0 + uYawn * 0.18;
  p.xz *= 1.0 - uYawn * 0.07;
  p.y -= uYawn * 0.06 * (1.0 + d.y);
  // A small face has room for one clear sign: no thin circuits, and a surprise always bursts.
  float tiny = step(0.35, uSmall);
  float current = uVariant < 0.5 ? uEnergized * (1.0 - tiny) : 0.0;
  float shower = uVariant < 0.5 || tiny > 0.5 ? uSurprise : 0.0;
  float lane = 0.0;
  float bolt = 0.0;
  // A few existing strands braid into four circuits. An incandescent head pulls a longer tail.
  float path = aSeed.y * 4.0;
  if (current > 0.0 && kind < 0.5 && fract(path) < 0.24) {
    float road = floor(path);
    float u = aSeed.w + fract(path) * 0.10;
    float turn = 0.18 + road * 1.86 + 0.17 * sin(4.0 * uPhase + road);
    float bend = 0.42 * sin(1.35 + road * 3.36) + 0.14 * sin(6.5 * u + road);
    float zig = abs(fract(4.0 * u + road * 0.37) - 0.5) - 0.25;
    float zag = abs(fract(11.0 * u - 0.5 * uPhase) - 0.5) - 0.25;
    float y = bend + 0.24 * zig + 0.09 * zag + (aSeed.x - 0.5) * 0.048;
    vec2 track = rot2(vec2((u - 0.5) * 2.19, y), turn);
    float z = 0.45 + 0.48 * sin(u * 5.0 + road);
    lane = smoothstep(0.0, 0.94, current);
    p = mix(p, vec3(track, z), lane);
    float behind = fract(uPhase * 2.45 + road * 0.382) * 1.40 - 0.04 - u;
    float taper = 1.0 - smoothstep(0.68, 1.0, abs(2.0 * u - 1.0));
    bolt = lane * taper * smoothstep(-0.04, 0.01, behind) * (1.0 - smoothstep(0.01, 0.36, behind));
  }
  if (shower > 0.0 && kind < 1.5) {
    // A third hold the core. The others leave in sprays, slow near the crest and fall back.
    float speed = fract(aSeed.x * 37.7);
    float drop = smoothstep(0.2, 0.9, uPhase);
    float flight = shower * smoothstep(0.01, 0.13 + speed * 0.16, uPhase);
    vec2 ray = normalize(d.xy + 0.001);
    float angle = atan(ray.y, ray.x);
    float jet = sin(13.0 * angle + 2.2 * sin(angle * 5.0));
    ray = rot2(ray, 0.068 * jet);
    vec2 tip = mix(d.xy, ray, 0.68) * (0.75 + speed * 0.82);
    tip += vec2(-ray.y, ray.x) * (aSeed.x - 0.5) * (0.15 + drop * 0.29);
    tip.y += 0.06 - drop * (0.10 + 0.31 * fract(aSeed.y * 49.1));
    vec3 core = p * 0.68;
    vec3 landing = aSeed.x < 0.32 ? core : vec3(tip, d.z * 0.5);
    p = mix(p, landing, flight);
  } else if (uSurprise > 0.0) {
    // The second take sends a wave through intact strands instead.
    float wave = 1.0 - smoothstep(0.0, 0.56, abs(d.y + 1.4 - uPhase * 2.8));
    p += d * (0.26 * wave * uSurprise + 0.13 * uBurst * aSeed.w);
  } else {
    // It bursts as far as its picture has room: each grain has its own reach and slows down before the edge.
    float room = max(0.02, 1.12 + 0.46 * fract(aSeed.w * 7.3 + aSeed.x) - length(p));
    float flung = uBurst * (1.0 - uSmall) * (0.3 + aSeed.w) * (kind > 1.5 ? 0.55 : 1.0);
    p += d * room * (1.0 - exp(-flung / room));
  }
  // the heart: a third of its strands gather into a little heart at its core and beat slowly with light from within,
  // while the rest of it draws closer and turns round it; then the heart spirals back out into the body
  float joins = step(aSeed.x, 0.36) * (1.0 - step(0.5, kind));
  vLove = 0.0;
  if (uHeart > 0.001) {
    float core = 1.0 - clamp(length(aHeart.xy - vec2(0.0, -0.04)) / 0.5, 0.0, 1.0);
    vec3 h = aHeart * (0.46 * (1.0 + uSmall) * (1.0 + uBeat * 0.07)) + vec3(0.0, -0.02, 0.2);
    h.xy = rot2(h.xy, uSpiral * 3.6 * (0.65 + core * 0.5));
    vec3 circling = rotY(p * (1.0 - uHeart * 0.14), uHeart * 0.7 + uSpiral * 1.8);
    p = mix(circling, h, uHeart * joins);
    vLove = uHeart * joins;
  }
  // joy at its peak: a few gold motes drift up and away
  float gilt = step(0.86, fract(aSeed.x * 53.3 + aSeed.y * 7.7)) * uGleam;
  p.y += gilt * fract(aSeed.w * 3.1 + uTime * 0.45) * 0.7;
  float faint = 0.0;
  float chance = fract(aSeed.x * 53.3 + aSeed.y * 7.7);
  if (uLaugh > 0.001) {
    // a laugh: quick hops, squashed at each landing, thrown to one side and then the other, dying down
    float beat = sin(uOwn.x * 28.2743);
    float hop = abs(beat);
    float land = 1.0 - smoothstep(0.0, 0.5, hop);
    float ha = uLaugh * (1.0 - 0.45 * uOwn.x);
    p.xy *= vec2(1.0 + ha * (0.27 * land - 0.08 * hop), 1.0 + ha * (0.13 * hop - 0.36 * land));
    p.xy = rot2(p.xy, ha * 0.3 * beat);
    p.y += ha * (0.58 * hop - 0.34);
  }
  if (uEnergized > 0.001 && kind < 1.5) {
    // joy: it rises, and one point in four streams up from it like sparks from a fire
    float fly = fract(aSeed.w * 3.1 + aSeed.x * 7.0 + uOwn.y * 3.0);
    float mote = step(0.74, chance) * uEnergized;
    float high = 0.35 + 0.65 * fract(aSeed.x * 91.3 + aSeed.y * 17.1); // (each spark has a height of its own)
    float wide = d.x * (0.42 + fly * (0.85 - 0.5 * high)) + 0.07 * sin(fly * 7.0 + aSeed.y * 40.0);
    vec3 up = vec3(wide, 0.35 - 0.3 * d.x * d.x + 1.2 * high * fly, d.z * 0.3);
    p *= 1.0 - uEnergized * 0.24;
    p.y -= uEnergized * 0.42;
    p = mix(p, up, smoothstep(0.0, 0.5, mote));
    faint = mote * smoothstep(0.55, 1.0, fly);
  }
  float sigh = min(1.0, uSigh * 1.7);
  if (sigh > 0.001) {
    // a sigh: one deep breath in, then a long one out: it sinks flat and low
    float full = smoothstep(0.0, 0.26, uOwn.z) * (1.0 - smoothstep(0.3, 0.56, uOwn.z));
    float empty = smoothstep(0.32, 0.62, uOwn.z);
    p *= 1.0 + sigh * (0.3 * full - 0.1 * empty);
    p.y = p.y * (1.0 - 0.36 * sigh * empty) + sigh * (0.14 * full - 0.5 * empty);
  }
  float grief = max(0.0, uSad - uSigh);
  if (grief > 0.001) {
    // sadness: it hangs like a drop, narrow above and heavy below, and tears fall from it one after another
    p.xz *= 1.0 - grief * 0.42 * smoothstep(-0.35, 1.0, d.y);
    p *= 1.0 - 0.2 * grief;
    p.y -= grief * 0.2 * smoothstep(0.6, -1.0, d.y);
    if (kind < 1.5 && chance > 0.88) {
      float third = floor(fract(chance * 91.7) * 3.0);
      float fall = fract(uOwn.w * 3.0 + third * 0.37);
      vec3 tear = vec3((third - 1.0) * 0.42, -0.8 - 0.55 * fall * fall, 0.3) + d * vec3(0.075, 0.13, 0.075);
      float formed = smoothstep(0.0, 0.4, grief);
      p = mix(p, tear, formed);
      faint = formed * smoothstep(0.75, 1.0, fall);
    }
  }
  // the hand parts the material: stars and dust give most, strands hold together a little more
  p += handForce(p, kind > 0.5 ? 1.15 : 0.9);
  // limited: one side dims, the same sign on every body
  float gap = 1.0 - uGap * 0.7 * smoothstep(-0.1, 0.5, d.x);
  vec4 mv = modelViewMatrix * vec4(p, 1.0);
  gl_Position = projectionMatrix * mv;
  float size = kind > 0.5 && kind < 1.5 ? 2.7 : (kind > 1.5 ? 1.4 : 1.75);
  size += 1.1 * bolt + shower * (0.9 * step(0.91, aSeed.x) - 0.21);
  float diameter = size * uPixelRatio * (9.0 / -mv.z) * (uDark > 0.5 ? 1.0 : 1.2);
  gl_PointSize = max(1.25, diameter);
  float depth = clamp(p.z * 0.5 + 0.5, 0.0, 1.0);
  vAlpha = (0.38 + 0.62 * depth) * gap * (kind > 1.5 ? 0.3 : 1.0) * uFade * min(1.0, diameter * diameter / 1.5625);
  vKind = kind;
  vTone = aSeed.x;
  // energy flowing inside while it sits still (listening only, wing): bright bands travel up through it
  float band = pow(0.5 + 0.5 * sin(dot(d, normalize(vec3(0.25, 1.0, 0.3))) * 8.0 - uTime * 2.1 + aSeed.y * 1.5), 7.0);
  // Light moves along the actual curve of each strand, then softens between breaths.
  float crest = 0.5 + 0.5 * cos(aSeed.w * 4.0 + aSeed.y * 37.0 - uFlow * 1.8);
  float crackle = uSpark * (1.0 - current) * smoothstep(0.93, 1.0, crest);
  vGlow = band * uInner * 0.9 + crackle * 1.25 + uBeat * vLove * (1.0 - clamp(length(aHeart.xy) / 0.5, 0.0, 1.0)) * 1.1;
  float glint = smoothstep(0.89, 1.0, crest) * (0.17 + breath * 0.15);
  vGlow += (glint + max(0.0, voice * 0.44 + ear * 0.22)) * (1.0 - vLove) * (1.0 - uRest * 0.6) * (1.0 - step(0.5, kind));
  vAlpha *= (1.0 - vLove * 0.35 - uHeart * (1.0 - joins) * 0.25) * (1.0 - min(1.0, faint));
  vAlpha *= 1.0 - 0.47 * current - 0.09 * lane + bolt * 0.23;
  vCharge = bolt;
  vGold = gilt;
}`;

const fragmentShader = /* glsl */ `
${UNIFORMS}
varying float vAlpha;
varying float vKind;
varying float vTone;
varying float vGlow;
varying float vGold;
varying float vCharge;
varying float vLove;
void main(){
  float r = length(gl_PointCoord - 0.5);
  float a = 1.0 - smoothstep(0.36, 0.5, r);
  if (a <= 0.0) discard;
  vec3 col = mix(uColor, uColor2, vTone * 0.6);
  // sparkles are white light on the dark sea; on pearl they are the soul's own colour, deeper, so they still read
  if (vKind > 0.5 && vKind < 1.5) col = uDark > 0.5 ? mix(col, vec3(1.0), 0.55) : col * 0.62;
  col *= uDark > 0.5 ? mix(0.55, 1.25, uLight) : mix(0.8, 1.05, uLight);
  col = mix(col, uDark > 0.5 ? vec3(1.0, 0.86, 0.45) : vec3(0.72, 0.5, 0.08), vGold);
  vec3 charge = uDark > 0.5 ? vec3(0.10, 0.83, 1.0) : vec3(0.035, 0.24, 0.66);
  col = mix(col, charge, smoothstep(0.03, 0.76, vCharge));
  col = mix(col, uLoveCol, vLove);
  vec3 lit = mix(mix(col, vec3(1.0), 0.6), vec3(1.0, 0.42, 0.52), vLove);
  col += vGlow * (uDark > 0.5 ? lit : col * -0.25);
  gl_FragColor = vec4(col, a * min(1.0, vAlpha * (1.0 + vGlow * 0.6)) * (uDark > 0.5 ? 0.88 : 1.0));
}`;

export function create(THREE, { count = 9000 } = {}) {
  const random = rng(7);
  const unit = () => {
    const z = random() * 2 - 1;
    const t = random() * Math.PI * 2;
    const s = Math.sqrt(1 - z * z);
    return new THREE.Vector3(s * Math.cos(t), s * Math.sin(t), z);
  };
  const dirs = new Float32Array(count * 3);
  const seeds = new Float32Array(count * 4);
  const strands = 140;
  const stars = Math.round(count * 0.04);
  const dust = Math.round(count * 0.14);
  const onStrands = count - stars - dust;
  const per = Math.ceil(onStrands / strands);
  let i = 0;
  const put = (v, kind, phase, along) => {
    dirs.set([v.x, v.y, v.z], i * 3);
    seeds.set([random(), phase, kind, along], i * 4);
    i++;
  };
  for (let s = 0; s < strands && i < onStrands; s++) {
    const axis = unit();
    const b = new THREE.Vector3().crossVectors(axis, unit()).normalize();
    const c = new THREE.Vector3().crossVectors(axis, b);
    const start = random() * Math.PI * 2;
    const length = 0.4 + random() * 0.9;
    for (let k = 0; k < per && i < onStrands; k++) {
      const along = k / per;
      const th = start + along * length;
      const v = b.clone().multiplyScalar(Math.cos(th)).addScaledVector(c, Math.sin(th));
      v.addScaledVector(unit(), 0.018).normalize();
      put(v, 0, s / strands, along);
    }
  }
  while (i < onStrands + stars) put(unit(), 1, random(), 0);
  while (i < count) put(unit(), 2, random(), 0);

  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.BufferAttribute(dirs, 3));
  geometry.setAttribute('aSeed', new THREE.BufferAttribute(seeds, 4));
  geometry.setAttribute('aHeart', new THREE.BufferAttribute(heartSamples(count, 9), 3));
  const uniforms = makeUniforms(THREE);
  for (const name of ['uBreathTail', 'uSmall', 'uSigh']) uniforms[name] = { value: 0 };
  uniforms.uOwn = { value: new THREE.Vector4() };
  const eased = { uLaugh: 0, uEnergized: 0, uSigh: 0, uSad: 0 };
  const material = new THREE.ShaderMaterial({
    uniforms,
    vertexShader,
    fragmentShader,
    transparent: true,
    depthWrite: false,
    blending: THREE.AdditiveBlending,
  });
  const object = new THREE.Points(geometry, material);
  object.frustumCulled = false;
  return {
    meta,
    object,
    uniforms,
    update(frame, env) {
      applyParticles(uniforms, frame, env);
      uniforms.uSmall.value =
        1 - Math.min(1, (env.viewH ?? 300 * env.pixelRatio) / (300 * env.pixelRatio));
      uniforms.uSigh.value = frame.sigh ?? 0;
      // One reaction gives way to the next within a few frames: the old one keeps its place while it goes.
      Object.keys(eased).forEach((name, i) => {
        const now = uniforms[name].value;
        const mine = name === 'uSad' ? now > uniforms.uSigh.value : now > 0;
        if (mine) uniforms.uOwn.value.setComponent(i, uniforms.uPhase.value);
        eased[name] += (now - eased[name]) * (env.reduced ? 1 : 1 - Math.exp(-env.dt / 0.08));
      });
      for (const name in eased) uniforms[name].value = eased[name];
      const tail = uniforms.uBreathTail;
      tail.value += (frame.breath - tail.value) * (env.reduced ? 1 : 1 - Math.exp(-env.dt / 0.46));
      material.blending = env.dark ? THREE.AdditiveBlending : THREE.NormalBlending;
    },
    dispose() {
      geometry.dispose();
      material.dispose();
    },
  };
}
