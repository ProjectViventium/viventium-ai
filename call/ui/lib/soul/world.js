// The Mac host owns navigation, chrome and the background. This is its single transparent scene.
export function createWorld(THREE) {
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(32, 1, 0.1, 400);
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
    },
    dispose() {
      scene.clear();
    },
  };
}
