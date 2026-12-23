/**
 * Body registry. Adding a body means adding one module that declares `meta.can` and draws the shared
 * frame; no state, gesture or feeling is authored again (one soul, any body).
 */
import { catalog } from './catalog.js';
import { HEART, NOISE, UNIFORMS, applyFrame, heartSamples, makeUniforms, rng } from './common.js';

export const loadBody = Object.fromEntries(
  Object.entries(catalog).map(([id, entry]) => [id, entry.load])
);

/**
 * Workers as a murmuration around the soul, whatever its body (a murmuration that communicates a swarm
 * of workers getting things done). A layer, not a body: it shows workload alongside any embodiment.
 */
export function createSwarm(THREE, { count = 260 } = {}) {
  const random = rng(23);
  const data = new Float32Array(count * 4);
  const pos = new Float32Array(count * 3);
  for (let i = 0; i < count; i++) data.set([random(), random(), random(), random()], i * 4);
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  geometry.setAttribute('aSeed', new THREE.BufferAttribute(data, 4));
  const uniforms = makeUniforms(THREE);
  const material = new THREE.ShaderMaterial({
    uniforms,
    transparent: true,
    depthWrite: false,
    vertexShader: /* glsl */ `
      ${UNIFORMS}
      attribute vec4 aSeed;
      varying float vA;
      ${NOISE}
      void main(){
        float flock = floor(aSeed.x * 3.0);
        float t = uFlow * (0.35 + 0.15 * flock) + flock * 2.1;
        float r = 1.22 + aSeed.y * 0.32 + flock * 0.08;
        float th = t + aSeed.z * 0.9;
        vec3 p = vec3(cos(th) * r, sin(th * 0.7 + flock) * 0.55 * r, sin(th) * r * 0.55);
        p += vec3(snoise(vec3(t * 0.4, aSeed.x * 9.0, 0.0)), snoise(vec3(0.0, t * 0.4, aSeed.y * 9.0)), snoise(vec3(aSeed.z * 9.0, 0.0, t * 0.4))) * 0.16;
        vec4 mv = modelViewMatrix * vec4(p, 1.0);
        gl_Position = projectionMatrix * mv;
        gl_PointSize = (1.6 + aSeed.w * 1.2) * uPixelRatio * (9.0 / -mv.z);
        vA = uWork * (0.45 + 0.55 * clamp(p.z * 0.4 + 0.6, 0.0, 1.0)) * uFade;
      }`,
    fragmentShader: /* glsl */ `
      ${UNIFORMS}
      varying float vA;
      void main(){
        float r = length(gl_PointCoord - 0.5);
        float a = 1.0 - smoothstep(0.34, 0.5, r);
        if (a <= 0.0 || vA < 0.003) discard;
        vec3 col = uDark > 0.5 ? mix(uColor2, vec3(1.0), 0.45) : uColor2 * 0.6;
        gl_FragColor = vec4(col, a * vA);
      }`,
  });
  const object = new THREE.Points(geometry, material);
  object.frustumCulled = false;
  return {
    object,
    update(frame, env) {
      applyFrame(uniforms, frame, env);
      object.visible = frame.work > 0.01;
    },
    dispose() {
      geometry.dispose();
      material.dispose();
    },
  };
}

/**
 * The heart, for bodies that cannot become one themselves (meta.heart === 'layer'): a heart of light that gathers in
 * front of the body, beats slowly in a romantic red, then spirals away.
 */
/**
 * Love's little heart for a body that does not make one from its own material (meta.heart 'layer'): a little heart
 * shape with slow pulses in a romantic, maroon red. It condenses from the soul's light at the
 * body's own heart (meta.heartAt, meta.heartSize), beats with light from within, then spirals back out. A heart held near
 * the edge of the stage gathers from nearer by (meta.heartFrom, 1 when not said), so no speck is cut off there.
 */
export function createHeartLayer(THREE, { count = 1400 } = {}) {
  const random = rng(41);
  const seeds = new Float32Array(count * 4);
  for (let i = 0; i < count; i++) seeds.set([random(), random(), random(), random()], i * 4);
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.BufferAttribute(new Float32Array(count * 3), 3));
  geometry.setAttribute('aSeed', new THREE.BufferAttribute(seeds, 4));
  geometry.setAttribute('aHeart', new THREE.BufferAttribute(heartSamples(count, 23), 3));
  const uniforms = makeUniforms(THREE);
  uniforms.uHeartAt = { value: new THREE.Vector4(0, 0.02, 0.45, 0.42) };
  uniforms.uHeartFrom = { value: 1 };
  const material = new THREE.ShaderMaterial({
    uniforms,
    transparent: true,
    depthWrite: false,
    vertexShader: /* glsl */ `
      ${UNIFORMS}
      attribute vec4 aSeed;
      varying float vA;
      ${NOISE}
      ${HEART}
      uniform vec4 uHeartAt;
      uniform float uHeartFrom;
      attribute vec3 aHeart;
      varying float vCore;
      void main(){
        float core = 1.0 - clamp(length(aHeart.xy - vec2(0.0, -0.04)) / 0.5, 0.0, 1.0);
        vec3 h = aHeart * uHeartAt.w * (1.0 + uBeat * 0.07);
        h.xy = rot2(h.xy, uSpiral * 3.4 * (0.7 + core * 0.5));
        // it gathers from the soul's own light round its heart, and spirals back out into it
        vec3 from = normalize(vec3(aSeed.x - 0.5, aSeed.y - 0.5, aSeed.z - 0.5)) * (0.55 + aSeed.w * 0.5) * uHeartFrom;
        from.xy = rot2(from.xy, -1.2 + uSpiral * 2.0);
        vec3 p = mix(from, h, uHeart) + uHeartAt.xyz;
        vec4 mv = modelViewMatrix * vec4(p, 1.0);
        gl_Position = projectionMatrix * mv;
        vCore = core * uHeart;
        gl_PointSize = (1.5 + aSeed.w * 1.1 + uBeat * vCore * 1.6) * uPixelRatio * (9.0 / -mv.z);
        vA = uHeart * (0.6 + 0.4 * aSeed.w) * uFade;
      }`,
    fragmentShader: /* glsl */ `
      ${UNIFORMS}
      varying float vA;
      varying float vCore;
      void main(){
        float r = length(gl_PointCoord - 0.5);
        float a = 1.0 - smoothstep(0.3, 0.5, r);
        if (a <= 0.0 || vA < 0.003) discard;
        // wine at the edge, lit from within: the core warms towards rose on every beat
        vec3 lit = uDark > 0.5 ? vec3(1.0, 0.45, 0.55) : vec3(0.78, 0.16, 0.3);
        vec3 col = mix(uLoveCol, lit, vCore * vCore * (0.25 + uBeat * 0.75));
        gl_FragColor = vec4(col, a * vA);
      }`,
  });
  const object = new THREE.Points(geometry, material);
  object.frustumCulled = false;
  object.renderOrder = 10;
  return {
    object,
    update(frame, env, show, at = {}) {
      applyFrame(uniforms, frame, env);
      const [x, y, z] = at.heartAt ?? [0, 0.02, 0.45];
      uniforms.uHeartAt.value.set(x, y, z, at.heartSize ?? 0.42);
      uniforms.uHeartFrom.value = at.heartFrom ?? 1;
      // normal blending in both themes keeps the wine a wine (adding light would push it to pink)
      material.blending = THREE.NormalBlending;
      object.visible = show && frame.heart > 0.002 && !at.formsHeart?.(frame);
    },
    dispose() {
      geometry.dispose();
      material.dispose();
    },
  };
}
