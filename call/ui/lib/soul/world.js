// The Mac host owns navigation, chrome and the background. This is its single transparent scene.
const MOTES_VERT = /* glsl */ `
uniform float uTime, uPixelRatio;
attribute vec4 aSeed;
varying float vA;
void main(){
  vec3 p = position;
  float t = uTime;
  p.y += mod(t * (0.05 + aSeed.x * 0.06) + aSeed.y * 26.0, 26.0) - 13.0;
  p.x += sin(t * 0.3 + aSeed.z * 20.0) * 0.2;
  vec4 mv = modelViewMatrix * vec4(p, 1.0);
  gl_Position = projectionMatrix * mv;
  gl_PointSize = (1.0 + aSeed.w * 1.4) * uPixelRatio * clamp(10.0 / -mv.z, 0.4, 2.2);
  vA = clamp(1.4 - (-mv.z) / 26.0, 0.0, 1.0) * (0.25 + aSeed.w * 0.35);
}`;

const MOTES_FRAG = /* glsl */ `
uniform float uDark;
varying float vA;
void main(){
  float a = 1.0 - smoothstep(0.32, 0.5, length(gl_PointCoord - 0.5));
  if (a <= 0.0) discard;
  gl_FragColor = vec4(uDark > 0.5 ? vec3(0.9, 0.95, 1.0) : vec3(0.15, 0.2, 0.25), a * vA * (uDark > 0.5 ? 0.6 : 0.35));
}`;

export function createWorld(THREE) {
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(32, 1, 0.1, 400);
  // Floating motes give the silhouette depth.
  const moteCount = 1400;
  const motePos = new Float32Array(moteCount * 3);
  const moteSeed = new Float32Array(moteCount * 4);
  for (let i = 0; i < moteCount; i++) {
    motePos.set(
      [(Math.random() - 0.5) * 44, (Math.random() - 0.5) * 26, 6 - Math.random() * 34],
      i * 3
    );
    moteSeed.set([Math.random(), Math.random(), Math.random(), Math.random()], i * 4);
  }
  const moteGeo = new THREE.BufferGeometry();
  moteGeo.setAttribute('position', new THREE.BufferAttribute(motePos, 3));
  moteGeo.setAttribute('aSeed', new THREE.BufferAttribute(moteSeed, 4));
  const moteUni = {
    uTime: { value: 0 },
    uPixelRatio: { value: 1 },
    uDark: { value: 1 },
  };
  const motes = new THREE.Points(
    moteGeo,
    new THREE.ShaderMaterial({
      uniforms: moteUni,
      vertexShader: MOTES_VERT,
      fragmentShader: MOTES_FRAG,
      transparent: true,
      depthWrite: false,
    })
  );
  motes.frustumCulled = false;
  scene.add(motes);

  const soul = new THREE.Group();
  scene.add(soul);
  // bodies hang from their own root so playful motion moves the body, never the soul's place or the page under it
  const bodyRoot = new THREE.Group();
  // waking: on opening, the soul unfurls from a small gathered self (calm motion: it is simply there)
  const born = performance.now();
  soul.add(bodyRoot);

  return {
    scene,
    camera,
    soul,
    bodyRoot,
    layout(width, height) {
      camera.aspect = width / height;
      camera.position.z =
        1.75 / (Math.tan((camera.fov * Math.PI) / 360) * Math.min(1, camera.aspect));
      camera.updateProjectionMatrix();
      camera.updateMatrixWorld();
    },
    update(frame, env, body) {
      // Grounded characters play the impulse in their joints, keeping ground contact.
      const grounded = body?.grounded;
      // play: a hop and a sway on the body root, in the motion style's rhythm; calm motion keeps a trace of it
      const bounce = grounded ? 0 : frame.bounce * (env.reduced ? 0.3 : 1);
      const beat = frame.t * 2.2 * frame.rhythm;
      bodyRoot.rotation.z = Math.sin(beat) * 0.11 * bounce;
      bodyRoot.position.y = (Math.abs(Math.sin(beat)) - 0.5) * 0.12 * bounce;
      // wing: it stops turning and floats in its place, very slowly, like something held up by water
      const drift = grounded ? 0 : (frame.drift ?? 0) * (env.reduced ? 0.4 : 1);
      bodyRoot.position.y +=
        (Math.sin(frame.t * 0.42) * 0.15 + Math.sin(frame.t * 0.17 + 2.1) * 0.06) * drift;
      bodyRoot.position.x = Math.sin(frame.t * 0.27 + 1.3) * 0.09 * drift;
      bodyRoot.rotation.z += Math.sin(frame.t * 0.31) * 0.025 * drift;
      // surprise jumps towards you, then settles back
      bodyRoot.position.z = grounded ? 0 : (frame.toward ?? 0) * 0.42;
      const woke = env.reduced ? 1 : 1 - Math.exp(-(performance.now() - born) / 170);
      bodyRoot.scale.setScalar(0.38 + 0.62 * woke);

      if (!env.reduced) moteUni.uTime.value += env.dt;
      moteUni.uPixelRatio.value = env.pixelRatio;
      moteUni.uDark.value = env.dark ? 1 : 0;
    },
    dispose() {
      moteGeo.dispose();
      motes.material.dispose();
    },
  };
}
