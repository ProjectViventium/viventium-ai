/** Shared Soulface body. Draws from the same frame as the Field. */
import { GLINT, HAND, UNIFORMS, applyFrame, makeUniforms, rng } from './common.js';

export const meta = {
  id: 'tree',
  name: 'Tree',
  can: {
    breath: 'the crown rises and falls',
    attention: 'it leans towards you',
    tension: 'the leaves tremble',
    speech: 'the leaves rustle in waves',
    thinking: 'the branches draw in; light gathers at the core',
    reach: 'leaves drift out and back; the old growth glows',
    droop: 'the branches droop; leaves fall',
    squash: 'the crown squashes',
    hush: 'it holds still; sap flows inside',
    gaze: false,
    mouth: false,
  },
  heart: 'morph',
};

const MAX_ORDER = 4;
const LEAF = 0.08; // a leaf's length in soul units
const HEIGHT = 1.92; // root foot to the top of the crown
const BASE = -1.02; // where it stands
const GOLDEN = 2.39996;
const BIRDS = 6;
const LANDER = 5;
const GLINTS = 150;
const FRUIT = 22;
const MOTES = 56;
const HEADINGS = 16;

/** Uniforms and small helpers every tree shader shares (after UNIFORMS). */
const TREE = /* glsl */ `
uniform vec3 uCrown;
uniform float uBase;
uniform float uTurn;
uniform float uViewH;
uniform vec4 uGust;   // front, direction (1 right, -1 left), strength, unused
uniform vec4 uSap;    // phase, brightness, unused, unused
uniform vec4 uSeason; // spring, summer, autumn, winter
uniform vec4 uDay;    // night, dawn, day, dusk
uniform vec4 uEvent;  // seconds into the spark, seconds into the gleam, ripeness, the gold leaf found
uniform float uHandOn; // a hand is near or its wake still moves (else its forces are skipped)
float sq(float x){ return x * x; }
float right0(float x){ return smoothstep(-0.1, 0.5, x); }
vec2 turn2(vec2 p, float a){ float c = cos(a), s = sin(a); return vec2(c * p.x - s * p.y, s * p.x + c * p.y); }
vec3 turnY(vec3 p, float a){ float c = cos(a), s = sin(a); return vec3(c * p.x + s * p.z, p.y, -s * p.x + c * p.z); }
// joy at its peak: a band of gold light crossing the tree from lower left to upper right
float gleamAt(vec2 rel){ return uGleam * exp(-sq(dot(rel, vec2(0.78, 0.62)) - (uEvent.y * 1.8 - 2.0)) * 4.5); }
`;

/** Pixels per soul unit at a point's depth (vertex shaders only). */
const PX = /* glsl */ `
float pxPerUnit(vec4 mv){ return projectionMatrix[1][1] * 0.5 * uViewH / max(0.1, -mv.z); }
`;

/** Bending shared by limbs, leaves, fruit and birds: posture, lean, air. w: 0 at the foot, 1 at the outermost twigs. */
const BEND = /* glsl */ `
float leanIn(){ return uAttn.z * smoothstep(0.62, 0.8, uOpenness) + uHear * 0.6; }
vec3 bend(vec3 p, float w){
  float h = clamp((p.y - uBase) / 2.3, 0.0, 1.0);
  vec2 c = p.xz - uCrown.xz;
  float radial = length(c);
  // posture: open, drawn in, drooping or lifted
  float open = (uOpenness - 0.55) * 0.5 - uInward * 0.34 - uRest * 0.18 + uJoy * 0.06 - max(uLove, uLoveAct) * 0.19 + uPulse * 0.24 + uBreath * 0.012
             + uScan * 0.05 * sin(uTime * 0.9);
  p.xz = uCrown.xz + c * (1.0 + open * w);
  float droop = uSorrow * 0.36 + uAnger * 0.08 + uRest * 0.16 + max(0.0, -uLift) * 0.08;
  p.y += (uJoy * 0.1 + uInward * 0.07 - droop) * radial * w;
  p.y += (max(0.0, uLift) * 0.06 + uBreath * 0.03) * w + uYawn * 0.16 * h;
  // listening leans in: it bows a little towards you; attention turns it to where it looks
  float hh = h * h;
  float lean = leanIn() * 0.15;
  p.z += lean * hh * 2.2;
  p.y -= lean * hh * 0.35;
  p.x += uAttn.x * uAttn.z * 0.2 * hh;
  p.y += uAttn.y * uAttn.z * 0.07 * hh;
  // The roots stay put. The whole crown bows, braces or lifts before its leaves respond.
  if (uSad + uAngry + uLaugh > 0.0) {
    float laugh = uLaugh * (0.6 + 0.4 * sin(uPhase * (12.57 + 6.28 * uVariant)));
    p.xz -= c * w * (0.12 * uAngry + 0.16 * uLaugh);
    p.y += w * (0.18 * uAngry + 0.16 * laugh - uSad * (0.055 + radial * 0.11));
    float bow = uVariant * (0.22 * uSad - 0.28 * uAngry + 0.13 * laugh);
    p += turnY(vec3(bow * hh, 0.0, 0.0), -uTurn);
  }
  // the air: a slow sway, livelier with energy, and now and then a gust crossing the crown
  float calm = 1.0 - uHush * 0.7;
  float sway = (sin(uFlow * 0.8 + p.y * 1.3) * (0.02 + uEnergy * 0.03) + sin(uFlow * 1.9 + p.x * 2.1) * 0.01) * calm;
  float gust = uGust.z * exp(-sq(p.x * uGust.y - uGust.x) * 3.5) * calm;
  p.x += (sway * 1.4 + gust * uGust.y * 0.08) * w;
  p.z += cos(uFlow * 0.6 + p.y) * (0.012 + uEnergy * 0.014) * w * calm;
  p.y -= gust * 0.02 * w;
  // tension: a fine tremble; a bad result shakes it
  p.x += sin(uTime * 36.0 * uRhythm + p.y * 5.0) * uShake * 0.04 * w;
  p.xy += vec2(sin(uTime * 31.0 + p.y * 17.0), cos(uTime * 27.0 + p.x * 13.0)) * uTension * 0.0035 * w;
  float s = uPulse * uSquash;
  p.y = mix(p.y, uCrown.y + (p.y - uCrown.y) * (1.0 - s * 0.12), w);
  return p;
}
`;

// ── limbs: luminous fibres, one camera-facing strip per limb ────────────────
const limbVertex = /* glsl */ `
${UNIFORMS}
${TREE}
${PX}
${HAND}
${BEND}
attribute vec3 aPrev;
attribute vec3 aNext;
attribute vec4 aInfo; // radius, side (-1, 1), along the sap's path, order
attribute vec4 aMore; // flex, age (1 the trunk), reach (0 the roots, 1 the outermost twigs), seed
varying float vS;
varying float vPx;
varying float vAlong;
varying vec4 vM;
varying vec3 vV;
void main(){
  float w = aMore.x;
  vec3 p = bend(position, w);
  vec3 a = bend(aPrev, w);
  vec3 b = bend(aNext, w);
  vec3 give = uHandOn > 0.5 ? handForce(p, 0.3 * w) : vec3(0.0);
  p += give;
  a += give;
  b += give;
  float fade = uFade;
#ifdef MIRROR
  // its reflection in the still glass it stands on: upside down, broken by a slow ripple, fading with depth
  float under = max(0.0, p.y - uBase);
  p.y = 2.0 * uBase - p.y;
  a.y = 2.0 * uBase - a.y;
  b.y = 2.0 * uBase - b.y;
  float ripple = sin(under * 26.0 - uTime * 1.7) * 0.012 * under;
  p.x += ripple;
  fade *= (uDark > 0.5 ? 0.3 : 0.15) * exp(-under / 0.42);
#endif
  vec4 mv = modelViewMatrix * vec4(p, 1.0);
  vec3 t = mat3(modelViewMatrix) * (b - a);
  vec3 side = cross(t, mv.xyz);
  float sl = length(side);
  side = sl > 1e-9 ? side / sl : vec3(1.0, 0.0, 0.0);
  // never thinner than about a pixel and a half: a thinner twig fades instead of breaking up
  float ppu = pxPerUnit(mv);
  float px = aInfo.x * ppu;
  float rr = max(px, 0.8) / ppu;
  // the strip lies on the limb's near surface, so a branch or root growing out of it is hidden until it leaves the limb
  mv.xyz += normalize(-mv.xyz) * rr * 0.92 + side * rr * aInfo.y;
  gl_Position = projectionMatrix * mv;
  // light from the upper left of the screen: +1 is the lit edge
  vS = aInfo.y * (dot(side.xy, vec2(-0.55, 0.83)) >= 0.0 ? 1.0 : -1.0);
  vPx = px;
  vAlong = aInfo.z;
  vM = vec4(aMore.y, aMore.z, aMore.w, aInfo.y * side.y);
  vec4 cv = modelViewMatrix * vec4(uCrown, 1.0);
  vV = vec3(mv.xy - cv.xy, fade * clamp(px / 0.8, 0.0, 1.0));
}`;

const limbFragment = /* glsl */ `
${UNIFORMS}
${TREE}
${GLINT}
varying float vS;
varying float vPx;
varying float vAlong;
varying vec4 vM;
varying vec3 vV;
void main(){
  float e = abs(vS);
  float aa = fwidth(vS) * 1.3 + 1e-4;
  // roots sink into the glass as they leave the tree
  float alpha = (1.0 - smoothstep(1.0 - aa, 1.0, e)) * vV.z * (1.0 - smoothstep(0.25, 1.0, -vM.y));
  if (alpha < 0.004) discard;
  float wide = smoothstep(1.4, 5.0, vPx);
  float lit = 0.5 + 0.5 * vS;
  float age = vM.x;
  float reach = vM.y;
  float right = smoothstep(-0.1, 0.5, vV.x);
  float centre = exp(-vS * vS * 9.0);
  // sap: beads of light running along the fibres (out from the roots; inward while it thinks)
  float ph = fract(vAlong * 1.7 - uSap.x);
  float sap = exp(-sq(ph - 0.5) * 70.0) * uSap.y * (1.0 - uGap * right);
  // remembering lights the old growth; thinking gathers light at the core
  float old = uReach > 0.001 ? uReach * smoothstep(0.3, 0.9, age) * (0.6 + 0.4 * sin(uTime * 1.4 - vAlong * 2.5)) : 0.0;
  float core = uInward * smoothstep(0.55, 1.0, age) * smoothstep(0.2, 1.1, vAlong);
  // searching: a beam sweeps the crown, lighting the outer twigs
  float beam = uScan > 0.001 ? uScan * smoothstep(0.55, 1.0, reach) * exp(-sq(vV.x - uAttn.x * 1.8) * 1.6) : 0.0;
  // energy at its peak: light races up from the roots and crackles along the limbs
  float front = 0.0;
  float crackle = 0.0;
  if (uSpark > 0.001) {
    front = uSpark * exp(-sq(vAlong - uEvent.x * 2.4 + 0.4) * 60.0) * (0.4 + 0.6 * centre);
    crackle = uSpark * glint(vec2(vAlong * 9.0, vS * 0.7), 3.0, floor(uTime * 12.0), 0.84);
  }
  // joy at its peak: a gleam of gold crosses the tree
  float gleam = uGleam > 0.001 ? gleamAt(vV.xy) : 0.0;
  vec3 col;
  if (uDark > 0.5) {
    vec3 glow = mix(uColor, vec3(1.0), 0.45);
    vec3 glass = uColor * mix(0.16, 0.34, lit) + vec3(0.015, 0.02, 0.028);
    float e2 = e * e;
    float rim = e2 * e2 * e2 * e * (0.3 + 0.7 * lit);
    float shine = exp(-sq((vS - 0.52) / 0.14)) * 0.55 + exp(-sq((vS + 0.62) / 0.1)) * 0.12;
    float fibre = 0.5 + 0.5 * sin(vS * 11.0 + vAlong * 6.0 * age + vM.z * 6.2831);
    col = glass * (0.85 + 0.3 * fibre) + glow * (rim * 0.9 + centre * 0.16 + shine * wide);
    col = mix(mix(uColor, vec3(1.0), 0.3) * 0.7, col, wide);
    col *= mix(0.8, 1.15, uLight);
    col += glow * (sap * (0.3 + 0.7 * centre) * 1.2 + (old * 0.75 + core * 0.6) * (0.3 + 0.7 * centre) + beam * 0.8 + front * 1.5 + crackle * 1.3);
    col += vec3(1.0, 0.84, 0.48) * gleam * (0.35 + 0.65 * rim);
  } else {
    vec3 graphite = mix(vec3(0.15, 0.16, 0.19), uColor * 0.38, 0.24);
    col = graphite * (0.8 + 0.36 * lit) + vec3(0.9) * pow(max(vS, 0.0), 5.0) * 0.28 * wide;
    col = mix(graphite * 1.12, col, wide);
    vec3 glow = mix(uColor, vec3(1.0), 0.12);
    col = mix(col, glow, clamp(sap * (0.4 + 0.6 * centre) + (old * 0.6 + core * 0.5) * (0.3 + 0.7 * centre) + beam * 0.6 + front + crackle, 0.0, 1.0));
    col = mix(col, vec3(0.82, 0.56, 0.1), gleam * 0.65);
  }
  // winter: snow resting on the upper side of the wider limbs
  float snow = uSeason.w * smoothstep(0.3, 0.8, vM.w) * smoothstep(0.6, 3.0, vPx);
  col = mix(col, uDark > 0.5 ? vec3(0.84, 0.9, 0.97) : vec3(0.98, 0.99, 1.0), snow * 0.8);
  col = mix(col, col * vec3(0.96, 0.56, 0.28) + vec3(0.085, 0.02, 0.0), uSad);
  if (uAngry > 0.0) {
    float heat = sq(max(0.0, cos(vAlong * 5.0 - uPhase * 15.0)));
    vec3 ruby = col * vec3(1.12, 0.34, 0.43) + vec3(0.1, 0.0, 0.02);
    col = mix(col, ruby + vec3(1.0, 0.54, 0.09) * centre * heat, uAngry);
  }
  // Warmth travels along the sap path before each twig flowers.
  if (uLoveAct > 0.0) {
    float path = fract(vAlong * 0.25 - uPhase * 4.0 + 0.5) - 0.5;
    float wave = exp(-sq(path * 12.8)) * (1.0 - uPhase * 0.8);
    vec3 rose = mix(vec3(0.81, 0.12, 0.29), vec3(1.0, 0.78, 0.62), centre);
    col = mix(col, rose, uLoveAct * (0.24 + 0.19 * uBeat + 0.52 * wave));
    col += rose * wave * min(0.48, uLoveAct * 5.0);
  }
  col *= 1.0 - uGap * 0.7 * right;
  gl_FragColor = vec4(col, alpha);
}`;

// ── leaves: translucent blades, one quad each, sorted back to front ─────────
const leafVertex = /* glsl */ `
${UNIFORMS}
${TREE}
${PX}
${HAND}
${BEND}
attribute vec3 aDir;
attribute vec2 aCorner; // across (-1, 1), along (0 at the stalk, 1 at the tip)
attribute vec4 aSeed;   // tone, size, fall, kind (blossom above 0.94; the gold leaf is 2)
attribute vec3 aMore;   // flex, shade (0 deep inside, 1 on the outside), roll at rest
attribute vec4 aCloud;  // which way it faces out of its cloud of leaves; how far along the sap's path it grows
varying vec2 vUv;
varying vec4 vShape; // its blend of blade shapes (two weights), a curve, how wide its midrib draws
varying vec4 vFx;    // veins shown (near leaves), light, bloom, alpha
varying vec3 vBody;  // its colour, worked out once per leaf (and at each end of the blade: tips are younger, lighter)
varying vec3 vEdge;  // the light along its margin and midrib
varying vec3 vPetal; // a blossom's colour
varying float vGold;
void main(){
  float s1 = fract(aSeed.x * 17.13);
  float s2 = fract(aSeed.x * 61.7 + aSeed.y * 3.1);
  float kind = aSeed.w;
  float gold = step(1.5, kind);
  float blossom = step(0.94 - uSeason.x * 0.1, kind) * step(kind, 1.5);
  vec3 c = bend(position, aMore.x);
  vec3 dir = aDir;
  // winter rests a third of the leaves; the others stay, frosted
  float rests = uSeason.w * step(aSeed.z, 0.3) * (1.0 - gold);
  // leaves let go and drift down when it is sad or tired, and a few in autumn; they settle on the glass and fade
  float letGo = step(aSeed.z, uSorrow * 0.07 + uYawn * 0.03 + uRest * 0.008 + uSeason.z * 0.0035) * (1.0 - gold);
  float fall = fract(uTime * 0.06 + aSeed.x * 3.7);
  float fade = uFade;
  // Fall from the actual twig, then fade into the glass. Use an independent seed so the
  // winter rest cannot hide every departing leaf. The second take rides a crosswind.
  if (uSad > 0.0) {
    letGo = step(s2, 0.024) * (1.0 - gold);
    if (letGo > 0.5 && uPhase >= 0.91) {
      letGo = 0.0;
      fade *= smoothstep(0.91, 1.0, uPhase);
    } else if (letGo > 0.5) {
      float side = smoothstep(-1.25, 1.25, turnY(c, uTurn).x);
      float release = 0.05 + 0.35 * mix(s1, 0.42 * s1 + 0.58 * side, uVariant);
      fall = clamp((uPhase - release) / (0.42 + 0.09 * aSeed.y), 0.0, 1.0);
      float slide = fall * (0.25 + 0.75 * fall);
      float arc = sin(fall * 3.14159);
      float breeze = (0.16 + 0.09 * aSeed.y) * sin(fall * 11.0 + 12.0 * s1);
      float sweep = uVariant * (1.0 - side) * (1.18 * slide + 0.44 * arc);
      c += turnY(vec3(arc * breeze + sweep, 0.0, 0.17 * arc), -uTurn);
      c.y = mix(c.y, uBase + 0.015, slide);
    }
  } else if (letGo > 0.5) {
    c.x += sin(fall * 8.0 + s1 * 20.0) * 0.22 * fall;
    c.z += cos(fall * 6.0 + s2 * 13.0) * 0.12 * fall;
    c.y = max(c.y - fall * 2.7, uBase + 0.006);
  }
  float fallen = letGo * fall;
  // A flare rises through the boughs, or a hot wind combs them sideways.
  float flare = 0.0;
  if (uAngry > 0.0) {
    flare = sq(max(0.0, cos(16.0 * uPhase - 5.0 * c.y)));
    float lengthen = uAngry * (0.08 + 0.24 * flare) * s2 * s2;
    c += turnY(vec3(-uVariant, 1.0 - uVariant * 0.72, 0.0) * lengthen, -uTurn);
  }
  // a surprise bursts the crown; remembering lets leaves drift out and back
  if (uBurst + uReach > 0.001) c += normalize(c - uCrown + 1e-4) * (uBurst * (0.22 + 0.6 * s1) + uReach * 0.08 * (0.5 + 0.5 * sin(uTime * 1.1 + s1 * 30.0)));
  // the hand: a quick hand streams the leaves aside; a hand held still gathers them
  if (uHandOn > 0.5) c += handForce(c, 1.35);
  // energy at its peak: the crown shivers
  if (uSpark > 0.001) c += vec3(sin(uTime * 41.0 + s1 * 90.0), cos(uTime * 37.0 + s2 * 80.0), 0.0) * uSpark * 0.007;
  // the blade's weight: it hangs when sad or resting and lifts with joy
  dir = normalize(dir + vec3(0.0, uJoy * 0.3 - uSorrow * 0.9 - uRest * 0.6, 0.0) + 1e-4);
  vec4 mv = modelViewMatrix * vec4(c, 1.0);
  vec4 cv = modelViewMatrix * vec4(uCrown, 1.0);
  vec2 rel = mv.xy - cv.xy;
  float back = smoothstep(-0.25, 1.2, cv.z - mv.z);
  vec3 V = normalize(-mv.xyz);
  vec3 A = mat3(modelViewMatrix) * dir;
  // The gold leaf always shows you its face.
  A = mix(A, vec3(0.5 + sin(uTime * 2.6) * 0.3 * uEvent.w, 0.86, 0.1), gold * 0.8);
  vec3 Ap = A - V * dot(A, V);
  float al = length(Ap);
  vec3 Au = al > 1e-4 ? Ap / al : vec3(0.0, 1.0, 0.0);
  vec3 across = cross(V, Au);
  // roll: how the blade faces you. It flutters; gusts and speech turn leaves over in waves; listening turns them to you
  float calm = 1.0 - uHush * 0.6;
  float roll = aMore.z;
  roll += sin(uTime * (1.3 + s1 * 1.7) * (1.0 + uTension * 1.6) + s1 * 40.0) * (0.2 + uTension * 0.55) * calm;
  if (uGust.z > 0.001) roll += uGust.z * exp(-sq(c.x * uGust.y - uGust.x + s1 * 0.2) * 4.0) * 2.8 * (0.55 + 0.45 * s2) * calm;
  if (uSpeak > 0.001) roll += sin(uTime * 7.0 - length(rel) * 7.0) * uSpeak * 0.9 * uRhythm;
  float gleam = uGleam > 0.001 ? gleamAt(rel) : 0.0;
  roll += gleam * 2.6 * (0.5 + 0.5 * s2);
  // listening (and watching, very still) turns the leaves to face you
  float facing = max(clamp(leanIn(), 0.0, 1.0), uAttn.z * smoothstep(0.84, 0.92, uCoherence));
  roll *= (1.0 - 0.7 * facing) * (1.0 - gold * 0.85);
  roll += fallen * 12.0;
  float face = cos(roll);
  float size = ${LEAF.toFixed(3)} * (0.7 + 0.6 * aSeed.y) * (1.0 + max(0.0, uPulse) * 0.35 + uBreath * 0.03) * (1.0 - rests);
  size *= 1.0 + uSad * letGo * smoothstep(0.0, 0.15, fall) * 0.54;
  // the gold leaf: a little larger than most, and larger still while the hand rests on it
  size = mix(size, ${LEAF.toFixed(3)} * (1.3 + 0.35 * uEvent.w), gold);
  float halfW = size * (0.18 + 0.12 * s2) * max(0.2, abs(face)) * (1.0 - uRest * 0.35);
  float halfL = size * max(0.42, al) * 0.5;
  vec3 mid = mv.xyz + Au * halfL;
  // a blossom opens with joy, with love and in spring: the quad becomes a square at the twig's end
  float bloom = blossom * max(smoothstep(0.35, 0.8, max(uJoy, uLove * 1.1)), uSeason.x * 0.9);
  if (uLaugh > 0.0) {
    float burst = 0.5 - 0.5 * cos(uPhase * (12.57 + 6.28 * uVariant) - rel.x * 2.2);
    bloom = max(bloom, step(0.88, kind) * (1.0 - gold) * uLaugh * (0.45 + 0.55 * burst));
    size *= 1.0 + uLaugh * burst * 0.62;
  }
  if (bloom > 0.001) {
    float r = size * 0.45;
    mid = mix(mid, mv.xyz + Au * r, bloom);
    halfL = mix(halfL, r, bloom);
    halfW = mix(halfW, r, bloom);
  }
  mv.xyz = mid + Au * halfL * (aCorner.y * 2.0 - 1.0) + across * halfW * aCorner.x;
  gl_Position = projectionMatrix * mv;
  // light from the upper left, in front: each cloud of leaves is bright on that side and darker beneath, and a leaf
  // turned to the light is brighter still
  vec3 L = normalize(vec3(-0.45, 0.8, 0.4));
  vec3 N = V * face - across * sin(roll);
  float clump = dot(normalize(mat3(modelViewMatrix) * aCloud.xyz), L);
  float lit = clamp(0.52 + 0.45 * clump + 0.28 * dot(N, L), 0.1, 1.25);
  float ppu = pxPerUnit(mv);
  vShape = vec4(s1, fract(s1 * 5.3), (s2 - 0.5) * 0.4, max(0.07, 1.6 / max(1.0, halfW * ppu)));
  float glow = uScan > 0.001 ? uScan * aMore.y * exp(-sq(rel.x - uAttn.x * 1.8) * 1.6) * 0.55 : 0.0;
  // when a bead of sap reaches its twig the leaf lights up: rings of light run out through the crown
  glow += exp(-sq(fract(aCloud.w * 1.7 - uSap.x) - 0.5) * 60.0) * uSap.y * 0.45 * (1.0 - uGap * right0(rel.x));
  if (uSpark > 0.001) glow += uSpark * step(0.94, fract(s2 * 91.7 + floor(uTime * 14.0) * 0.371)) * 0.7;
  float right = right0(rel.x);
  float alpha = fade * (1.0 - uGap * 0.7 * right) * (1.0 - letGo * smoothstep(0.82, 1.0, fall)) * (1.0 - uHeart * 0.24);
  // its colour, once for the whole leaf: the soul's colour or its companion, lit as its cloud is lit, younger and lighter
  // towards the tip, silvery underneath, sinking into the night (or the pearl) deeper in the crown
  float dark = step(0.5, uDark);
  float tone = aSeed.x;
  float under = face >= 0.0 ? 0.0 : 1.0;
  float yv = aCorner.y;
  float dim = clamp(back * 0.75 + (1.0 - aMore.y) * 0.35, 0.0, 1.0) * (1.0 - gold);
  vec3 base = mix(uColor, uColor2, fract(tone * 3.7)) * (0.92 + 0.16 * fract(tone * 11.3));
  vec3 body;
  vec3 edge;
  if (dark > 0.5) {
    body = base * (0.22 + 0.8 * lit) * (0.8 + 0.32 * yv) * mix(0.82, 1.18, uLight);
    body = mix(body, mix(base, vec3(0.9, 0.95, 1.0), 0.55) * (0.55 + 0.4 * lit), under * 0.5);
    edge = mix(base, vec3(1.0), 0.6) * (0.4 + 0.6 * lit);
  } else {
    body = base * (0.45 + 0.6 * lit) * (0.86 + 0.18 * yv);
    body = mix(body, mix(base, vec3(1.0), 0.45), under * 0.4);
    edge = vec3(1.0);
  }
  // seasons: young leaves in spring, autumn copper on about one in ten, frost in winter
  body *= 1.0 + uSeason.x * 0.1 * yv;
  float turned = uSeason.z * smoothstep(0.92, 0.95, aMore.y * 0.3 + s2 * 0.7) * (1.0 - gold);
  if (turned > 0.001) {
    vec3 autumn = dark > 0.5 ? mix(vec3(1.0, 0.55, 0.24), vec3(0.94, 0.33, 0.22), fract(tone * 7.3)) : mix(vec3(0.8, 0.36, 0.06), vec3(0.66, 0.2, 0.08), fract(tone * 7.3));
    body = mix(body, autumn * (0.55 + 0.45 * lit) * (0.85 + 0.25 * yv), 0.8 * turned);
  }
  if (uSeason.w > 0.001) {
    vec3 frost = dark > 0.5 ? vec3(0.86, 0.93, 1.0) : vec3(0.97, 0.99, 1.0);
    body = mix(body, mix(base, frost, 0.6) * (0.6 + 0.4 * lit), 0.35 * uSeason.w);
    edge += frost * uSeason.w * dark;
  }
  vec3 far = dark > 0.5 ? vec3(0.03, 0.04, 0.05) : vec3(0.92, 0.93, 0.94);
  body = mix(body, far, dim * (dark > 0.5 ? 0.62 : 0.4));
  edge *= 1.0 - dim * 0.6;
  // light that runs through it: sap, a beam while searching, crackle at energy's peak, a gold gleam at joy's peak
  body += (dark > 0.5 ? mix(uColor, vec3(1.0), 0.5) : uColor * 0.25 - 0.1) * glow * 0.6;
  if (gleam > 0.001) body = mix(body, (dark > 0.5 ? vec3(1.0, 0.8, 0.36) : vec3(0.86, 0.58, 0.06)) * (0.8 + 0.35 * lit), min(gleam, 1.0) * 0.8);
  // Amber runs from the tips to the centre, or burns across the crown from one side.
  if (uSad > 0.0) {
    float delay = mix(1.0 - aMore.y, clamp(0.5 + 0.32 * rel.x, 0.0, 1.0), uVariant);
    float change = uSad * smoothstep(0.0, 0.16, uPhase - 0.14 * delay);
    vec3 copper = mix(vec3(0.72, 0.21, 0.045), vec3(1.0, 0.76, 0.3), s1);
    copper.g *= 1.0 - uVariant * 0.28;
    body = mix(body, copper * (0.44 + 0.55 * lit + 0.32 * fallen), 0.9 * change);
    edge = mix(edge, vec3(1.0, 0.8, 0.32), change);
  }
  if (uAngry > 0.0) {
    vec3 ember = mix(vec3(0.42, 0.035, 0.09), vec3(1.0, 0.16, 0.065), s1);
    ember.b += uVariant * 0.19;
    ember += vec3(0.64, 0.46, 0.1) * flare * s2;
    body = mix(body, ember * (0.47 + 0.61 * lit), uAngry * 0.94);
    edge = mix(edge, vec3(1.0, 0.47, 0.13), uAngry);
  }
  // Luminous flowers above a gradient of violet shade and peach leaf tips.
  if (uHeart > 0.0) {
    vec3 shade = mix(vec3(0.16, 0.12, 0.29), vec3(0.83, 0.57, 0.55), lit * yv);
    body = mix(body, shade, uHeart * 0.61);
    edge *= 1.0 - uHeart * 0.26;
  }
  vBody = body;
  vEdge = edge;
  // blossoms: pale and luminous with the soul's tint, rose for love
  vPetal = uLove > uJoy ? (dark > 0.5 ? vec3(1.0, 0.52, 0.66) : vec3(0.8, 0.2, 0.38)) : (dark > 0.5 ? mix(vec3(1.0, 0.92, 0.96), uColor, 0.22) : mix(vec3(0.98, 0.84, 0.9), uColor, 0.35));
  vPetal = mix(vPetal, mix(vec3(1.0, 0.54, 0.76), vec3(0.15, 0.91, 0.83), uVariant), uLaugh * 0.84);
  // veins show only on leaves near enough (long enough on screen) to carry them
  vFx = vec4(1.0 - smoothstep(0.03, 0.08, 0.5 / max(1.0, halfL * ppu)), lit, bloom, min(1.0, alpha * (dark > 0.5 ? 0.92 : 0.95) * (1.0 - dim * 0.22)));
  vGold = gold;
  vUv = aCorner;
}`;

const leafFragment = /* glsl */ `
${UNIFORMS}
${TREE}
varying vec2 vUv;
varying vec4 vShape;
varying vec4 vFx;
varying vec3 vBody;
varying vec3 vEdge;
varying vec3 vPetal;
varying float vGold;
void main(){
  float y = clamp(vUv.y, 0.0, 1.0);
  float x = vUv.x - vShape.z * (y - y * y) * 2.0;
  // the blade: a lance, an oval or a broad-tipped leaf (each its own blend), pointed at the tip; a five-petalled
  // flower when it blooms
  float sr = sqrt(1.0 - y);
  float hw = mix(mix(sqrt(y) * (1.0 - y) * 2.6, 4.0 * y * (1.0 - y), vShape.x), y * sr * 2.6, vShape.y * 0.45) * mix(1.0, sr, 0.35);
  float d = abs(x) - hw;
  float bloom = vFx.z;
  if (bloom > 0.001) {
    vec2 q = vec2(vUv.x, vUv.y * 2.0 - 1.0);
    d = mix(d, length(q) - (0.5 + 0.42 * abs(cos(atan(q.y, q.x) * 2.5))), bloom);
  }
  float aa = fwidth(d) + 1e-4;
  float alpha = (1.0 - smoothstep(-aa, aa, d)) * vFx.w;
  if (alpha < 0.01) discard;
  // inside the blade: light through its middle, a glassy margin, a midrib, and faint veins on the near leaves
  float inner = 1.0 - clamp(abs(x) / max(hw, 1e-3), 0.0, 1.0);
  float rim = smoothstep(-0.25, 0.0, d);
  float rib = (1.0 - smoothstep(0.0, vShape.w, abs(x))) * smoothstep(0.02, 0.1, y) * (1.0 - smoothstep(0.8, 0.98, y)) * (1.0 - bloom);
  float vein = vFx.x > 0.001 ? (1.0 - smoothstep(0.0, 0.18, abs(fract(y * 5.0 - abs(x) * 1.3) - 0.5) * 2.0)) * vFx.x * inner * (1.0 - bloom) : 0.0;
  vec3 col = uDark > 0.5 ? vBody * (1.0 + 0.16 * inner) + vEdge * (rim * 0.26 + rib * 0.13 + vein * 0.04)
                         : vBody * (1.0 - 0.22 * rim) + vEdge * (rib * 0.12 + vein * 0.04) * (1.0 - rim);
  if (bloom > 0.001) {
    float centre = 1.0 - smoothstep(0.0, 0.35, length(vec2(vUv.x, vUv.y * 2.0 - 1.0)));
    col = mix(col, mix(vPetal, uDark > 0.5 ? vec3(1.0, 0.8, 0.34) : vec3(0.8, 0.52, 0.06), centre * 0.6), bloom);
  }
  // the gold leaf: metal, with a sheen that slides along it now and then, and a glow when the hand finds it
  if (vGold > 0.5) {
    vec3 metal = uDark > 0.5 ? vec3(1.0, 0.82, 0.32) : vec3(0.84, 0.58, 0.04);
    float sheen = exp(-sq(y - fract(uTime * 0.23) * 1.6 + 0.3) * 40.0);
    col = metal * (0.72 + 0.4 * vFx.y + 0.3 * inner) + (rib * 0.25 + sheen * 0.55 + rim * 0.2) * (uDark > 0.5 ? 1.0 : 0.4) + metal * uEvent.w * 0.5;
  }
  gl_FragColor = vec4(col, alpha);
}`;

// ── glints: round, soft stars where a leaf catches the light ───────────────
const glintVertex = /* glsl */ `
${UNIFORMS}
${TREE}
${PX}
${HAND}
${BEND}
attribute vec4 aG; // seed, seed, role (0 the crown, 1 the gold leaf), flex
varying float vI;
varying float vRole;
void main(){
  vec3 c = bend(position, aG.w);
  if (uHandOn > 0.5) c += handForce(c, 1.3);
  vec4 mv = modelViewMatrix * vec4(c, 1.0);
  vec4 cv = modelViewMatrix * vec4(uCrown, 1.0);
  vec2 rel = mv.xy - cv.xy;
  float I;
  if (aG.z < 0.5) {
    // now and then a leaf catches the light: dew at dawn, the moon at night
    float clock = uTime * 0.35 + aG.x * 17.0;
    float lot = fract(sin(floor(clock) * 12.9898 + aG.y * 78.233) * 43758.5453);
    I = step(0.9 - uDay.y * 0.16 - uDay.x * 0.04, lot) * sin(fract(clock) * 3.14159) * (0.45 + 0.4 * uLight);
    // energy at its peak the crown crackles; joy's gleam strews glints as it crosses
    I = max(I, uSpark * step(0.72, fract(aG.y * 91.7 + floor(uTime * 13.0) * 0.371)) * 1.4);
    I = max(I, step(0.35, aG.x) * gleamAt(rel) * 1.3);
  } else {
    // the gold leaf: a slow glint every nine seconds or so, and a steady glow when the hand finds it
    I = sq(sq(max(0.0, sin(uTime * 0.7 + 1.0)))) * 1.1 + uEvent.w * (0.8 + 0.3 * sin(uTime * 5.0));
  }
  I *= uFade * (1.0 - uGap * 0.8 * smoothstep(-0.1, 0.5, rel.x));
  gl_Position = projectionMatrix * mv;
  gl_PointSize = I > 0.01 ? (0.075 + 0.05 * aG.y) * pxPerUnit(mv) * (0.55 + 0.45 * min(I, 1.0)) : 0.0;
  vI = I;
  vRole = aG.z;
}`;

const glintFragment = /* glsl */ `
${UNIFORMS}
varying float vI;
varying float vRole;
void main(){
  vec2 q = gl_PointCoord * 2.0 - 1.0;
  float r2 = dot(q, q);
  if (r2 >= 1.0) discard;
  float core = exp(-r2 * 30.0);
  float halo = exp(-r2 * 7.0) * 0.3;
  float rays = (exp(-abs(q.x) * 26.0) * exp(-q.y * q.y * 4.0) + exp(-abs(q.y) * 26.0) * exp(-q.x * q.x * 4.0)) * 0.4;
  float a = (core + halo + rays) * (1.0 - r2) * vI;
  if (a < 0.004) discard;
  vec3 gold = uDark > 0.5 ? vec3(1.0, 0.86, 0.5) : vec3(0.8, 0.54, 0.06);
  vec3 tint = uDark > 0.5 ? mix(uColor, vec3(1.0), 0.75) : uColor * 0.45;
  vec3 col = mix(tint, gold, max(vRole, uGleam * 0.85));
  // on pearl a white glint would vanish: it is the soul's colour, deep, with a bright heart
  if (uDark < 0.5) col = mix(col, vec3(1.0), core * 0.55);
  gl_FragColor = vec4(col, min(1.0, a * (uDark > 0.5 ? 1.0 : 1.25)));
}`;

// ── birds: a landing bird in profile, birds in flight with beating wings ────
const birdVertex = /* glsl */ `
${UNIFORMS}
${TREE}
${BEND}
uniform vec4 uBirdP[${BIRDS}]; // where (model space) and half its size
uniform vec4 uBirdQ[${BIRDS}]; // wing phase, pose (0 flying, 1 perched), facing, how far it rides its branch
uniform float uBirdA[${BIRDS}];
attribute vec3 aQuad; // corner, corner, which bird
varying vec2 vQ;
varying vec4 vB;
void main(){
  int i = int(aQuad.z + 0.5);
  vec4 P = uBirdP[i];
  vec4 Q = uBirdQ[i];
  vec3 c = Q.w > 0.0 ? bend(P.xyz, Q.w) : P.xyz;
  vec4 mv = modelViewMatrix * vec4(c, 1.0);
  mv.xy += aQuad.xy * P.w;
  gl_Position = projectionMatrix * mv;
  vQ = aQuad.xy;
  vB = vec4(Q.x, Q.y, Q.z, uBirdA[i] * uFade);
}`;

const birdFragment = /* glsl */ `
${UNIFORMS}
${TREE}
varying vec2 vQ;
varying vec4 vB;
float seg(vec2 p, vec2 a, vec2 b){ vec2 pa = p - a, ba = b - a; float h = clamp(dot(pa, ba) / dot(ba, ba), 0.0, 1.0); return length(pa - ba * h); }
float segT(vec2 p, vec2 a, vec2 b, float r0, float r1){ vec2 pa = p - a, ba = b - a; float h = clamp(dot(pa, ba) / dot(ba, ba), 0.0, 1.0); return length(pa - ba * h) - mix(r0, r1, h); }
float ell(vec2 p, vec2 r){ return (length(p / r) - 1.0) * min(r.x, r.y); }
void main(){
  if (vB.w < 0.004) discard;
  vec2 q = vQ;
  float d;
  float eye = 1.0;
  if (vB.y > 0.5) {
    // perched, in profile: it bobs and flicks its tail now and then
    q.x *= vB.z;
    float bob = sin(vB.x * 2.1) * 0.025;
    float flick = pow(max(0.0, sin(vB.x * 0.9)), 12.0) * 0.12;
    vec2 b = q - vec2(0.0, bob);
    float body = ell(turn2(b - vec2(-0.04, -0.04), -0.42), vec2(0.4, 0.24));
    float head = length(b - vec2(0.34, 0.24)) - 0.165;
    float beak = segT(b, vec2(0.46, 0.25), vec2(0.66, 0.2), 0.05, 0.008);
    float tail = segT(b, vec2(-0.3, -0.18), vec2(-0.76, -0.38 + flick), 0.08, 0.035);
    float legs = min(seg(q, vec2(-0.02, -0.25), vec2(0.0, -0.52)), seg(q, vec2(0.08, -0.25), vec2(0.1, -0.52))) - 0.022;
    d = min(min(min(body, head), min(beak, tail)), legs);
    eye = length(b - vec2(0.39, 0.27)) - 0.035;
  } else {
    // in flight: an M of beating wings
    float f = sin(vB.x);
    float f2 = sin(vB.x - 0.75);
    vec2 aq = vec2(abs(q.x), q.y);
    vec2 sh = vec2(0.08, 0.02);
    vec2 el = vec2(0.46, 0.06 + 0.3 * f);
    vec2 tp = vec2(0.95, 0.0 + 0.52 * f2);
    float wing = min(segT(aq, sh, el, 0.085, 0.06), segT(aq, el, tp, 0.06, 0.012));
    float body = ell(q - vec2(0.0, -0.03), vec2(0.1, 0.2));
    float tail = segT(q, vec2(0.0, -0.14), vec2(0.0, -0.34), 0.06, 0.03);
    d = min(min(wing, body), tail);
  }
  float aa = fwidth(d) * 1.2 + 1e-4;
  float a = (1.0 - smoothstep(-aa, aa, d)) * vB.w;
  if (a < 0.004) discard;
  vec3 col = uDark > 0.5 ? mix(uColor, vec3(1.0), 0.72) : vec3(0.11, 0.12, 0.15);
  float e = 1.0 - smoothstep(-aa, aa, eye);
  col = mix(col, uDark > 0.5 ? vec3(0.05, 0.06, 0.08) : vec3(0.95), e);
  gl_FragColor = vec4(col, a);
}`;

// ── fruit spurs: glass fruit at work, heart blossoms in love ───────────────
const fruitVertex = /* glsl */ `
${UNIFORMS}
${TREE}
${PX}
${HAND}
${BEND}
attribute vec4 aF; // when it starts in the ripening, seed, flex, distance from the roots
varying float vR;
varying float vA;
varying vec4 vBud; // tilt, colour, unfolding, iridescence
void main(){
  float stage = clamp((uEvent.z - aF.x) / 0.35, 0.0, 1.0);
  vec3 c = bend(position, aF.z);
  vBud = vec4(0.0);
  if (uLoveAct + uHeart > 0.0) {
    // One performance follows sap up each branch. The other rolls across the canopy.
    if (uHandOn > 0.5) c += handForce(c, 0.3 * aF.z);
    vec4 tip = modelViewMatrix * vec4(c, 1.0);
    float side = clamp(0.5 + tip.x * 0.34, 0.0, 1.0);
    float nearTip = smoothstep(-0.9, 0.42, tip.z - (modelViewMatrix * vec4(uCrown, 1.0)).z);
    float start = mix(max(0.0, aF.w * 0.079 - 0.13), 0.16 * side, uVariant) + 0.034 * aF.y;
    float grow = smoothstep(start, start + 0.12, uPhase)
               * smoothstep(0.0, 0.15, 1.0 - uPhase - start * 0.48);
    float seed = mix(aF.y, 1.0 - aF.y, uVariant);
    float rock = sin(uFlow * 2.7 + aF.y * 18.0);
    float tilt = (0.5 - side) * 0.53 + sin(aF.y * 32.0) * 0.32 + rock * 0.12;
    float crest = max(0.0, sin(uPhase * 25.13 - side * 3.1 - aF.w));
    float radius = grow * (0.072 + 0.116 * seed + 0.018 * nearTip) * (1.0 + (uBeat + crest) * 0.08);
    // Pivot at the bottom point of the heart so it stays on its twig as it opens.
    tip.xy += vec2(-sin(tilt), cos(tilt)) * radius * 0.57;
    gl_Position = projectionMatrix * tip;
    gl_PointSize = 2.0 * radius * pxPerUnit(tip);
    float opening = max(0.0, 1.0 - abs(uPhase - start - 0.1) * 10.0);
    vBud = vec4(tilt, fract(aF.y * 6.1 + 0.34 * uVariant), grow, opening + 0.36 * crest);
    vA = uFade * smoothstep(0.0, 0.32, grow) * (1.0 - uGap * 0.7 * right0(tip.x)) * (0.68 + 0.32 * nearTip);
    vR = 0.0;
    return;
  }
  if (uHandOn > 0.5) c += handForce(c, 0.8);
  float size = 0.03 * (0.3 + 0.7 * stage);
  // it hangs a little below its twig, swaying on its stalk
  c.y -= 0.012 + size + sin(uTime * 1.3 + aF.y * 20.0) * 0.003;
  c.x += sin(uTime * 0.9 + aF.y * 13.0) * 0.004;
  vec4 mv = modelViewMatrix * vec4(c, 1.0);
  gl_Position = projectionMatrix * mv;
  gl_PointSize = stage > 0.001 ? size * 2.0 * pxPerUnit(mv) : 0.0;
  vec4 cv = modelViewMatrix * vec4(uCrown, 1.0);
  vR = stage;
  vA = uFade * smoothstep(0.0, 0.2, stage) * (1.0 - uGap * 0.7 * smoothstep(-0.1, 0.5, mv.x - cv.x));
}`;

const fruitFragment = /* glsl */ `
${UNIFORMS}
varying float vR;
varying float vA;
varying vec4 vBud; // tilt, colour, unfolding, iridescence
void main(){
  vec2 q = gl_PointCoord * 2.0 - 1.0;
  if (uLoveAct + uHeart > 0.0) {
    // Two rounded lobes meeting a taper. Light grazes the petal rims and pools in the folds.
    float c = cos(vBud.x), s = sin(vBud.x);
    vec2 p = vec2(c * q.x - s * q.y, -s * q.x - c * q.y);
    p.x /= 0.53 + vBud.z * (0.38 + vBud.y * 0.12);
    p.y += p.x * 0.08 * sin(vBud.x * 6.0);
    vec2 lobe = vec2(abs(p.x), p.y) - vec2(0.29, 0.19);
    float d = (lobe.x + lobe.y > 0.0 ? length(lobe) : (lobe.x - lobe.y) * 0.7071) - 0.334;
    float aa = fwidth(d) * 0.55 + 1e-4;
    float petal = 1.0 - smoothstep(-aa, aa, d);
    // A peach midrib and fine secondary veins soften into the petal at small sizes.
    float mid = p.x + sin((p.y + 0.57) * 4.8) * vBud.x * 0.09;
    float rib = exp(-abs(mid) * 33.0);
    float line = p.y - abs(mid) * 0.47 - p.x * p.x * 0.68;
    float veins = pow(max(0.0, cos(line * 29.0)), 4.0) * (1.0 - smoothstep(0.04, 0.15, aa));
    float rim = smoothstep(-0.09, 0.02, d);
    vec3 cream = vec3(1.0, 0.88, 0.65);
    vec3 raspberry = mix(vec3(0.92, 0.008, 0.16), vec3(0.86, 0.02, 0.31), uVariant);
    float tone = vBud.y * mix(vBud.y, 1.0, uVariant);
    vec3 rose = mix(raspberry, vec3(1.0, 0.61 + 0.15 * uVariant, 0.62), tone);
    float light = 0.08 + p.y * 0.34 - p.x * 0.17 - sign(mid) * 0.08 + 0.17 * vBud.w;
    vec3 col = mix(rose, cream, light);
    col += cream * (rib * 0.25 + veins * 0.12 + uBeat * 0.1);
    col = mix(col, mix(raspberry * 0.63, cream, uDark), rim * 0.6);
    float halo = pow(max(0.0, 1.0 - d * 2.55), 2.0) * (0.17 + 0.18 * uDark + 0.26 * vBud.w);
    gl_FragColor = vec4(mix(rose, col, petal), vA * mix(halo, 0.92, petal));
    return;
  }
  float r = length(q);
  float aa = fwidth(r) * 1.3 + 1e-4;
  float a = (1.0 - smoothstep(1.0 - aa, 1.0, r)) * vA;
  if (a < 0.01) discard;
  // a glass orb lit from inside: pale and small while young, full and glowing in the soul's companion colour when ripe
  vec3 young = uDark > 0.5 ? mix(uColor, vec3(1.0), 0.35) * 0.8 : uColor * 0.75;
  vec3 ripe = uDark > 0.5 ? mix(uColor2, vec3(1.0), 0.3) * 1.2 : uColor2 * 0.6;
  vec3 col = mix(young, ripe, vR) * (0.55 + 0.5 * (1.0 - r * r));
  col += (uDark > 0.5 ? ripe * 0.5 : vec3(0.0)) * vR * exp(-r * r * 3.0);
  vec2 hi = q - vec2(-0.36, -0.38);
  col += vec3(1.0) * exp(-dot(hi, hi) * 18.0) * (uDark > 0.5 ? 0.75 : 0.55);
  col += mix(young, vec3(1.0), 0.4) * smoothstep(0.72, 1.0, r) * 0.25;
  gl_FragColor = vec4(col, a);
}`;

// ── motes: fireflies at night and at rest, snow in winter ──────────────────
const moteVertex = /* glsl */ `
${UNIFORMS}
${TREE}
${PX}
attribute vec4 aM; // seed, seed, seed, kind (0 firefly, 1 snow)
varying float vA;
varying float vK;
void main(){
  vec3 p;
  float a;
  if (aM.w < 0.5) {
    float t = uTime * (0.12 + aM.x * 0.1) + aM.y * 30.0;
    p = uCrown + vec3(sin(t * 1.3 + aM.x * 9.0) * 1.35, sin(t * 0.9 + aM.y * 7.0) * 0.6 - 0.25, cos(t * 1.1 + aM.x * 5.0) * 0.7);
    float blink = smoothstep(0.55, 1.0, sin(uTime * (1.1 + aM.x) + aM.y * 40.0));
    a = blink * clamp(uRest * 1.2 + uHush * 0.35 + uDay.x * 0.7 * (1.0 - uSeason.w) + (1.0 - uEnergy) * 0.1, 0.0, 1.0);
  } else {
    float f = fract(uTime * (0.025 + aM.x * 0.025) + aM.y);
    p = vec3((aM.z - 0.5) * 3.8 + sin(uTime * 0.5 + aM.x * 20.0) * 0.12, uBase + 2.7 - f * 2.75, (aM.x - 0.5) * 1.6);
    a = uSeason.w * smoothstep(0.0, 0.08, f) * (1.0 - smoothstep(0.9, 1.0, f)) * 0.8;
  }
  vec4 mv = modelViewMatrix * vec4(p, 1.0);
  gl_Position = projectionMatrix * mv;
  gl_PointSize = a > 0.01 ? (aM.w < 0.5 ? 0.055 : 0.026) * pxPerUnit(mv) : 0.0;
  vA = a * uFade;
  vK = aM.w;
}`;

const moteFragment = /* glsl */ `
${UNIFORMS}
varying float vA;
varying float vK;
void main(){
  vec2 q = gl_PointCoord * 2.0 - 1.0;
  float r2 = dot(q, q);
  if (r2 >= 1.0) discard;
  float a = (exp(-r2 * 14.0) * 0.9 + exp(-r2 * 4.0) * 0.25) * (1.0 - r2) * vA;
  if (vK > 0.5) a = (1.0 - smoothstep(0.35, 1.0, r2)) * vA;
  if (a < 0.004) discard;
  vec3 col = vK < 0.5 ? (uDark > 0.5 ? vec3(0.95, 1.0, 0.62) : vec3(0.55, 0.6, 0.08)) : (uDark > 0.5 ? vec3(0.9, 0.95, 1.0) : vec3(0.62, 0.68, 0.76));
  gl_FragColor = vec4(col, a);
}`;

// ── the glass it stands on: a soft pool of light (a soft shadow on pearl) ──
const groundVertex = /* glsl */ `
${UNIFORMS}
${TREE}
varying vec2 vG;
void main(){
  vG = position.xy;
  gl_Position = projectionMatrix * modelViewMatrix * vec4(position.x, uBase - 0.004, position.y, 1.0);
}`;

const groundFragment = /* glsl */ `
${UNIFORMS}
varying vec2 vG;
void main(){
  float r2 = dot(vG, vG) / 1.6;
  float pool = exp(-r2 * 3.2) * (1.0 - r2);
  float foot = exp(-r2 * 34.0);
  vec3 col = uDark > 0.5 ? mix(uColor, vec3(1.0), 0.2) : vec3(0.28, 0.3, 0.34);
  float a = (uDark > 0.5 ? pool * 0.13 + foot * 0.2 : pool * 0.07 + foot * 0.14) * uFade * (0.7 + 0.3 * uLight);
  if (a < 0.003) discard;
  gl_FragColor = vec4(col, a);
}`;

// ── growing the tree (fixed seed: the same tree every time) ─────────────────
const add = (a, b) => [a[0] + b[0], a[1] + b[1], a[2] + b[2]];
const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const scale = (a, k) => [a[0] * k, a[1] * k, a[2] * k];
const dot3 = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const len3 = (a) => Math.hypot(a[0], a[1], a[2]);
const norm = (a) => scale(a, 1 / (len3(a) || 1));
const cross = (a, b) => [
  a[1] * b[2] - a[2] * b[1],
  a[2] * b[0] - a[0] * b[2],
  a[0] * b[1] - a[1] * b[0],
];
const clamp01 = (x) => Math.min(1, Math.max(0, x));
const smooth = (a, b, x) => {
  const t = clamp01((x - a) / (b - a));
  return t * t * (3 - 2 * t);
};
function rotateAbout(v, axis, angle) {
  const k = norm(axis);
  const c = Math.cos(angle);
  const s = Math.sin(angle);
  const kv = cross(k, v);
  const kd = dot3(k, v);
  return [
    v[0] * c + kv[0] * s + k[0] * kd * (1 - c),
    v[1] * c + kv[1] * s + k[1] * kd * (1 - c),
    v[2] * c + kv[2] * s + k[2] * kd * (1 - c),
  ];
}
const perpTo = (d) => norm(cross(d, Math.abs(d[1]) > 0.9 ? [1, 0, 0] : [0, 1, 0]));

/**
 * The tree's form (growth units: the trunk is about one tall). It is cloud-pruned, like a garden pine: sinuous glass
 * limbs, each carrying one layered cloud of leaves, with bare limbs showing between the clouds. Each cloud: azimuth
 * (degrees), distance from the trunk, height, radius, thickness, and how far up the trunk its limb leaves it.
 */
const SHAPE = {
  clouds: [
    [0, 0.05, 2.12, 0.5, 0.3, 1.0],
    [40, 0.72, 1.76, 0.44, 0.25, 0.94],
    [160, 0.7, 1.7, 0.42, 0.24, 0.9],
    [280, 0.75, 1.8, 0.44, 0.25, 0.97],
    [100, 1.1, 1.34, 0.47, 0.26, 0.78],
    [220, 1.14, 1.28, 0.46, 0.25, 0.72],
    [340, 1.08, 1.4, 0.47, 0.26, 0.84],
    [178, 1.5, 0.94, 0.42, 0.22, 0.6],
  ],
  twigs: 6,
  twigLen: 0.95,
  up: [0, 0.05, 0.03, 0.025, 0.03],
  lateral: [0, 0.65, 0.5, 0.42],
  kidLen: 0.66,
  kidTilt: 0.42,
  perTip: [2, 4, 2],
  perMid: [1, 2, 1],
};

/**
 * Grow the tree: limbs (chains of points with radii and the sap's path length), leaves, perches and fruit spurs, all
 * in the soul's units. Pure and deterministic for a seed, so it is testable. `day` only moves the gold leaf.
 */
export function growTree(seed = 11, day = 0, form = SHAPE) {
  const F = { ...SHAPE, ...form };
  const R = rng(seed);
  const chains = [];
  const tips = [];
  // the envelope the growth fills: the cloud being grown; growth near its edge turns back in, and stops at it
  let env = { c: [0, 1.5, 0], r: [1.6, 1.0, 1.6] };
  const outsideOf = (e, p) =>
    Math.hypot((p[0] - e.c[0]) / e.r[0], (p[1] - e.c[1]) / e.r[1], (p[2] - e.c[2]) / e.r[2]);
  const outside = (p) => outsideOf(env, p);
  const UP = F.up;
  const LATERAL = F.lateral;
  let pads = 0;
  function limb(start, dir, length, r0, order, along0, phase, pad = -1, rp = r0) {
    if (order === 2 && pad < 0) pad = pads++;
    const n = [11, 7, 5, 4, 3][order];
    const pts = [start];
    // a branch leaves its parent with a collar, nearly the parent's girth, and narrows over its first stretch
    const rad = [order === 0 ? r0 * 2.3 : Math.max(r0, rp * 0.8)];
    const along = [along0];
    const chain = { pts, rad, along, order, pad };
    chains.push(chain);
    let p = start;
    let d = dir;
    let a = along0;
    let spin = phase;
    const r1 = r0 * (order === 0 ? 0.62 : 0.42);
    for (let i = 1; i <= n; i++) {
      const u = i / n;
      // the trunk climbs in short steps at its foot, so its flare is smooth
      const step = order === 0 ? length * (u ** 1.35 - ((i - 1) / n) ** 1.35) : length / n;
      const wob = order === 0 ? 0.04 : 0.16;
      let pull =
        order === 0
          ? [Math.sin(u * Math.PI * 1.3 + 0.5) * 0.07, 0.02, Math.cos(u * Math.PI) * 0.025]
          : [0, UP[order], 0];
      const out = outside(p);
      if (order >= 1 && out > 0.8) pull = add(pull, scale(norm(sub(env.c, p)), (out - 0.8) * 0.65));
      d = norm(add(d, add(pull, [(R() - 0.5) * wob, (R() - 0.5) * wob * 0.5, (R() - 0.5) * wob])));
      const next = add(p, scale(d, step));
      if (order >= 2 && i > 1 && outside(next) > 1.04) break;
      p = next;
      a += step;
      pts.push(p);
      const r = r0 + (r1 - r0) * u;
      rad.push(order === 0 ? r * (1 + 1.3 * Math.exp(-a / 0.08)) : r);
      along.push(a);
      // side shoots, spiralling round the limb by the golden angle; the younger ones spread flat, in layers
      if (order >= 2 && order < MAX_ORDER && i < n && R() < LATERAL[order]) {
        spin += GOLDEN;
        const around = rotateAbout(perpTo(d), d, spin);
        let side = norm(add(scale(d, Math.cos(0.95)), scale(around, Math.sin(0.95))));
        side = norm([side[0], side[1] * 0.45 + 0.08, side[2]]);
        limb(
          p,
          side,
          Math.max(length * (1 - u) * 0.6, length * 0.3) * (0.85 + R() * 0.3),
          r * 0.62,
          order + 1,
          a,
          R() * 6.28,
          pad,
          r
        );
      }
    }
    if (order === 0) return chain;
    if (order >= MAX_ORDER || outside(p) > 0.96) {
      if (pts.length > 1) tips.push({ p, d, chain, out: outside(p), pad, env });
      return chain;
    }
    const kids = R() < 0.3 ? 3 : 2;
    const perp = perpTo(d);
    const turn = R() * Math.PI * 2;
    for (let k = 0; k < kids; k++) {
      const around = rotateAbout(perp, d, turn + (k / kids) * Math.PI * 2 + (R() - 0.5) * 0.5);
      const tilt = F.kidTilt + R() * 0.3;
      const c = norm(add(scale(d, Math.cos(tilt)), scale(around, Math.sin(tilt))));
      limb(
        p,
        norm([c[0], c[1] * 0.6 + 0.05, c[2]]),
        length * (F.kidLen + R() * 0.12),
        r1 * 0.78,
        order + 1,
        a,
        R() * 6.28,
        pad,
        r1
      );
    }
    return chain;
  }
  // the trunk
  const trunkLen = 1.0;
  const trunk = limb([0, 0, 0], [0, 1, 0], trunkLen, 0.1, 0, 0, 0);
  const onTrunk = (f) => {
    const x = f * (trunk.pts.length - 1);
    const i = Math.min(trunk.pts.length - 2, Math.floor(x));
    const t = x - i;
    return {
      p: add(trunk.pts[i], scale(sub(trunk.pts[i + 1], trunk.pts[i]), t)),
      r: trunk.rad[i] + (trunk.rad[i + 1] - trunk.rad[i]) * t,
      a: trunk.along[i] + (trunk.along[i + 1] - trunk.along[i]) * t,
    };
  };
  // a limb to every cloud: a sinuous rise and reach (a cubic curve with a little twist), then the cloud itself, a fan of
  // twigs spreading flat from where the limb arrives, the inner ones lifting so the cloud is domed
  for (const [azDeg, dist, height, rad, thick, from] of F.clouds) {
    const az = (azDeg * Math.PI) / 180;
    const out = [Math.cos(az), 0, Math.sin(az)];
    const side = [-out[2], 0, out[0]];
    const s = onTrunk(Math.min(1, from));
    const centre = [out[0] * dist, height, out[2] * dist];
    const arrive = [centre[0], height - thick * 0.35, centre[2]];
    const span = len3(sub(arrive, s.p));
    const twist = (R() - 0.5) * 0.5;
    const b1 = add(
      s.p,
      add(scale(out, span * 0.28), add([0, span * 0.38, 0], scale(side, span * twist * 0.4)))
    );
    const b2 = add(
      arrive,
      add(scale(out, -span * 0.22), add([0, -span * 0.12, 0], scale(side, -span * twist * 0.3)))
    );
    const n = 11;
    const pts = [s.p];
    const radii = [s.r * 0.8];
    const along = [s.a];
    const rEnd = 0.026;
    const r0 = Math.max(0.03, 0.055 - (1 - from) * 0.02);
    let a = s.a;
    for (let i = 1; i <= n; i++) {
      const t = i / n;
      const q = (1 - t) ** 3;
      const p = [0, 1, 2].map(
        (k) =>
          q * s.p[k] +
          3 * (1 - t) ** 2 * t * b1[k] +
          3 * (1 - t) * t * t * b2[k] +
          t ** 3 * arrive[k]
      );
      a += len3(sub(p, pts[pts.length - 1]));
      pts.push(p);
      radii.push(r0 + (rEnd - r0) * t ** 0.8);
      along.push(a);
    }
    const pad = pads++;
    chains.push({ pts, rad: radii, along, order: 1, pad });
    env = { c: centre, r: [rad, thick, rad] };
    const k = F.twigs;
    const turn = R() * Math.PI * 2;
    for (let j = 0; j < k; j++) {
      const inner = j % 3 === 2;
      const th = turn + (j / k) * Math.PI * 2 + (R() - 0.5) * 0.4;
      const d = norm([Math.cos(th), inner ? 0.75 : 0.18 + R() * 0.12, Math.sin(th)]);
      limb(arrive, d, rad * F.twigLen * (inner ? 0.7 : 1), 0.02, 2, a, R() * 6.28, pad, rEnd);
    }
  }
  // surface roots: broad where they leave the flare, curving down into the glass and dissolving into it (no claws)
  for (let k = 0; k < 7; k++) {
    const az = (k / 7) * Math.PI * 2 + 0.3 + (R() - 0.5) * 0.5;
    const L = 0.2 + R() * 0.18;
    let p = [Math.cos(az) * 0.03, 0.09, Math.sin(az) * 0.03];
    let d = norm([Math.cos(az), -0.85, Math.sin(az)]);
    const pts = [p];
    const rad = [0.075];
    const along = [0];
    for (let i = 1; i <= 6; i++) {
      d = norm(add(d, [(R() - 0.5) * 0.25, p[1] > 0.01 ? -0.04 : 0.12, (R() - 0.5) * 0.25]));
      if (p[1] <= 0.005 && d[1] < 0) d = norm([d[0], d[1] * 0.15, d[2]]);
      p = add(p, scale(d, L / 6));
      p[1] = Math.max(p[1], -0.012);
      pts.push(p);
      rad.push(0.075 * (1 - (i / 6) * 0.72));
      along.push((-L * i) / 6);
    }
    chains.push({ pts, rad, along, order: 1, root: true });
  }
  // leaves in sprays along the last stretch of every twig, many on the sunny outer shell and few deep inside; each
  // spray belongs to the cloud of its limb, which is lit as one rounded mass
  const leaves = [];
  const spray = (chain, from, n, sun, e) => {
    const pts = chain.pts;
    for (let j = 0; j < n; j++) {
      const f = (from + (1 - from) * (j / Math.max(1, n - 1)) ** 0.8) * (pts.length - 1);
      const i0 = Math.min(pts.length - 2, Math.floor(f));
      const at = add(pts[i0], scale(sub(pts[i0 + 1], pts[i0]), f - i0));
      const dd = norm(sub(pts[i0 + 1], pts[i0]));
      const around = rotateAbout(perpTo(dd), dd, j * GOLDEN + R() * 0.5);
      const open = j === n - 1 && sun ? 0.15 : 0.75 + R() * 0.7;
      const d = norm(
        add(add(scale(dd, Math.cos(open)), scale(around, Math.sin(open))), [0, -0.22, 0])
      );
      const along = chain.along[i0] + (chain.along[i0 + 1] - chain.along[i0]) * (f - i0);
      leaves.push({
        p: at,
        d,
        seed: [R(), R(), R(), R()],
        shade: smooth(0.3, 0.9, outsideOf(e, at)),
        along,
        pad: chain.pad,
      });
    }
  };
  const envOf = new Map();
  for (const t of tips) {
    envOf.set(t.pad, t.env);
    spray(
      t.chain,
      0.22,
      Math.round(F.perTip[0] + smooth(0.35, 0.85, t.out) * F.perTip[1] + R() * F.perTip[2]),
      true,
      t.env
    );
  }
  // the middle twigs carry a few leaves of their own out on the shell, so the clouds are full, not feathery
  for (const c of chains) {
    if (c.order !== 3 || !envOf.has(c.pad)) continue;
    const e = envOf.get(c.pad);
    const out = outsideOf(e, c.pts[c.pts.length - 1]);
    if (out > 0.55)
      spray(
        c,
        0.55,
        Math.round(F.perMid[0] + smooth(0.55, 0.9, out) * F.perMid[1] + R() * F.perMid[2]),
        false,
        e
      );
  }
  // each cloud's middle, so a leaf knows which side of its cloud it is on
  const padSum = Array.from({ length: pads }, () => [0, 0, 0, 0]);
  for (const l of leaves) {
    if (l.pad < 0) continue;
    const q = padSum[l.pad];
    q[0] += l.p[0];
    q[1] += l.p[1];
    q[2] += l.p[2];
    q[3]++;
  }
  for (const l of leaves) {
    const q = padSum[Math.max(0, l.pad)];
    const mid = q[3] ? [q[0] / q[3], q[1] / q[3] - 0.04, q[2] / q[3]] : [0, 1.5, 0];
    l.n = norm(add(sub(l.p, mid), [0, 0.06, 0]));
  }
  // fit: the foot at BASE, HEIGHT to the top of the crown, the crown centred
  let topY = -Infinity;
  let x0 = Infinity;
  let x1 = -Infinity;
  let z0 = Infinity;
  let z1 = -Infinity;
  for (const l of leaves) {
    topY = Math.max(topY, l.p[1]);
    x0 = Math.min(x0, l.p[0]);
    x1 = Math.max(x1, l.p[0]);
    z0 = Math.min(z0, l.p[2]);
    z1 = Math.max(z1, l.p[2]);
  }
  const cx = (x0 + x1) / 2;
  const cz = (z0 + z1) / 2;
  // Fit the swept crown once. The camera sees 1.75 units to either side.
  // Reserve the outer rim for perspective, leaf tips and opening branches.
  let radius = 0;
  for (const { p } of leaves) radius = Math.max(radius, Math.hypot(p[0] - cx, p[2] - cz));
  const k = Math.min((HEIGHT - LEAF * 0.8) / topY, 1.36 / radius);
  const fit = (p) => [(p[0] - cx) * k, p[1] * k + BASE, (p[2] - cz) * k];
  let maxAlong = 0;
  for (const c of chains) {
    c.pts = c.pts.map(fit);
    c.rad = c.rad.map((r) => r * k);
    c.along = c.along.map((a) => a * k);
    maxAlong = Math.max(maxAlong, ...c.along);
  }
  const flexAt = (a) => (a <= 0 ? 0 : (a / maxAlong) ** 1.4);
  for (const l of leaves) {
    l.p = fit(l.p);
    l.along *= k;
    l.flex = Math.min(1, flexAt(l.along) + 0.08);
  }
  for (const t of tips) t.p = fit(t.p);
  // the gold leaf: one of the outer leaves, a different one each day
  const pick = rng(seed * 7919 + day * 104729 + 3);
  const outer = leaves.map((l, i) => (l.shade > 0.6 ? i : -1)).filter((i) => i >= 0);
  const golden = outer[Math.floor(pick() * outer.length)];
  leaves[golden].seed[3] = 2;
  // perches for a bird: near-level stretches of the middle limbs, out in the crown
  const perches = [];
  for (const c of chains) {
    if (c.root || c.order < 1 || c.order > 3) continue;
    for (let i = 1; i < c.pts.length - 1; i++) {
      const d = norm(sub(c.pts[i + 1], c.pts[i - 1]));
      if (Math.abs(d[1]) < 0.5)
        perches.push({ p: c.pts[i], r: c.rad[i], flex: flexAt(c.along[i]) });
    }
  }
  // fruit spurs: twig ends on the outer shell, spread round the crown
  const spurs = tips.filter((t) => t.out > 0.6);
  const spread = rng(seed + 101);
  const fruit = [];
  for (let i = 0; i < FRUIT && spurs.length; i++) {
    const t = spurs[Math.floor((i * spurs.length) / FRUIT + spread() * (spurs.length / FRUIT))];
    if (t) {
      const along = t.chain.along.at(-1);
      fruit.push({ p: t.p, along, flex: flexAt(along) });
    }
  }
  const segs = [];
  for (const c of chains) {
    for (let i = 0; i + 1 < c.pts.length; i++)
      segs.push({
        a: c.pts[i],
        b: c.pts[i + 1],
        ra: c.rad[i],
        rb: c.rad[i + 1],
        depth: c.order,
        along: [c.along[i], c.along[i + 1]],
      });
  }
  return { chains, segs, tips, leaves, golden, perches, fruit, maxAlong, flexAt };
}

/** The season and the time of day from the local clock (the southern hemisphere's seasons turned round). */
function clockOf(date) {
  const zone = (() => {
    try {
      return Intl.DateTimeFormat().resolvedOptions().timeZone ?? '';
    } catch {
      return '';
    }
  })();
  const south =
    /^(Australia|Antarctica)\/|^Pacific\/(Auckland|Chatham)|^America\/(Argentina|Santiago|Sao_Paulo|Montevideo)|^Africa\/Johannesburg/.test(
      zone
    );
  const start = new Date(date.getFullYear(), 0, 1);
  let doy = (date - start) / 86400000;
  if (south) doy = (doy + 182.6) % 365.25;
  // each season is full within a month of its middle and fades over the next month
  const near = (mid) =>
    clamp01(1 - (Math.abs(((((doy - mid + 182.6) % 365.25) + 365.25) % 365.25) - 182.6) - 30) / 30);
  const s = [near(110), near(201), near(293), near(20)];
  const sum = s.reduce((a, b) => a + b, 0) || 1;
  const h = date.getHours() + date.getMinutes() / 60;
  const night = 1 - smooth(4.5, 6, h) + smooth(20.5, 22, h);
  const dawn = smooth(5, 6.5, h) * (1 - smooth(7.5, 9, h));
  const dusk = smooth(17, 18.5, h) * (1 - smooth(19.5, 21, h));
  return {
    season: s.map((v) => v / sum),
    day: [clamp01(night), dawn, clamp01(1 - night - dawn - dusk), dusk],
  };
}

export function create(THREE) {
  const uniforms = makeUniforms(THREE);
  Object.assign(uniforms, {
    uCrown: { value: new THREE.Vector3(0, 0.3, 0) },
    uBase: { value: BASE },
    uTurn: { value: 0 },
    uViewH: { value: 900 },
    uGust: { value: new THREE.Vector4(-9, 1, 0, 0) },
    uSap: { value: new THREE.Vector4(0, 0.3, 0, 0) },
    uSeason: { value: new THREE.Vector4(0, 1, 0, 0) },
    uDay: { value: new THREE.Vector4(0, 0, 1, 0) },
    uEvent: { value: new THREE.Vector4(99, 99, 0, 0) },
    uHandOn: { value: 0 },
    uBirdP: { value: Array.from({ length: BIRDS }, () => new THREE.Vector4()) },
    uBirdQ: { value: Array.from({ length: BIRDS }, () => new THREE.Vector4()) },
    uBirdA: { value: new Array(BIRDS).fill(0) },
  });
  const today = new Date();
  const dayNumber = Math.floor(
    Date.UTC(today.getFullYear(), today.getMonth(), today.getDate()) / 86400000
  );
  const grown = growTree(11, dayNumber);
  const { leaves, chains } = grown;
  let crownY = 0;
  for (const t of grown.tips) crownY += t.p[1];
  crownY /= Math.max(1, grown.tips.length);
  uniforms.uCrown.value.set(0, crownY, 0);
  const group = new THREE.Group();
  const disposables = [];
  const material = (vertexShader, fragmentShader, opts = {}) => {
    const m = new THREE.ShaderMaterial({
      uniforms,
      vertexShader,
      fragmentShader,
      transparent: true,
      depthWrite: false,
      ...opts,
    });
    disposables.push(m);
    return m;
  };
  const mesh = (geo, mat, order, Kind = THREE.Mesh) => {
    const o = new Kind(geo, mat);
    o.frustumCulled = false;
    o.renderOrder = order;
    group.add(o);
    return o;
  };

  // limbs: two vertices per point of every chain, one strip per chain
  let points = 0;
  for (const c of chains) points += c.pts.length;
  const lPos = new Float32Array(points * 6);
  const lPrev = new Float32Array(points * 6);
  const lNext = new Float32Array(points * 6);
  const lInfo = new Float32Array(points * 8);
  const lMore = new Float32Array(points * 8);
  const lIndex = [];
  const mIndex = [];
  const pr = rng(19);
  let v = 0;
  for (const c of chains) {
    const n = c.pts.length;
    const age = c.root ? 0.9 : [1, 0.8, 0.45, 0.2, 0][c.order];
    const seedC = pr();
    for (let i = 0; i < n; i++) {
      const p = c.pts[i];
      const prev = c.pts[Math.max(0, i - 1)];
      const next = c.pts[Math.min(n - 1, i + 1)];
      const reach = c.root ? -i / (n - 1) : c.along[i] / grown.maxAlong;
      for (const side of [-1, 1]) {
        lPos.set(p, v * 3);
        lPrev.set(prev, v * 3);
        lNext.set(next, v * 3);
        lInfo.set([c.rad[i], side, c.along[i], c.order], v * 4);
        lMore.set([c.root ? 0 : grown.flexAt(c.along[i]), age, reach, seedC], v * 4);
        v++;
      }
      if (i < n - 1) {
        const o = v - 2;
        lIndex.push(o, o + 1, o + 2, o + 1, o + 3, o + 2);
        if (Math.min(p[1], c.pts[i + 1][1]) < BASE + 0.9)
          mIndex.push(o, o + 1, o + 2, o + 1, o + 3, o + 2);
      }
    }
  }
  const limbGeo = new THREE.BufferGeometry();
  limbGeo.setAttribute('position', new THREE.BufferAttribute(lPos, 3));
  limbGeo.setAttribute('aPrev', new THREE.BufferAttribute(lPrev, 3));
  limbGeo.setAttribute('aNext', new THREE.BufferAttribute(lNext, 3));
  limbGeo.setAttribute('aInfo', new THREE.BufferAttribute(lInfo, 4));
  limbGeo.setAttribute('aMore', new THREE.BufferAttribute(lMore, 4));
  limbGeo.setIndex(lIndex);
  const mirrorGeo = new THREE.BufferGeometry();
  for (const [name, attr] of Object.entries(limbGeo.attributes)) mirrorGeo.setAttribute(name, attr);
  mirrorGeo.setIndex(mIndex);
  disposables.push(limbGeo, mirrorGeo);
  // double-sided: a strip's winding flips with the way its limb runs on screen, and every limb must show
  const mirror = mesh(
    mirrorGeo,
    material(`#define MIRROR\n${limbVertex}`, limbFragment, { side: THREE.DoubleSide }),
    1
  );
  const branches = mesh(
    limbGeo,
    material(limbVertex, limbFragment, { side: THREE.DoubleSide, depthWrite: true }),
    3
  );

  // leaves: one quad each, drawn back to front for the heading the tree has turned to
  const nl = leaves.length;
  const hr = rng(41);
  const fPos = new Float32Array(nl * 12);
  const fDir = new Float32Array(nl * 12);
  const fCorner = new Float32Array(nl * 8);
  const fSeed = new Float32Array(nl * 16);
  const fMore = new Float32Array(nl * 12);
  const fNormal = new Float32Array(nl * 16);
  const corners = [
    [-1, 0],
    [1, 0],
    [-1, 1],
    [1, 1],
  ];
  leaves.forEach((l, i) => {
    let roll = (hr() - 0.5) * 1.5;
    if (hr() < 0.12) roll += Math.PI;
    for (let c = 0; c < 4; c++) {
      const o = i * 4 + c;
      fPos.set(l.p, o * 3);
      fDir.set(l.d, o * 3);
      fCorner.set(corners[c], o * 2);
      fSeed.set(l.seed, o * 4);
      fMore.set([l.flex, l.shade, roll], o * 3);
      fNormal.set([l.n[0], l.n[1], l.n[2], l.along], o * 4);
    }
  });
  const leafGeo = new THREE.BufferGeometry();
  leafGeo.setAttribute('position', new THREE.BufferAttribute(fPos, 3));
  leafGeo.setAttribute('aDir', new THREE.BufferAttribute(fDir, 3));
  leafGeo.setAttribute('aCorner', new THREE.BufferAttribute(fCorner, 2));
  leafGeo.setAttribute('aSeed', new THREE.BufferAttribute(fSeed, 4));
  leafGeo.setAttribute('aMore', new THREE.BufferAttribute(fMore, 3));
  leafGeo.setAttribute('aCloud', new THREE.BufferAttribute(fNormal, 4));
  const leafIndex = new THREE.BufferAttribute(new Uint16Array(nl * 6), 1);
  leafGeo.setIndex(leafIndex);
  disposables.push(leafGeo);
  const orders = new Array(HEADINGS);
  const depthKey = new Float32Array(nl);
  const ids = Array.from({ length: nl }, (_, i) => i);
  function orderFor(h) {
    if (orders[h]) return orders[h];
    const th = (h / HEADINGS) * Math.PI * 2;
    const cx = -Math.sin(th);
    const cz = Math.cos(th);
    for (let i = 0; i < nl; i++) depthKey[i] = leaves[i].p[0] * cx + leaves[i].p[2] * cz;
    ids.sort((a, b) => depthKey[a] - depthKey[b]);
    const idx = new Uint16Array(nl * 6);
    for (let j = 0; j < nl; j++) {
      const o = ids[j] * 4;
      idx[j * 6] = o;
      idx[j * 6 + 1] = o + 1;
      idx[j * 6 + 2] = o + 2;
      idx[j * 6 + 3] = o + 1;
      idx[j * 6 + 4] = o + 3;
      idx[j * 6 + 5] = o + 2;
    }
    return (orders[h] = idx);
  }
  let heading = -1;
  mesh(leafGeo, material(leafVertex, leafFragment, { side: THREE.DoubleSide }), 5);
  // the gold leaf again, on its own, over the crown (only limbs in front of it hide it), so it can be found
  const goldGeo = new THREE.BufferGeometry();
  for (const [name, attr] of Object.entries(leafGeo.attributes)) {
    const n = attr.itemSize;
    goldGeo.setAttribute(
      name,
      new THREE.BufferAttribute(
        attr.array.slice(grown.golden * 4 * n, (grown.golden + 1) * 4 * n),
        n
      )
    );
  }
  goldGeo.setIndex([0, 1, 2, 1, 3, 2]);
  disposables.push(goldGeo);
  mesh(goldGeo, material(leafVertex, leafFragment, { side: THREE.DoubleSide }), 5.6);

  // fruit spurs
  const fr = rng(53);
  const fruitGeo = new THREE.BufferGeometry();
  const frPos = new Float32Array(grown.fruit.length * 3);
  const frData = new Float32Array(grown.fruit.length * 4);
  grown.fruit.forEach((f, i) => {
    frPos.set(f.p, i * 3);
    frData.set([(i / grown.fruit.length) * 0.62 + fr() * 0.04, fr(), f.flex, f.along], i * 4);
  });
  fruitGeo.setAttribute('position', new THREE.BufferAttribute(frPos, 3));
  fruitGeo.setAttribute('aF', new THREE.BufferAttribute(frData, 4));
  disposables.push(fruitGeo);
  const fruitMesh = mesh(fruitGeo, material(fruitVertex, fruitFragment), 5.5, THREE.Points);

  // glints at leaf tips, and one at the gold leaf
  const gr = rng(61);
  const gPos = new Float32Array(GLINTS * 3);
  const gData = new Float32Array(GLINTS * 4);
  for (let i = 0; i < GLINTS; i++) {
    const l = i === 0 ? leaves[grown.golden] : leaves[Math.floor(gr() * nl)];
    gPos.set(add(l.p, scale(l.d, LEAF * 0.6)), i * 3);
    gData.set([gr(), gr(), i === 0 ? 1 : 0, l.flex], i * 4);
  }
  const glintGeo = new THREE.BufferGeometry();
  glintGeo.setAttribute('position', new THREE.BufferAttribute(gPos, 3));
  glintGeo.setAttribute('aG', new THREE.BufferAttribute(gData, 4));
  disposables.push(glintGeo);
  const glintMat = material(glintVertex, glintFragment, { blending: THREE.AdditiveBlending });
  const glints = mesh(glintGeo, glintMat, 8, THREE.Points);

  // birds
  const bQuad = new Float32Array(BIRDS * 4 * 3);
  const bIndex = [];
  for (let b = 0; b < BIRDS; b++) {
    corners.forEach(([x, y], c) => bQuad.set([x, y * 2 - 1, b], (b * 4 + c) * 3));
    bIndex.push(b * 4, b * 4 + 1, b * 4 + 2, b * 4 + 1, b * 4 + 3, b * 4 + 2);
  }
  const birdGeo = new THREE.BufferGeometry();
  birdGeo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(BIRDS * 12), 3));
  birdGeo.setAttribute('aQuad', new THREE.BufferAttribute(bQuad, 3));
  birdGeo.setIndex(bIndex);
  disposables.push(birdGeo);
  const birdMesh = mesh(birdGeo, material(birdVertex, birdFragment, { side: THREE.DoubleSide }), 7);

  // fireflies and snow
  const mr = rng(5);
  const mData = new Float32Array(MOTES * 4);
  for (let i = 0; i < MOTES; i++) mData.set([mr(), mr(), mr(), i < 30 ? 0 : 1], i * 4);
  const moteGeo = new THREE.BufferGeometry();
  moteGeo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(MOTES * 3), 3));
  moteGeo.setAttribute('aM', new THREE.BufferAttribute(mData, 4));
  disposables.push(moteGeo);
  const moteMat = material(moteVertex, moteFragment, { blending: THREE.AdditiveBlending });
  const air = mesh(moteGeo, moteMat, 9, THREE.Points);

  // the glass it stands on
  const groundGeo = new THREE.CircleGeometry(1.26, 40);
  disposables.push(groundGeo);
  const glass = mesh(
    groundGeo,
    material(groundVertex, groundFragment, { side: THREE.DoubleSide }),
    0
  );

  // WebKit can still prepare Metal pipelines on the first real draw after
  // compileAsync. Reveal the crown first and bring in one detail per frame
  // during the crossfade. Still poses and direct draws are complete at once.
  const opening = [branches, glass, mirror, glints, air];
  let reveal = 0;

  // ── life: clock, air, sap, birds, fruit, surprises ──
  const live = rng(Date.now() % 100000);
  let clockOverride = null;
  let clockAge = 99;
  const applyClock = () => {
    const { season, day } = clockOf(clockOverride ?? new Date());
    uniforms.uSeason.value.fromArray(season);
    uniforms.uDay.value.fromArray(day);
  };
  applyClock();
  const gust = { front: -9, dir: 1, strength: 0, next: 5 + live() * 6, big: false };
  const blow = (strength, big, next) => {
    gust.front = -3.3;
    gust.dir = live() < 0.5 ? -1 : 1;
    gust.strength = strength;
    gust.big = big;
    gust.next = next;
  };
  let sap = 0;
  let sparkAt = -1;
  let gleamAt = -1;
  let ripe = 0;
  let found = 0;
  let startled = false;
  let stillFor = 0;
  let clock = 0;
  let nextSurprise = 180 + live() * 240;
  const gold = leaves[grown.golden].p;
  const birdP = uniforms.uBirdP.value;
  const birdQ = uniforms.uBirdQ.value;
  const birdA = uniforms.uBirdA.value;
  const birds = Array.from({ length: BIRDS }, (_, i) => ({
    i,
    mode: 0,
    t: 0,
    dur: 2.3,
    from: [0, 0, 0],
    ctrl: [0, 0, 0],
    to: [0, 0, 0],
    away: [1, 0, 0],
    toward: [0, 0, 1],
    side: 1,
    face: 1,
    flap: 0,
    look: 1,
    flex: 0,
    size: i === LANDER ? 0.13 : 0.08,
    stay: 0,
    byHand: false,
  }));
  let turnCos = 1;
  let turnSin = 0;
  /** A direction on the soul's plane (x right, z towards you), in the tree's own turned frame. */
  const inTree = (x, y, z) => [x * turnCos - z * turnSin, y, x * turnSin + z * turnCos];
  const screenX = (p) => p[0] * turnCos + p[2] * turnSin;

  /** The perch nearest a point on the soul's plane, on the front of the crown; with no point, any front perch. */
  function perchNear(x, y) {
    let best = null;
    let bestD = Infinity;
    for (const p of grown.perches) {
      const sz = -p.p[0] * turnSin + p.p[2] * turnCos;
      if (sz < -0.15) continue;
      const d = x === null ? live() : (screenX(p.p) - x) ** 2 + (p.p[1] - y) ** 2 - sz * 0.05;
      if (d < bestD) {
        bestD = d;
        best = p;
      }
    }
    return best;
  }
  function arrive(b, perch, byHand) {
    const side = screenX(perch.p) >= 0 ? 1 : -1;
    b.to = [perch.p[0], perch.p[1] + perch.r + b.size * 0.52, perch.p[2]];
    b.from = add(b.to, inTree(side * 2.6, 1.3, 0.5));
    b.ctrl = add(b.to, inTree(side * 0.8, 0.85, 0.25));
    b.side = side;
    b.face = -side;
    b.flex = perch.flex;
    b.mode = 1;
    b.t = 0;
    b.byHand = byHand;
    b.stay = byHand ? 1e9 : 12 + live() * 6;
  }
  function flyOff(b, from, side, mode, delay) {
    b.from = from;
    b.side = side;
    b.away = inTree(side, 0, 0);
    b.toward = inTree(0, 0, 1);
    b.mode = mode;
    b.t = -delay;
  }
  function leave(b) {
    if (b.mode !== 1 && b.mode !== 2) return;
    const P = birdP[b.i];
    flyOff(b, [P.x, P.y, P.z], b.face, 3, 0);
  }
  function startle() {
    for (let i = 0; i < LANDER; i++) {
      const p = perchNear(null, null);
      if (!p) continue;
      flyOff(birds[i], [p.p[0], p.p[1] + 0.03, p.p[2]], screenX(p.p) >= 0 ? 1 : -1, 4, i * 0.07);
      birds[i].flap = live() * 6;
    }
    leave(birds[LANDER]);
  }
  const tmp = [0, 0, 0];
  function stepBird(b, dt) {
    const i = b.i;
    const P = birdP[i];
    const Q = birdQ[i];
    if (b.mode === 0) {
      birdA[i] = 0;
      return;
    }
    b.t += dt;
    if (b.mode === 1) {
      // in along a curve, slowing to land: wingbeats, then a glide, then it folds its wings
      const u = Math.min(1, b.t / b.dur);
      const e = 1 - (1 - u) ** 2.2;
      for (let k = 0; k < 3; k++)
        tmp[k] = (1 - e) ** 2 * b.from[k] + 2 * (1 - e) * e * b.ctrl[k] + e * e * b.to[k];
      P.set(tmp[0], tmp[1], tmp[2], b.size);
      b.flap += dt * (u < 0.7 ? 24 : 6);
      Q.set(b.flap, u > 0.96 ? 1 : 0, b.face, b.flex * smooth(0.8, 1, u));
      birdA[i] = Math.min(1, b.t / 0.4);
      if (u >= 1) {
        b.mode = 2;
        b.t = 0;
      }
    } else if (b.mode === 2) {
      // perched: it looks about, bobs, flicks its tail
      b.look -= dt;
      if (b.look <= 0) {
        b.face = -b.face;
        b.look = 1.4 + live() * 2.8;
      }
      P.set(b.to[0], b.to[1], b.to[2], b.size);
      Q.set(b.t * 3, 1, b.face, b.flex);
      birdA[i] = 1;
      if (b.t > b.stay) leave(b);
    } else {
      // away, up and out, with fast wingbeats
      const t = Math.max(0, b.t);
      const out = 0.35 * t + 0.42 * t * t;
      const up = 0.45 * t + 0.3 * t * t;
      P.set(
        b.from[0] + b.away[0] * out + b.toward[0] * 0.12 * t,
        b.from[1] + up,
        b.from[2] + b.away[2] * out + b.toward[2] * 0.12 * t,
        b.size
      );
      b.flap += dt * 24;
      Q.set(b.flap, 0, b.side, b.mode === 3 ? b.flex * Math.max(0, 1 - t / 0.4) : 0);
      birdA[i] =
        b.t < 0 ? 0 : (1 - smooth(2.2, 3.4, t)) * Math.min(1, t / 0.12 + (b.mode === 3 ? 1 : 0));
      if (t > 3.4) b.mode = 0;
    }
  }

  /** Surprises, unprompted (and for QA): a visiting bird, or a great gust that turns the whole crown over. */
  function surprise(kind) {
    if (kind === 'gust') {
      blow(1.5, true, 30);
      return true;
    }
    if (kind === 'visitor') {
      const b = birds[LANDER];
      if (b.mode !== 0) return false;
      const p = perchNear(null, null);
      if (p) arrive(b, p, false);
      return !!p;
    }
    return false;
  }

  let reduced = false;
  let heldTurn = null;
  group.userData.tree = {
    /** Hold the tree at one heading (radians; null: let it turn again), to compare states from the same side. */
    holdTurn(angle) {
      heldTurn = angle;
    },
    surprise,
    gold,
    /** Pretend the local clock says `date` (null: the real clock again), to see the seasons and the hours. */
    setClock(date) {
      clockOverride = date ? new Date(date) : null;
      applyClock();
    },
    get state() {
      return {
        leaves: nl,
        limbs: grown.segs.length,
        golden: grown.golden,
        ripe,
        found,
        season: uniforms.uSeason.value.toArray(),
        day: uniforms.uDay.value.toArray(),
        birds: birds.map((b) => b.mode),
        nextSurprise: nextSurprise - clock,
      };
    },
  };

  return {
    meta,
    object: group,
    uniforms,
    golden: grown.golden,
    leafCount: nl,
    update(frame, env) {
      applyFrame(uniforms, frame, env);
      // Love grows from the twigs. Keep the burst of loose leaves for Surprise.
      if (frame.expression === 'love') uniforms.uBurst.value = 0;
      reduced = !!env.reduced;
      if (reveal <= opening.length) {
        if (reduced || uniforms.uFade.value === 1) reveal = opening.length;
        for (let i = 0; i < opening.length; i++) opening[i].visible = i < reveal;
        reveal++;
      }
      // Redrawing a still pose may change its feeling. It must not advance the sap, wind or birds.
      const dt = reduced ? 0 : (env.dt ?? 0);
      uniforms.uViewH.value = env.viewH ?? 900;
      const blend = env.dark ? THREE.AdditiveBlending : THREE.NormalBlending;
      glintMat.blending = blend;
      moteMat.blending = blend;
      // it turns slowly on its own axis while it takes part, so its shape can be learned; wing and listening hold still
      group.rotation.y = heldTurn ?? frame.spin * 0.3;
      uniforms.uTurn.value = group.rotation.y;
      turnCos = Math.cos(group.rotation.y);
      turnSin = Math.sin(group.rotation.y);
      const h =
        ((Math.round(group.rotation.y / ((Math.PI * 2) / HEADINGS)) % HEADINGS) + HEADINGS) %
        HEADINGS;
      if (h !== heading) {
        heading = h;
        leafIndex.array.set(orderFor(h));
        leafIndex.needsUpdate = true;
      }
      clock += dt;
      clockAge += dt;
      if (clockAge > 20) {
        clockAge = 0;
        applyClock();
      }
      // the air: a gust crosses the crown every quarter minute or so, stronger with energy, hardly at all when hushed
      gust.next -= dt;
      if (gust.next <= 0 && gust.front > 3.3) {
        blow((0.45 + live() * 0.5) * (0.6 + frame.energy * 0.8), false, 10 + live() * 16);
      }
      gust.front += dt * (gust.big ? 1.9 : 1.5) * (reduced ? 0.6 : 1);
      const gs =
        gust.front > 3.3 ? 0 : gust.strength * (1 - frame.hush * 0.85) * (reduced ? 0.35 : 1);
      uniforms.uGust.value.set(gust.front, gust.dir, gs, 0);
      // sap: out from the roots, fast while it works, inward while it thinks
      const speed =
        0.11 +
        frame.energy * 0.05 +
        frame.work * 1.1 +
        (frame.inner ?? 0) * 0.3 +
        frame.spark * 1.6 +
        frame.scan * 0.5 -
        frame.inward * 0.45;
      sap += dt * speed;
      uniforms.uSap.value.set(
        sap * 1.7,
        Math.max(
          0.12,
          0.34 +
            frame.work * 0.7 +
            (frame.inner ?? 0) * 0.6 +
            frame.inward * 0.35 +
            frame.scan * 0.35 +
            frame.spark * 0.8 +
            (frame.love ?? 0) * 0.2 -
            frame.rest * 0.14
        ),
        0,
        0
      );
      // moments with a shape over time: the spark races up the limbs, the gleam sweeps across
      sparkAt = frame.spark > 0.005 ? (sparkAt < 0 ? frame.t : sparkAt) : -1;
      gleamAt = frame.gleam > 0.005 ? (gleamAt < 0 ? frame.t : gleamAt) : -1;
      // fruit ripens through a long task, and falls away slowly after it
      ripe =
        frame.work > 0.05
          ? Math.min(1, ripe + (dt * frame.work) / 70)
          : Math.max(0, ripe - dt / 22);
      // the gold leaf glows when a still hand finds it
      const hand = env.hand;
      let handOn = hand && hand.presence > 0.001 ? 1 : 0;
      if (hand && !handOn) for (const w of hand.wake) if (w.age < 2.2) handOn = 1;
      uniforms.uHandOn.value = handOn;
      const gx = gold[0] * turnCos + gold[2] * turnSin;
      const gz = -gold[0] * turnSin + gold[2] * turnCos;
      const onGold =
        hand &&
        hand.presence > 0.5 &&
        hand.still > 0.5 &&
        gz > -0.3 &&
        Math.hypot(hand.x - gx, hand.y - gold[1]) < 0.16
          ? 1
          : 0;
      found += (onGold - found) * (1 - Math.exp(-dt / 0.4));
      uniforms.uEvent.value.set(
        sparkAt < 0 ? 99 : frame.t - sparkAt,
        gleamAt < 0 ? 99 : frame.t - gleamAt,
        ripe,
        found
      );
      // birds: startled ones take off on a surprise itself (the expression's own surprise channel; never love's burst)
      const jump = (frame.startle ?? 0) > 0.5;
      if (jump && !startled && !reduced) startle();
      startled = jump || (startled && (frame.startle ?? 0) > 0.2);
      // a hand held still near the tree for a few seconds: a bird comes to it, and leaves when the hand moves
      const near =
        hand && hand.presence > 0.6 && Math.hypot(hand.x, hand.y - uniforms.uCrown.value.y) < 1.9;
      stillFor = near && hand.still > 0.85 ? stillFor + dt : 0;
      const lander = birds[LANDER];
      if (lander.mode === 0 && stillFor > 2.2 && !reduced && frame.heart < 0.01) {
        const p = perchNear(hand.x, hand.y);
        if (p) arrive(lander, p, true);
      }
      // a bird that came to the hand leaves when it moves; a visitor leaves when a quick hand comes near
      if ((lander.mode === 1 || lander.mode === 2) && lander.byHand && (!near || hand.still < 0.45))
        leave(lander);
      if (lander.mode === 2 && !lander.byHand && near && hand.speed > 1.2) leave(lander);
      let flying = false;
      for (const b of birds) {
        stepBird(b, dt);
        flying = flying || b.mode !== 0;
      }
      birdMesh.visible = flying;
      fruitMesh.visible = ripe > 0.001 || frame.expression === 'love' || frame.heart > 0;
      // about one unprompted surprise every ten minutes, never while it works
      if (clock >= nextSurprise) {
        if (frame.work > 0.05 || frame.heart > 0.01 || reduced) nextSurprise = clock + 45;
        else {
          surprise(live() < 0.6 ? 'visitor' : 'gust');
          nextSurprise = clock + 480 + live() * 240;
        }
      }
    },
    dispose() {
      for (const d of disposables) d.dispose();
    },
  };
}
