import { poses } from '../art-format.js';
import { UNIFORMS, applyFrame, makeUniforms } from './common.js';

export const meta = {
  id: 'art',
  name: 'My art',
  heart: 'layer',
  heartAt: [0, -0.88, 0.38],
  heartSize: 0.32,
  can: {
    breath: 'rises and settles',
    attention: 'turns towards the hand',
    tension: 'the edge catches sharper light',
    speech: 'light travels out from the centre',
    thinking: 'light gathers inward',
    reach: 'the upper edge brightens',
    droop: 'bows and lowers',
    squash: false,
    hush: 'the glow subsides',
    gaze: false,
    mouth: false,
  },
};

// Keep a transparent border around the art for light spilling past its silhouette.
// Round a solid picture inside its letterbox. Leave cutouts and fine lines intact.
async function surface(THREE, art) {
  if (typeof art !== 'string' || !art.startsWith('data:image/png;base64,')) {
    throw new Error('Local artwork unavailable');
  }
  const image = new Image();
  image.src = art;
  await image.decode();
  const sheet = image.naturalWidth === 768;
  if ((!sheet && image.naturalWidth !== 384) || image.naturalHeight !== image.naturalWidth)
    throw new Error('Unexpected artwork size');
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = sheet ? 340 : 512;
  const ctx = canvas.getContext('2d');
  const texture = new THREE.CanvasTexture(canvas);
  // Filter coverage and colour together to avoid a dark fringe at small sizes.
  texture.premultiplyAlpha = true;
  // The face changes once at the expressive beat. No per-frame copy or extra texture.
  if (!sheet) drawPicture(ctx, image);
  let last = -1;
  function pose(frame) {
    if (!sheet) return;
    const cell = frame.accent >= 0.42 ? Math.max(0, poses.indexOf(frame.expression)) : 0;
    if (cell === last) return;
    last = cell;
    ctx.clearRect(0, 0, 340, 340);
    ctx.drawImage(image, (cell % 3) * 256, Math.floor(cell / 3) * 256, 256, 256, 42, 42, 256, 256);
    texture.needsUpdate = true;
  }
  return { texture, pose, sheet };
}

function drawPicture(ctx, image) {
  ctx.drawImage(image, 64, 64);
  const { data } = ctx.getImageData(64, 64, 384, 384);
  let partial = 0,
    left = 384,
    top = 384,
    right = 0,
    bottom = 0,
    solid = 0;
  for (let i = 0; i < 384 * 384; i++) {
    const alpha = data[4 * i + 3];
    if (alpha < 248) {
      if (alpha) partial++;
      continue;
    }
    const x = i % 384,
      y = Math.floor(i / 384);
    left = Math.min(left, x);
    right = Math.max(right, x + 1);
    top = Math.min(top, y);
    bottom = Math.max(bottom, y + 1);
    solid++;
  }
  const w = right - left,
    h = bottom - top;
  if (solid && partial <= 2 * (w + h) && solid >= w * h * 0.998) {
    ctx.globalCompositeOperation = 'destination-in';
    ctx.roundRect(left + 64, top + 64, w, h, Math.min(w, h) * 0.19);
    ctx.fill();
  }
}

const vertex = /* glsl */ `
  ${UNIFORMS}
  uniform sampler2D uArt;
  varying vec2 vUv;
  varying vec3 vView, vNormal;
  void main() {
    vUv = uv;
    vec3 p = position;
    float dome = max(0., 1. - .28 * dot(p.xy, p.xy));
    float body = textureLod(uArt, uv, 4.).a;
    p.z = body * (.065 + dome * (.115 + .025*uBreath + .032*uSpeak));
    vec4 view = modelViewMatrix * vec4(p, 1.);
    // Interpolate the slope at the bevel to keep glints smooth on a modest grid.
    vec2 d = vec2(1./32., 0.);
    vec2 slope = vec2(textureLod(uArt, uv-d, 4.).a - textureLod(uArt, uv+d, 4.).a,
                      textureLod(uArt, uv-d.yx, 4.).a - textureLod(uArt, uv+d.yx, 4.).a);
    vNormal = normalMatrix*vec3(.45*slope + .064*p.xy, 1.);
    vView = view.xyz;
    gl_Position = projectionMatrix * view;
  }
`;

const fragment = /* glsl */ `
  ${UNIFORMS}
  uniform sampler2D uArt;
  varying vec2 vUv;
  varying vec3 vView, vNormal;
  void main() {
    vec4 art = texture2D(uArt, vUv);
    float bevel = textureLod(uArt, vUv, 3.).a;
    float soft = textureLod(uArt, vUv, 4.65).a;
    vec2 p = (vUv-.5)*2.6667;
    vec3 normal = normalize(vNormal);
    vec3 eye = normalize(-vView);
    vec3 ray = reflect(-eye, normal);
    float r = length(p);
    float quiet = 1.-.69*uHush;
    float crest = .5+.5*cos(6.*r - 3.9*uFlow);
    float gather = .5+.5*cos(7.*r + 3.2*uFlow);
    float signal = uSpeak*crest + (uHear+.58*uInward)*gather;
    float pulse = .5+.5*cos(uFlow*1.05 + 3.*p.y + 2.*p.x);
    float glint = dot(ray.xy, vec2(.76,.65)) + .21*p.x - .57*sin(.85*uFlow+.47);
    float line = exp(-glint*glint*(89.+80.*uTension));
    float lift = uReach*smoothstep(.16,.9,p.y);
    float touch = uAttn.z*exp(-4.*dot(p-uAttn.xy,p-uAttn.xy));
    float energy = quiet*(.37*pulse+.66*signal+.26*lift+.36*touch+.18*uPulse+.46*uAccent);
    float edge = max(0., art.a-bevel);
    vec3 tint = mix(uColor, uColor2, pulse);
    tint = mix(tint, uLoveCol, uHeart);
    vec3 light = mix(tint, vec3(1.), .2+.46*line);
    // Restrict the light to the bevel and a narrow reflection across the surface.
    float gleam = .32*edge*(1.+energy+line) + quiet*line*(.033+.046*signal);
    vec3 enamel = mix(art.rgb, light*art.a, min(.66,gleam));
    float halo = mix(.32,.57,uDark)*soft + .66*bevel;
    float alpha = min(.94, halo*(.42+energy+.47*line)) * (1.-art.a);
    vec3 edgeLight = mix(tint*.46, light, uDark);
    float a = art.a + alpha;
    gl_FragColor = vec4((enamel + edgeLight*alpha)/max(a,.001), a*uFade);
  }
`;

// One mesh, independent of the host's particle budget.
export async function create(THREE, { art } = {}) {
  const { texture, pose, sheet } = await surface(THREE, art);
  const uniforms = makeUniforms(THREE);
  uniforms.uArt = { value: texture };
  const geometry = new THREE.PlaneGeometry(3.28, 3.28, 48, 48);
  const material = new THREE.ShaderMaterial({
    uniforms,
    vertexShader: vertex,
    fragmentShader: fragment,
    transparent: true,
    depthWrite: false,
  });
  const object = new THREE.Mesh(geometry, material);
  return {
    meta: sheet ? { ...meta, heart: 'morph' } : meta,
    object,
    uniforms,
    update(f, env) {
      applyFrame(uniforms, f, env);
      pose(f);
      const live = env.reduced ? 0 : 1 - 0.68 * f.hush;
      const beat = Math.sin(Math.PI * f.phase * (f.variant ? 6 : 4));
      const turn = f.variant ? -1 : 1;
      let pitch = 0,
        lean = 0,
        rise = 0;
      switch (f.expression) {
        case 'love':
          lean = 0.14;
          rise = 0.055 * f.beat;
          break;
        case 'laugh':
          lean = 0.13 * beat;
          rise = 0.075 * Math.abs(beat);
          break;
        case 'surprise':
          pitch = -0.22;
          lean = 0.085;
          rise = 0.095;
          break;
        case 'energized':
          lean = 0.12 * beat;
          pitch = -0.09;
          break;
        case 'angry':
          pitch = 0.23;
          lean = -0.085;
          break;
        case 'sad':
          pitch = 0.17;
          lean = -0.12;
          break;
        case 'stressed':
          lean = 0.056 * beat;
          pitch = 0.13;
          break;
        case 'tired':
          pitch = 0.23;
          lean = -0.19;
          rise = -0.08;
          break;
      }
      const accent = f.accent * (env.reduced ? 0.6 : 1);
      const look = f.attnStrength * live;
      object.rotation.set(
        pitch * accent + 0.085 * f.sorrow - 0.23 * f.attnY * look - 0.075 * f.hear,
        0.31 * f.attnX * look + 0.078 * Math.sin(f.flow * 0.59) * live,
        lean * turn * accent + 0.035 * Math.sin(f.flow * 0.8) * live
      );
      object.position.y = 0.092 * f.lift + rise * accent + 0.042 * f.breath * live;
      object.scale.setScalar(1 + live * (0.017 * f.breath + 0.016 * f.pulse + 0.023 * f.speak));
    },
    dispose() {
      texture.dispose();
      geometry.dispose();
      material.dispose();
    },
  };
}
