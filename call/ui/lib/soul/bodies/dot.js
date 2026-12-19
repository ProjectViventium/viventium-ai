/** Shared Soulface body. Draws from the same frame as the Field. */
import { GLINT, NOISE, PETAL, UNIFORMS, applyFrame, makeUniforms } from './common.js';

export const meta = {
  id: 'dot',
  name: 'Dot',
  can: {
    breath: 'radius pulses',
    attention: 'drifts towards you',
    tension: 'edge trembles',
    speech: 'rings ripple out',
    thinking: 'inner ring turns inward',
    reach: 'presence ring widens',
    droop: 'sinks, grows heavy',
    squash: 'squash and stretch',
    hush: 'holds still: its breath softens',
    gaze: false,
    mouth: false,
  },
  // The disc itself becomes the heart on the first take. The other gathers light inside it.
  heart: 'layer',
  formsHeart: (frame) => frame.expression === 'love' && frame.variant === 0,
  heartAt: [0, 0, 0.3],
  heartSize: 0.34,
};

const vertexShader = /* glsl */ `
varying vec2 vUv;
void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`;

const fragmentShader = /* glsl */ `
${UNIFORMS}
varying vec2 vUv;
${NOISE}
float ring(float d, float w){ float aa = fwidth(d) * 1.2; return 1.0 - smoothstep(w - aa, w + aa, abs(d)); }
${GLINT}
${PETAL}
void main(){
  vec2 p = (vUv - 0.5) * 4.0;
  // the hand: held still near it, the disc leans towards it, curious; a fast pass shoves it along and aside
  vec2 handPush = vec2(0.0);
  {
    vec2 dp = vec2(0.0) - uPtr.xy;
    handPush -= dp * exp(-dot(dp, dp) / 0.9) * 0.16 * uPtr.z * uPtr.w;
    for (int i = 0; i < 8; i++) {
      float age = uWakeAge[i];
      if (age > 2.2) continue;
      vec2 dw = -uWake[i].xy;
      float speed = min(length(uWake[i].zw), 7.0);
      float life = exp(-age * 2.3) * (1.0 - exp(-age * 16.0));
      handPush += (normalize(dw + 1e-5) * 0.6 + uWake[i].zw / max(length(uWake[i].zw), 1e-3) * 0.5) * speed * 0.018 * exp(-dot(dw, dw) / (0.3 + speed * 0.06)) * life;
    }
  }
  p -= handPush;
  // a yawn stretches it tall
  p.y /= 1.0 + uYawn * 0.2;
  p.x /= 1.0 - uYawn * 0.06;
  vec2 c = uAttn.xy * uAttn.z * 0.22 + vec2(sin(uTime * 38.0 * uRhythm) * uShake * 0.04, uLift * 0.14);
  vec2 q = p - c;
  float sq = uPulse * uSquash;
  q *= vec2(1.0 - sq * 0.22, 1.0 + sq * 0.3);
  float heavy = uSorrow;
  q.y = q.y * (1.0 + heavy * 0.1) + heavy * 0.03;
  float ang = atan(q.y, q.x);
  float R = 0.46 + uBreath * 0.03 * (1.0 - uHush * 0.6) + uPulse * 0.13 + (uOpenness - 0.55) * 0.16 - uInward * 0.1 - uRest * 0.03 + uJoy * 0.03;
  R += sin(ang * 7.0 + uTime * 5.0) * uTension * 0.012 + snoise(vec3(q * 2.4, uTime * 1.6)) * uTension * 0.012;
  float len = length(q);
  float d = len - R;
  float love = uVariant < 0.5 ? uLoveAct : 0.0;
  float morph = smoothstep(0.16, 0.92, love);
  if (love > 0.0) {
    // Two rounded lobes meet tangent sides. Blend distances so the very edge of the dot moves.
    float arc = uPhase < 0.5 ? love : smoothstep(0.77, 1.0, uPhase);
    float spring = sin(arc * 9.42478) * sin(arc * 3.14159);
    float radius = R * (1.0 + 0.26 * morph + 0.14 * spring + 0.06 * uBeat);
    d = mix(len - radius, heartDistance(q - vec2(0.0, 0.08 * spring), radius), morph);
  }
  float aa = fwidth(d);
  float disc = 1.0 - smoothstep(-aa, aa, d);
  float innerR = R * (0.58 - uInward * 0.2 + sin(uTime * 3.0) * uInward * 0.04);
  float inner = ring(len - innerR, 0.006) * uInward * disc;
  float rings = 0.0;
  for (int k = 0; k < 3; k++) {
    float ph = fract(uTime * 0.75 * uRhythm + float(k) / 3.0);
    rings += ring(len - (R + 0.06 + ph * 0.95), 0.0042) * (1.0 - ph) * uSpeak;
  }
  float lph = fract(-uTime * 0.5);
  rings += ring(len - (R + 0.08 + lph * 0.5), 0.0032) * lph * uHear * 0.8;
  // surprise: a shockwave leaves the disc
  rings += ring(len - (R + 0.04 + uBurst * 0.9), 0.006) * uBurst * 1.4;
  float presence = ring(d - R * (0.55 + uReach * 0.25 + sin(uTime * 1.2) * uReach * 0.06), 0.0034) * (0.08 + 0.2 * uAttn.z + uReach * 0.3);
  presence *= 1.0 - (1.0 - smoothstep(0.2, 0.5, abs(ang - 0.9))) * uGap;
  vec3 col = mix(uColor2, uColor, smoothstep(-R, R, q.y) * 0.7 + 0.3) * mix(0.6, 1.2, uLight);
  col *= 1.0 - uGap * 0.5 * smoothstep(-0.15, 0.35, q.x / R);
  if (morph > 0.0) {
    vec3 rose = uDark > 0.5 ? vec3(1.0, 0.32, 0.42) : vec3(0.85, 0.08, 0.21);
    float warmth = smoothstep(-0.8, 0.78, (q.y - 0.3 * q.x) / R);
    col = mix(col, mix(uLoveCol, rose, warmth * (0.62 + 0.32 * uBeat)), morph);
  }
  vec3 lineCol = uDark > 0.5 ? mix(col, vec3(1.0), 0.35) : col * 0.8;
  vec3 outc = mix(lineCol, col, disc);
  outc = mix(outc, uDark > 0.5 ? vec3(1.0) : vec3(0.08), inner * 0.55);
  // energy flowing inside while it listens: light ripples travel slowly inward across the disc
  float inflow = pow(0.5 + 0.5 * sin(len / max(R, 1e-3) * 9.0 + uTime * 2.4), 8.0) * uInner * disc;
  outc += inflow * (uDark > 0.5 ? 0.35 : -0.12) * mix(col, vec3(1.0), 0.5);
  // Only the second take turns the disc to glass around a smaller heart.
  if (love == 0.0) outc = mix(outc, uDark > 0.5 ? outc * 0.32 + vec3(0.05, 0.04, 0.06) : mix(outc, vec3(1.0), 0.72), uHeart * disc);
  // energised: round sparks flicker just outside the edge; joy at its peak: soft gold glints drift up
  float spark = uSpark * glint(p, 9.0, floor(uTime * 12.0), 0.9) * (1.0 - smoothstep(R * 1.05, R * 1.9, len)) * step(R, len);
  float gilt = uGleam * glint(p - vec2(0.0, uTime * 0.35), 7.0, 3.0, 0.93) * (1.0 - smoothstep(R, R * 2.2, len));
  outc = mix(outc, uDark > 0.5 ? vec3(1.0) : col * 0.5, spark);
  outc = mix(outc, uDark > 0.5 ? vec3(1.0, 0.86, 0.45) : vec3(0.72, 0.5, 0.08), gilt);
  float a = max(max(disc, max(rings * 0.75, presence)), max(spark, gilt));
  if (a < 0.002) discard;
  gl_FragColor = vec4(outc, a * uFade);
}`;

export function create(THREE) {
  const uniforms = makeUniforms(THREE);
  const geometry = new THREE.PlaneGeometry(4, 4);
  const material = new THREE.ShaderMaterial({
    uniforms,
    vertexShader,
    fragmentShader,
    transparent: true,
    depthWrite: false,
  });
  const object = new THREE.Mesh(geometry, material);
  return {
    meta,
    object,
    uniforms,
    update(frame, env) {
      applyFrame(uniforms, frame, env);
      object.quaternion.copy(env.camera.quaternion);
    },
    dispose() {
      geometry.dispose();
      material.dispose();
    },
  };
}
