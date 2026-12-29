/**
 * The Body slot (what): shared plumbing. Every body receives the same expression frame through the same
 * uniforms and declares which channels it can show. Bodies never import three.js themselves; the host
 * injects it, so their metadata stays testable without WebGL.
 */
import { LOVE_PEAK, clamp, oklabToRgb, rotateLab } from '../palette.js';

const LOVE_RGB = { dark: oklabToRgb(LOVE_PEAK.dark), light: oklabToRgb(LOVE_PEAK.light) };

/** Simplex noise 3D. Ian McEwan and Stefan Gustavson, Ashima Arts (MIT). */
export const NOISE = /* glsl */ `
vec3 mod289(vec3 x){return x-floor(x*(1.0/289.0))*289.0;}
vec4 mod289(vec4 x){return x-floor(x*(1.0/289.0))*289.0;}
vec4 permute(vec4 x){return mod289(((x*34.0)+1.0)*x);}
vec4 taylorInvSqrt(vec4 r){return 1.79284291400159-0.85373472095314*r;}
float snoise(vec3 v){
  const vec2 C=vec2(1.0/6.0,1.0/3.0);
  const vec4 D=vec4(0.0,0.5,1.0,2.0);
  vec3 i=floor(v+dot(v,C.yyy));
  vec3 x0=v-i+dot(i,C.xxx);
  vec3 g=step(x0.yzx,x0.xyz);
  vec3 l=1.0-g;
  vec3 i1=min(g.xyz,l.zxy);
  vec3 i2=max(g.xyz,l.zxy);
  vec3 x1=x0-i1+C.xxx;
  vec3 x2=x0-i2+C.yyy;
  vec3 x3=x0-D.yyy;
  i=mod289(i);
  vec4 p=permute(permute(permute(i.z+vec4(0.0,i1.z,i2.z,1.0))+i.y+vec4(0.0,i1.y,i2.y,1.0))+i.x+vec4(0.0,i1.x,i2.x,1.0));
  float n_=0.142857142857;
  vec3 ns=n_*D.wyz-D.xzx;
  vec4 j=p-49.0*floor(p*ns.z*ns.z);
  vec4 x_=floor(j*ns.z);
  vec4 y_=floor(j-7.0*x_);
  vec4 x=x_*ns.x+ns.yyyy;
  vec4 y=y_*ns.x+ns.yyyy;
  vec4 h=1.0-abs(x)-abs(y);
  vec4 b0=vec4(x.xy,y.xy);
  vec4 b1=vec4(x.zw,y.zw);
  vec4 s0=floor(b0)*2.0+1.0;
  vec4 s1=floor(b1)*2.0+1.0;
  vec4 sh=-step(h,vec4(0.0));
  vec4 a0=b0.xzyw+s0.xzyw*sh.xxyy;
  vec4 a1=b1.xzyw+s1.xzyw*sh.zzww;
  vec3 p0=vec3(a0.xy,h.x);
  vec3 p1=vec3(a0.zw,h.y);
  vec3 p2=vec3(a1.xy,h.z);
  vec3 p3=vec3(a1.zw,h.w);
  vec4 norm=taylorInvSqrt(vec4(dot(p0,p0),dot(p1,p1),dot(p2,p2),dot(p3,p3)));
  p0*=norm.x;p1*=norm.y;p2*=norm.z;p3*=norm.w;
  vec4 m=max(0.6-vec4(dot(x0,x0),dot(x1,x1),dot(x2,x2),dot(x3,x3)),0.0);
  m=m*m;
  return 42.0*dot(m*m,vec4(dot(p0,x0),dot(p1,x1),dot(p2,x2),dot(p3,x3)));
}
vec3 rotY(vec3 p,float a){float c=cos(a),s=sin(a);return vec3(c*p.x+s*p.z,p.y,-s*p.x+c*p.z);}
vec3 rotX(vec3 p,float a){float c=cos(a),s=sin(a);return vec3(p.x,c*p.y-s*p.z,s*p.y+c*p.z);}
vec2 rot2(vec2 p,float a){float c=cos(a),s=sin(a);return vec2(c*p.x-s*p.y,s*p.x+c*p.y);}
`;

/**
 * The hand's forces, in the body's own plane: a soft lens that parts the material where the pointer hovers, and a
 * wake from its recent motion that shoves along its direction (harder and wider the faster it moves), sends a
 * ripple outward from the impact, then lets the spring bring everything home: a clash of repelling forces that
 * depends on how fast the pointer moves, its momentum and its angle.
 */
export const HAND = /* glsl */ `
vec3 handForce(vec3 p, float give){
  vec3 off = vec3(0.0);
  vec2 dp = p.xy - uPtr.xy;
  float d2 = dot(dp, dp);
  // a hand held still: the material gathers to it and leans out towards you (it crowds in; never a hole)
  float near = exp(-d2 / 0.16) * uPtr.z * uPtr.w;
  off.xy -= dp * near * 0.72;
  off.z += near * 0.22;
  for (int i = 0; i < 8; i++) {
    float age = uWakeAge[i];
    if (age > 2.2) continue;
    vec4 w = uWake[i];
    vec2 dw = p.xy - w.xy;
    float dist2 = dot(dw, dw);
    float speed = min(length(w.zw), 7.0);
    float reach = 0.04 + speed * 0.016;
    float fall = exp(-dist2 / reach);
    vec2 along = w.zw / max(length(w.zw), 1e-3);
    vec2 side = vec2(-along.y, along.x);
    float across = dot(dw, side);
    // it swings back past where it was, then settles (overshoot), instead of easing shut
    float life = exp(-age * 2.1) * (1.0 - exp(-age * 18.0));
    float swing = cos(age * 5.2);
    // carried along with the hand and piled ahead of it; pushed aside in proportion to speed, softened at the
    // centre so the material parts as a smooth wave, not split along a seam
    vec2 aside = dw / (sqrt(dist2) + 0.06);
    off.xy += (along * 0.8 + aside * 0.55) * speed * 0.048 * fall * life * swing;
    // behind it the material curls into two counter-turning eddies that drift and fade
    float eddy = age * exp(-age * 2.6) * speed * 0.05 * exp(-dist2 / (reach * 2.2));
    off.xy += vec2(-dw.y, dw.x) * sign(across) * eddy * 3.0;
    off.z += fall * life * speed * 0.02;
  }
  return off * give;
}
`;

/**
 * Round, soft glints (never a square pixel): one in each lit cell of a grid, at its own place and size. keep is the
 * share of cells left dark (0.97 lights about one cell in thirty); seed changes which cells are lit.
 */
export const GLINT = /* glsl */ `
float glint(vec2 p, float scale, float seed, float keep){
  vec2 g = p * scale;
  vec2 cell = floor(g);
  float h = fract(sin(dot(cell + vec2(seed, seed * 1.37), vec2(12.9898, 78.233))) * 43758.5453);
  vec2 c = vec2(fract(h * 17.31), fract(h * 41.77)) * 0.5 + 0.25;
  float r = 0.07 + 0.1 * fract(h * 7.13);
  vec2 d = fract(g) - c;
  return step(keep, h) * exp(-dot(d, d) / (r * r));
}
`;

/**
 * Points spread evenly over a filled heart about one unit tall, centred, with a little depth. Even by area, so no
 * seam runs down its middle (the heart curve's own parameter crowds points onto the centre line: the "slit").
 */
export function heartSamples(count, seed = 5) {
  const random = rng(seed);
  const out = new Float32Array(count * 3);
  for (let i = 0; i < count; ) {
    const x = (random() * 2 - 1) * 1.16;
    const y = random() * 2.4 - 1.1;
    const a = x * x + y * y - 1;
    if (a * a * a - x * x * y * y * y > 0) continue;
    const hx = x * 0.42;
    const hy = (y - 0.08) * 0.45;
    const depth = Math.sqrt(Math.max(0, 1 - (hx * hx + hy * hy) / 0.3));
    out[i * 3] = hx;
    out[i * 3 + 1] = hy;
    out[i * 3 + 2] = (random() - 0.5) * 0.3 * depth;
    i++;
  }
  return out;
}

/** A heart, filled and a little rounded, about one unit tall: t in [0, 1) round the outline, r in [0, 1] inward. */
export const HEART = /* glsl */ `
vec3 heartPoint(float t, float r, float z){
  float a = t * 6.2831853;
  float s = sin(a);
  vec2 q = vec2(16.0 * s * s * s, 13.0 * cos(a) - 5.0 * cos(2.0 * a) - 2.0 * cos(3.0 * a) - cos(4.0 * a)) / 17.0;
  q *= sqrt(r);
  return vec3(q.x, q.y + 0.08, (z - 0.5) * 0.42 * sqrt(max(0.0, 1.0 - r)));
}
`;

// A curved cleft with two round lobes and tangent sides. Dot uses the whole
// contour, Face borrows the same silhouette at the scale of an eye.
export const PETAL = /* glsl */ `
float heartDistance(vec2 point, float radius) {
  vec2 h = vec2(abs(point.x), point.y) / radius - vec2(0.46, 0.32);
  float side = (h.x - h.y) * 0.707107;
  float edge = mix(side, length(h), smoothstep(-0.05, 0.05, max(h.y, h.x + h.y)));
  return (edge - 0.54) * radius;
}
`;

/** The uniform block every body reads. */
export const UNIFORMS = /* glsl */ `
uniform float uTime,uFlow,uBreath,uEnergy,uValence,uTension,uOpenness,uCoherence,uInward,uReach,uScan,uLift,uLight;
uniform float uPulse,uShake,uSpeak,uHear,uWork,uRest,uGap,uPlay,uSquash,uAlien,uDark,uPixelRatio,uFade,uBlink;
uniform float uJoy,uSorrow,uAnger,uHush,uRhythm;
uniform float uVariant,uPhase,uAccent,uSad,uAngry,uLaugh,uEnergized,uSurprise,uLoveAct;
uniform float uSpin,uDrift,uInner,uLove,uBurst,uHeart,uBeat,uSpiral,uYawn,uSpark,uGleam;
uniform vec4 uPtr;
uniform vec3 uLoveCol;
uniform vec4 uWake[8];
uniform float uWakeAge[8];
uniform vec3 uAttn;
uniform vec3 uColor;
uniform vec3 uColor2;
`;

export function makeUniforms(THREE) {
  const u = {};
  for (const name of [
    'uTime',
    'uFlow',
    'uBreath',
    'uEnergy',
    'uValence',
    'uTension',
    'uOpenness',
    'uCoherence',
    'uInward',
    'uReach',
    'uScan',
    'uLift',
    'uLight',
    'uPulse',
    'uShake',
    'uSpeak',
    'uHear',
    'uWork',
    'uRest',
    'uGap',
    'uPlay',
    'uSquash',
    'uAlien',
    'uDark',
    'uPixelRatio',
    'uLineCoverage',
    'uFade',
    'uBlink',
    'uJoy',
    'uSorrow',
    'uAnger',
    'uHush',
    'uRhythm',
    'uSpin',
    'uDrift',
    'uInner',
    'uLove',
    'uBurst',
    'uHeart',
    'uBeat',
    'uSpiral',
    'uYawn',
    'uSpark',
    'uGleam',
    'uVariant',
    'uPhase',
    'uAccent',
    'uSad',
    'uAngry',
    'uLaugh',
    'uEnergized',
    'uSurprise',
    'uLoveAct',
  ]) {
    u[name] = { value: 0 };
  }
  u.uPtr = { value: new THREE.Vector4() };
  u.uLoveCol = { value: new THREE.Vector3() };
  u.uWake = { value: Array.from({ length: 8 }, () => new THREE.Vector4()) };
  u.uWakeAge = { value: Array.from({ length: 8 }, () => 99) };
  u.uFade.value = 1;
  u.uDark.value = 1;
  u.uPixelRatio.value = 1;
  u.uAttn = { value: new THREE.Vector3() };
  u.uColor = { value: new THREE.Color() };
  u.uColor2 = { value: new THREE.Color() };
  return u;
}

/**
 * Colour pair for a frame. On pearl the soul deepens a little and gains chroma, so it stays vivid instead of turning
 * to slate (light colours must not be muted). Bodies add no darkening of their own.
 */
export function colours(frame, dark) {
  const L = dark ? frame.colL : clamp(frame.colL * 0.86);
  const k = dark ? 1 : 1.3;
  const base = [L, frame.colA * k, frame.colB * k];
  const companion = rotateLab(
    [L * (dark ? 0.9 : 0.94), frame.colA * 0.92 * k, frame.colB * 0.92 * k],
    26
  );
  return [oklabToRgb(base), oklabToRgb(companion)];
}

// A dense cloud occupies less area in the compact view. Keep particle
// spacing proportional and compensate for the GPU minimum point size.
export function applyParticles(u, f, env) {
  applyFrame(u, f, env);
  if (env.pointRatio != null) return;
  const span = (env.viewH ?? 300 * env.pixelRatio) / (300 * env.pixelRatio);
  u.uPixelRatio.value *= Math.min(1, span);
}

export function applyFrame(u, f, env) {
  u.uTime.value = f.t;
  u.uFlow.value = f.flow;
  u.uBreath.value = f.breath;
  u.uEnergy.value = f.energy;
  u.uValence.value = f.valence;
  u.uTension.value = f.tension;
  u.uOpenness.value = f.openness;
  u.uCoherence.value = f.coherence;
  u.uInward.value = f.inward;
  u.uReach.value = f.reach;
  u.uScan.value = f.scan;
  u.uLift.value = f.lift;
  u.uLight.value = f.light;
  u.uPulse.value = f.pulse;
  u.uShake.value = f.shake;
  u.uSpeak.value = f.speak;
  u.uHear.value = f.hear;
  u.uWork.value = f.work;
  u.uRest.value = f.rest;
  u.uGap.value = f.gap;
  u.uPlay.value = f.play;
  u.uSquash.value = f.squash;
  u.uAlien.value = f.alien;
  u.uDark.value = env.dark ? 1 : 0;
  u.uPixelRatio.value = env.pointRatio ?? env.pixelRatio;
  // WebGL lines occupy one buffer pixel. Match the coverage of a hairline on a 2x canvas.
  u.uLineCoverage.value = env.pointRatio == null ? 1 : env.pointRatio / 2;
  u.uJoy.value = f.joy;
  u.uSorrow.value = f.sorrow;
  u.uAnger.value = f.anger;
  u.uHush.value = f.hush;
  u.uRhythm.value = f.rhythm;
  u.uAttn.value.set(f.attnX, f.attnY, f.attnStrength);
  u.uSpin.value = f.spin ?? 0;
  u.uDrift.value = f.drift ?? 0;
  u.uInner.value = f.inner ?? 0;
  u.uLove.value = f.love ?? 0;
  u.uBurst.value = f.burst ?? 0;
  u.uHeart.value = f.heart ?? 0;
  u.uBeat.value = f.beat ?? 0;
  u.uSpiral.value = f.spiral ?? 0;
  u.uYawn.value = f.yawn ?? 0;
  u.uSpark.value = f.spark ?? 0;
  u.uGleam.value = f.gleam ?? 0;
  u.uVariant.value = f.variant ?? 0;
  u.uPhase.value = f.phase ?? 0;
  u.uAccent.value = f.accent ?? 0;
  u.uSad.value = f.expression === 'sad' ? f.accent : 0;
  u.uAngry.value = f.expression === 'angry' ? f.accent : 0;
  u.uLaugh.value = f.expression === 'laugh' ? f.accent : 0;
  u.uEnergized.value = f.expression === 'energized' ? f.accent : 0;
  u.uSurprise.value = f.expression === 'surprise' ? f.accent : 0;
  u.uLoveAct.value = f.expression === 'love' ? f.accent : 0;
  u.uLoveCol.value.fromArray(env.dark ? LOVE_RGB.dark : LOVE_RGB.light);
  // the hand: where the pointer meets the soul's plane, and the wake of its recent motion (see forces.js)
  const hand = env.hand;
  if (hand) {
    u.uPtr.value.set(hand.x, hand.y, hand.presence, hand.still ?? 0);
    for (let i = 0; i < 8; i++) {
      const w = hand.wake[i];
      u.uWake.value[i].set(w.x, w.y, w.vx, w.vy);
      u.uWakeAge.value[i] = w.age;
    }
  }
  const [a, b] = env.colours ?? colours(f, env.dark);
  u.uColor.value.setRGB(a[0], a[1], a[2]);
  u.uColor2.value.setRGB(b[0], b[1], b[2]);
}

/** Small deterministic random source so every reload grows the same tree and field. */
export function rng(seed = 1) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** What each body can show. A body never fakes a channel it lacks (Soul principle SF-007). */
export const CAPABILITY_KEYS = [
  'breath',
  'attention',
  'tension',
  'speech',
  'thinking',
  'reach',
  'droop',
  'squash',
  'hush',
  'gaze',
  'mouth',
];

/** The uniforms that carry each capability: a body that declares one must read one of them (the checks hold it to this). */
export const CAPABILITY_UNIFORMS = {
  breath: ['uBreath'],
  attention: ['uAttn'],
  tension: ['uTension'],
  speech: ['uSpeak'],
  thinking: ['uInward'],
  reach: ['uReach'],
  droop: ['uSorrow', 'uLift'],
  squash: ['uSquash'],
  hush: ['uHush'],
  gaze: ['uAttn'],
  mouth: ['uSpeak'],
};

/** Expression channels a shader can read, by uniform name; the checks use this to test what each body draws. */
export const UNIFORM_CHANNELS = {
  uBreath: ['breathDepth', 'breathRate'],
  uFlow: ['energy', 'tension'],
  uEnergy: ['energy'],
  uTension: ['tension'],
  uOpenness: ['openness'],
  uCoherence: ['coherence'],
  uInward: ['inward'],
  uReach: ['reach'],
  uScan: ['scan'],
  uLift: ['lift'],
  uLight: ['light'],
  uWork: ['work'],
  uRest: ['rest'],
  uGap: ['gap'],
  uJoy: ['joy'],
  uSorrow: ['sorrow'],
  uAnger: ['anger'],
  uHush: ['hush'],
  uAttn: ['attnStrength', 'attnX', 'attnY'],
};
