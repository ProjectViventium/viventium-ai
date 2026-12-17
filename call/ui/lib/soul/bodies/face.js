/** Shared Soulface body. Draws from the same frame as the Field. */
import { GLINT, NOISE, PETAL, UNIFORMS, applyFrame, makeUniforms } from './common.js';

export const meta = {
  id: 'face',
  name: 'Face',
  can: {
    breath: 'eyes and head breathe',
    attention: 'gaze',
    tension: 'squints',
    speech: 'mouth moves',
    thinking: 'eyes drift up and aside',
    reach: 'looks away to recall',
    droop: 'eyes droop',
    squash: 'squash and stretch',
    hush: 'mouth rests closed, eyes settle',
    gaze: true,
    mouth: true,
  },
  heart: 'morph',
};

const vertexShader = /* glsl */ `
varying vec2 vUv;
void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`;

const fragmentShader = /* glsl */ `
${UNIFORMS}
varying vec2 vUv;
uniform vec4 uPose; // rise, roll, compression, laughter
${NOISE}
float sdCapsule(vec2 p, float h, float r){ p.y = abs(p.y) - h; p.y = max(p.y, 0.0); return length(p) - r; }
float fill(float d){ float aa = fwidth(d); return 1.0 - smoothstep(-aa, aa, d); }
${GLINT}
${PETAL}
void main(){
  vec2 p = (vUv - 0.5) * 4.0;
  // the hand: a fast pass makes the head lean away a little; a hovering hand only draws its eyes (attention)
  vec2 lean = vec2(0.0);
  for (int i = 0; i < 8; i++) {
    float age = uWakeAge[i];
    if (age > 2.2) continue;
    vec2 dw = -uWake[i].xy;
    float speed = min(length(uWake[i].zw), 7.0);
    float life = exp(-age * 2.3) * (1.0 - exp(-age * 16.0));
    lean += normalize(dw + 1e-5) * speed * 0.012 * exp(-dot(dw, dw) / (0.4 + speed * 0.08)) * life;
  }
  p -= lean;
  p.y -= uPose.x;
  p = rot2(p,uPose.y);
  p *= vec2(1.0-uPose.z,1.0+uPose.z);
  // a yawn stretches the head a little taller
  p.y /= 1.0 + uYawn * 0.07;
  vec2 hc = vec2(uAttn.x * uAttn.z * 0.08 + sin(uTime * 38.0 * uRhythm) * uShake * 0.03, uLift * 0.1 + uBreath * 0.012 - uHush * 0.03);
  vec2 hp = rot2(p - hc, 0.14 * smoothstep(0.0, 0.5, uHear) + uAttn.x * uAttn.z * 0.05 + uScan * sin(uTime * 0.9) * 0.05);
  float s = uPulse * uSquash;
  hp *= vec2(1.0 - s * 0.12, 1.0 + s * 0.14);
  float HR = 0.98 + uBreath * 0.016 + uPulse * 0.08 - uRest * 0.02;
  float head = length(hp) - HR;
  float headA = fill(head);
  float lightSide = 0.3 + 0.7 * smoothstep(-0.3, 1.0, dot(normalize(hp + 1e-5), normalize(vec2(-0.6, 0.8))));

  vec2 gaze = uAttn.xy * uAttn.z * vec2(0.13, 0.09);
  // thinking looks up and to one side, recalling looks up and away: big enough to read in a still
  gaze += uInward * vec2(0.07 + 0.06 * sin(uTime * 0.6), 0.11);
  gaze += uReach * vec2(-0.17, 0.1);
  gaze += vec2(0.0, -0.035) * uHush;
  // low coherence makes the gaze restless: small saccades, never a smooth drift
  float hop = floor(uTime * 2.4);
  gaze += (1.0 - uCoherence) * 0.05 * vec2(snoise(vec3(hop, 1.7, 0.0)), snoise(vec3(hop, 9.1, 0.0)));
  float anger = max(uAnger, uAngry);
  float sorrow = max(uSorrow, uSad);
  float laughing = uLaugh * (1.0-uHush) * (1.0-smoothstep(0.02,0.24,uSpeak));
  float happy = smoothstep(0.3, 0.55, uJoy) * (1.0 - uSpeak * 0.6);
  float open = clamp(1.0 - uBlink, 0.0, 1.0) * (1.0 - uYawn * 0.92) * (1.0 - uRest * 0.92) * (1.0 - uTension * 0.25 - anger * 0.35) * (1.0 + max(0.0, uPulse) * 0.35)
             * (0.6 + uOpenness * 0.75) * (1.0 - uHush * 0.2);
  vec2 tremor = vec2(sin(uTime * 31.0 * uRhythm), cos(uTime * 27.0 * uRhythm)) * uTension * 0.006;
  float eyes = 1e3;
  for (int i = 0; i < 2; i++) {
    float side = i == 0 ? -1.0 : 1.0;
    vec2 ep = hp - vec2(side * 0.34, 0.1 - sorrow * 0.03) - gaze - tremor;
    // sorrow tilts the eyes "/ \", anger "\ /" (sampling rotates the shape the other way)
    ep = rot2(ep, -side * (sorrow * 0.38 - anger * 0.42));
    float o = open * (1.0 - (side > 0.0 ? uGap : 0.0) * 0.6);
    float r = 0.085 * (1.0 + max(0.0, uPulse) * 0.2);
    float capsule = sdCapsule(ep, 0.15 * o, r);
    float lid = sdCapsule(rot2(ep, 1.5708), 0.075, 0.013);
    float shape = mix(lid, capsule, smoothstep(0.08, 0.35, o));
    // joy lifts the lower lid into the eye: a smiling squint, quieter than a cartoon arc
    float cheek = length(ep - vec2(0.0, -0.215)) - 0.19;
    shape = mix(shape, max(sdCapsule(ep, 0.15, r), -cheek), happy);
    // The eyes lead. A crisp crescent reads even when the face is very small.
    vec2 arc=ep;
    arc.y += 2.35*arc.x*arc.x-0.045;
    float crescent=sdCapsule(rot2(arc,1.5708),0.115,0.033);
    shape=mix(shape,crescent,laughing);
    if (uLoveAct>0.0) {
      // A shy smile first. Then the glints grow into heart eyes, or one
      // opens a beat later while the other keeps a conspiratorial wink.
      float wink=side<0.0 ? 0.0 : smoothstep(0.18,0.44,uPhase);
      float lid=mix(1.0-uBlink,wink,uVariant);
      float radius=0.155+0.021*uBeat;
      float gleam=heartDistance(ep,radius);
      shape=mix(shape,mix(crescent,gleam,lid*uHeart),uLoveAct);
    }
    shape=mix(shape,length(ep)-0.116,uSurprise*(1.0-uVariant*0.35));
    eyes = min(eyes, shape);
  }
  float eyeA = fill(eyes) * headA;

  vec2 mp = hp - vec2(0.0, -0.38) - gaze * 0.4;
  // The call already carries syllables. Open into a round vowel on a strong
  // beat and a wider, shallower shape on the way back to silence.
  float talk = smoothstep(0.035, 0.34, uSpeak);
  mp.y += 0.028 * talk;
  vec2 m = vec2(0.14 - 0.052 * talk, 0.013 + 0.087 * talk);
  float mouth = (length(mp / m) - 1.0) * min(m.x, m.y);
  float mouthA = fill(mouth) * smoothstep(0.035, 0.10, uSpeak) * headA;
  // a yawn opens the mouth into a slow oval
  vec2 ym = vec2(0.075 + uYawn * 0.03, 0.02 + uYawn * 0.11);
  float yawnMouth = (length((mp + vec2(0.0, uYawn * 0.03)) / ym) - 1.0) * min(ym.x, ym.y);
  mouthA = max(mouthA, fill(yawnMouth) * smoothstep(0.15, 0.5, uYawn) * headA);
  // listening only: the mouth rests as one quiet closed line
  float closed = sdCapsule(rot2(mp, 1.5708), 0.075, 0.009);
  float closedA = fill(closed) * smoothstep(0.5, 0.9, uHush) * (1.0 - smoothstep(0.04, 0.18, uSpeak)) * headA;
  mouthA = max(mouthA, closedA * 0.7);

  // Laughter opens in syllables. Voice tracks still own speech.
  vec2 grin = mp;
  grin.y -= grin.x*grin.x*1.35;
  grin.y += 0.045;
  float aperture = 0.049 + 0.108*uPose.w;
  float smile = (length(grin/vec2(0.23,aperture))-1.0)*aperture;
  // An open ring stays legible as a mouth even during the upside-down hold.
  float gasp = abs(length(mp*vec2(1.18,0.88))-0.088)-0.025;
  vec2 beam = mp;
  beam.y -= 2.8*beam.x*beam.x;
  float grinLine = sdCapsule(rot2(beam,1.5708),0.135,0.019);
  float quiet=1.0-max(uHush,smoothstep(0.02,0.2,uSpeak));
  mouthA=max(mouthA,max(fill(smile)*laughing,fill(gasp)*uSurprise*quiet)*headA);
  mouthA=max(mouthA,fill(grinLine)*max(uEnergized,uLoveAct)*quiet*headA);
  vec2 frown=mp;
  frown.y+=frown.x*frown.x*2.3;
  mouthA=max(mouthA,fill(sdCapsule(rot2(frown,1.5708),0.126,0.021))*uSad*quiet*headA);

  // a glass head with depth, never an outline: shaded towards its edge, lit from above, with a small light catch
  float rr = length(hp) / HR;
  // on the sea it is smoky glass tinted by its own light, never venom-black (L7)
  vec3 headCol = uDark > 0.5 ? mix(vec3(0.12, 0.13, 0.155), uColor * 0.36, 0.32) : vec3(0.95, 0.958, 0.968);
  headCol += (uDark > 0.5 ? 0.035 : 0.02) * smoothstep(-1.0, 1.0, hp.y);
  headCol *= 1.0 - (uDark > 0.5 ? 0.35 : 0.07) * smoothstep(0.55, 1.0, rr);
  float catchLight = exp(-dot(hp - vec2(-0.42, 0.5), hp - vec2(-0.42, 0.5)) * 9.0) * lightSide;
  headCol += catchLight * (uDark > 0.5 ? 0.05 : 0.03);
  // the eyes are light: they glow on the dark sea and are deep colour on pearl
  vec3 eyeCol = uDark > 0.5 ? uColor * mix(0.8, 1.3, uLight) : uColor * 0.92;
  float glow = uDark > 0.5 ? exp(-max(0.0, eyes) * 26.0) * 0.32 * mix(0.6, 1.2, uLight) : 0.0;
  // energy flowing inside the glass while it listens: slow rings of light pass across the head
  float inflow = pow(0.5 + 0.5 * sin(length(hp) * 7.0 - uTime * 2.0), 8.0) * uInner * headA;
  headCol += inflow * (uDark > 0.5 ? 0.06 : -0.03) * mix(vec3(1.0), uColor, 0.5);
  // energised: the eyes glint; joy at its peak: gold glints drift up around the head
  eyeCol *= 1.0 + uSpark * (0.18 + 0.14 * sin(uTime * 10.0));
  vec2 cheeks=hp-gaze*0.65;
  cheeks=(vec2(abs(cheeks.x),cheeks.y)-vec2(0.49,-0.16))*vec2(4.5,8.0);
  vec3 rose=uDark>0.5?vec3(1.0,0.33,0.45):vec3(0.88,0.24,0.41);
  headCol=mix(headCol,rose,uLoveAct*exp(-dot(cheeks,cheeks))*(0.34+0.1*uBeat));
  eyeCol=mix(eyeCol,rose,uLoveAct*0.66);
  vec3 col = headCol + uColor * glow * headA;
  col = mix(col, eyeCol, eyeA);
  col = mix(col, eyeCol * 0.92, mouthA);
  // One small tear gathers under the eye, rolls down and fades into the rim.
  float roll = smoothstep(0.32,0.84,uPhase);
  vec2 tear = hp - vec2(mix(-0.37,0.37,uVariant), -0.20 - roll*0.54) - gaze*0.7;
  float drop = length(tear * vec2(1.0,0.78)) - 0.044;
  col=mix(col,eyeCol,fill(drop)*uSad*headA*(1.0-roll*roll));
  // a faint aura of its own colour outside the head, so it sits in its world instead of on it
  float aura = (1.0 - headA) * exp(-max(0.0, head) * 10.0) * (uDark > 0.5 ? 0.16 : 0.12) * mix(0.6, 1.2, uLight);
  col = mix(col, uDark > 0.5 ? uColor : uColor * 0.75, (1.0 - headA) * step(0.0, aura));
  // surprise: a ring of light leaves the head
  float shock = (1.0 - smoothstep(0.0, 0.02, abs(head - uBurst * 0.55))) * uBurst * (1.0 - headA);
  float gilt = uGleam * glint(p - vec2(0.0, uTime * 0.35), 6.0, 5.0, 0.93) * (1.0 - headA) * (1.0 - smoothstep(0.0, 0.9, head));
  // energised: round sparks flicker round the glass
  float spark = uSpark * glint(p, 10.0, floor(uTime * 12.0), 0.9) * (1.0 - headA) * (1.0 - smoothstep(0.0, 0.5, head));
  col = mix(col, uDark > 0.5 ? vec3(1.0) : uColor * 0.55, spark);
  col = mix(col, uDark > 0.5 ? mix(uColor, vec3(1.0), 0.5) : uColor * 0.7, shock);
  col = mix(col, uDark > 0.5 ? vec3(1.0, 0.86, 0.45) : vec3(0.72, 0.5, 0.08), gilt);
  float a = max(max(headA, aura), max(max(shock * 0.9, gilt), spark));
  if (a < 0.002) discard;
  gl_FragColor = vec4(col, a * uFade);
}`;

// A held pose has the same intent without the orbit, landing or tremor.
function pose(out, f) {
  const { expression, variant: alt, phase: t, accent: a, inflection: scale } = f;
  out.set(0, 0, 0, 0);
  if (!expression || f.hush > 0.5) return;
  const wave = (n) => Math.sin(n * Math.PI * t);
  if (expression === 'love') {
    out.set(0.035 * a, (alt ? -0.18 : 0.085) * a, 0, 0);
    return;
  }
  if (f.reduced) {
    if (expression === 'laugh') out.set(0.05, alt ? -0.11 : 0.08, 0.06, 0.78);
    return;
  }
  if (expression === 'energized' && !alt) {
    // Dip, jump three times, then settle. Parabolic travel, brief compression on landing.
    const beat = Math.max(0, Math.min(3, (t - 0.08) * 3.72));
    const arc = beat % 1;
    const flight = 4 * arc * (1 - arc);
    const gain = (1 - 0.16 * beat) * scale * a;
    out.set(gain * (flight * 0.39 - 0.06), 0.076 * wave(6) * a, gain * (0.145 - 0.21 * flight), 0);
  } else if (expression === 'surprise') {
    const ease = (x) => {
      const u = Math.max(0, Math.min(1, x));
      return u * u * (3 - 2 * u);
    };
    const roll = alt ? -0.24 * a : Math.PI * (ease((t - 0.11) / 0.3) + ease((t - 0.54) / 0.34));
    out.set(a * wave(3) * 0.092, roll + wave(8) * a * 0.055, -0.05 * wave(4) * a, 0);
  } else if (expression === 'laugh') {
    const beat = 0.5 - 0.5 * Math.cos(t * Math.PI * (alt ? 8 : 12));
    out.set(
      0.112 * a * beat * scale,
      a * (alt ? -0.23 : 0.15) * wave(3),
      a * (0.1 - 0.134 * beat),
      beat
    );
  } else if (expression === 'sad') {
    out.set(-0.09 * a, (alt ? 0.15 : -0.11) * a, 0.028 * a, 0);
  } else if (expression === 'angry') {
    out.set(-0.04 * a, alt ? wave(4) * a * 0.105 : 0, a * (alt ? 0.04 : 0.095), 0);
  }
}

export function create(THREE) {
  const uniforms = makeUniforms(THREE);
  uniforms.uPose = { value: new THREE.Vector4() };
  const geometry = new THREE.PlaneGeometry(4, 4);
  const material = new THREE.ShaderMaterial({
    uniforms,
    vertexShader,
    fragmentShader,
    transparent: true,
    depthWrite: false,
  });
  const object = new THREE.Mesh(geometry, material);
  let nextBlink = 2.4;
  let blinkAt = -1;
  let double = false;
  return {
    meta,
    object,
    uniforms,
    update(frame, env) {
      applyFrame(uniforms, frame, env);
      object.quaternion.copy(env.camera.quaternion);
      pose(uniforms.uPose.value, frame);
      // blinks: single, unhurried, occasionally doubled; none while resting (eyes already closed)
      const t = frame.t;
      if (blinkAt < 0 && t > nextBlink && frame.rest < 0.5) {
        blinkAt = t;
        double = Math.random() < 0.18;
      }
      let b = 0;
      if (blinkAt >= 0) {
        const e = (t - blinkAt) / 0.16;
        b = e < 0 || e >= 1 ? 0 : Math.sin(Math.PI * e);
        if (e >= 1) {
          if (double) {
            blinkAt = t + 0.08;
            double = false;
          } else {
            blinkAt = -1;
            nextBlink = t + 2.6 + Math.random() * 3.6;
          }
        }
      }
      uniforms.uBlink.value = frame.reduced ? 0 : b;
    },
    dispose() {
      geometry.dispose();
      material.dispose();
    },
  };
}
