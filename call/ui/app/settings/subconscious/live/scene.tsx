'use client';

// Her brain in 3D (three.js through React Three Fiber): regions placed top to bottom the way a turn travels, axons
// between them, and signals that run along an axon when a recorded step happens, lighting it behind them. Each region
// is a living neuron (neuron.tsx) held in a paired lattice of cortical folds and branching fibres. Only the
// recorded paths carry a signal. The view leans with the pointer and rests between frames when motion is reduced.
//
// It watches its own first frames: a frame that comes out all black (it happened: one NaN in a shader, spread by
// the bloom over the whole view) is said to the page, which draws again without the bloom and, if that is black too,
// shows the plain view. A lost WebGL context is said too, and so is its return.
import { type MutableRefObject, useEffect, useMemo, useRef } from 'react';
import * as THREE from 'three';
import { Canvas, useFrame, useThree } from '@react-three/fiber';
import { Bloom, EffectComposer } from '@react-three/postprocessing';
import {
  CORE,
  GLOW,
  PULSE,
  type Placed,
  type Region,
  type Signal,
  crowded,
  inside,
  reach,
} from './brain';
import { controls, lattice } from './mesh';
import { Neuron } from './neuron';

export type Live = {
  lit: Map<string, { at: number; state: string; pending: boolean }>; // region id -> when it lights (performance seconds)
  pulses: { from: string; to: string; start: number; color: string }[];
};

// What the scene tells the page about itself.
export type Health = 'drawn' | 'black' | 'lost' | 'restored';

const AFTER = 1.1; // seconds an axon keeps the light of a signal that arrived
const LOOK_AT = new THREE.Vector3(0, 0.55, 0);
const BACKGROUND = '#0a0b0e'; // (graphite: never pure black, so a black frame is known to be a broken one)
const now = () => performance.now() / 1000;
const ease = (k: number) => k * k * (3 - 2 * k);

function curve(a: Region, b: Region): THREE.CubicBezierCurve3 {
  const [c, d] = controls(a.at, b.at);
  return new THREE.CubicBezierCurve3(
    new THREE.Vector3(...a.at),
    new THREE.Vector3(...c),
    new THREE.Vector3(...d),
    new THREE.Vector3(...b.at)
  );
}

// An axon: the two regions' colours along it, faint at rest and fading into each membrane; a signal is a bright head
// with the axon lit behind it, and a little afterglow once it has arrived.
const AXON = {
  vertexShader: `
    varying vec2 vUv;
    void main() { vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`,
  fragmentShader: `
    uniform vec3 uA; uniform vec3 uB; uniform float uRest;
    uniform float uSelected;
    uniform vec3 uSignal; uniform float uHead; uniform float uDir; uniform float uOn; uniform float uAfter;
    varying vec2 vUv;
    void main() {
      float u = clamp(vUv.x, 0.0, 1.0);
      float ends = smoothstep(0.0, 0.14, u) * (1.0 - smoothstep(0.86, 1.0, u));
      float rest = uRest * (0.3 + 0.7 * ends);
      float behind = (uHead - u) * uDir;
      float trail = uOn * step(0.0, behind) * exp(-clamp(behind, 0.0, 1.0) * 5.0);
      float head = uOn * exp(-abs(behind) * 55.0);
      // The selected route stays visible at rest, brighter toward its destination.
      float along = uSelected > 0.0 ? u : 1.0 - u;
      float selected = abs(uSelected) * ends * (0.46 + 0.54 * along);
      vec3 colour = mix(uA, uB, u) * (rest + selected * 1.3)
                  + uSignal * (trail * 1.6 + head * 5.0 + uAfter * ends * 0.8);
      gl_FragColor = vec4(colour, clamp(rest + selected + trail * 0.85 + head + uAfter * ends * 0.45, 0.0, 1.0));
    }`,
};

function Axon({
  a,
  b,
  live,
  selected,
}: {
  a: Region;
  b: Region;
  live: MutableRefObject<Live>;
  selected: number;
}) {
  const both = a.runs && b.runs;
  const core = CORE.some((c) => c.id === a.id) && CORE.some((c) => c.id === b.id);
  const width = core ? 0.0105 : 0.006;
  const geometry = useMemo(
    () => new THREE.TubeGeometry(curve(a, b), 64, width, 6, false),
    [a, b, width]
  );
  // At rest: the path every turn takes is clear, the cortices' quieter, a cortex switched off almost gone.
  const rest = !both ? 0.02 : core ? 0.3 : a.size > 0.2 || b.size > 0.2 ? 0.18 : 0.09;
  const material = useMemo(
    () =>
      new THREE.ShaderMaterial({
        ...AXON,
        uniforms: {
          uA: { value: new THREE.Color(a.color).lerp(new THREE.Color('#8b95a7'), 0.15) },
          uB: { value: new THREE.Color(b.color).lerp(new THREE.Color('#8b95a7'), 0.15) },
          uRest: { value: rest },
          uSelected: { value: 0 },
          uSignal: { value: new THREE.Color() },
          uHead: { value: 0 },
          uDir: { value: 1 },
          uOn: { value: 0 },
          uAfter: { value: 0 },
        },
        transparent: true,
        depthWrite: false,
        blending: THREE.AdditiveBlending,
        toneMapped: false,
      }),
    [a.color, b.color, rest]
  );
  useEffect(
    () => () => {
      geometry.dispose();
      material.dispose();
    },
    [geometry, material]
  );
  useFrame(() => {
    const t = now();
    let last: Live['pulses'][number] | undefined;
    for (const p of live.current.pulses)
      if (
        ((p.from === a.id && p.to === b.id) || (p.from === b.id && p.to === a.id)) &&
        t >= p.start
      )
        if (!last || p.start > last.start) last = p;
    const u = material.uniforms;
    u.uSelected.value = selected;
    if (!last) {
      u.uOn.value = 0;
      u.uAfter.value = 0;
      return;
    }
    const k = (t - last.start) / PULSE;
    const forward = last.from === a.id;
    u.uSignal.value.set(last.color);
    u.uHead.value = forward ? Math.min(k, 1.2) : 1 - Math.min(k, 1.2);
    u.uDir.value = forward ? 1 : -1;
    u.uOn.value = k <= 1 ? 1 : Math.max(0, 1 - (k - 1) * 4);
    u.uAfter.value = k <= 1 ? 0 : ease(Math.max(0, 1 - (t - last.start - PULSE) / AFTER));
  });
  return <mesh geometry={geometry} material={material} />;
}

// A single dynamic point buffer. A bright leading core, two winding filaments
// and an arrival flare travel together. Negative diameter marks the fixed
// focus ring during replay. There is no looping animation or idle traffic.
const SPARK = {
  vertexShader: `
    attribute float diameter;
    attribute vec3 tint;
    uniform float halfHeight;
    varying vec3 vTint;
    varying float vRing;
    void main() {
      vec4 eye = modelViewMatrix * vec4(position, 1.0);
      gl_Position = projectionMatrix * eye;
      gl_PointSize = clamp(abs(diameter) * halfHeight * projectionMatrix[1][1] / max(-eye.z, 0.01), 1.0, 240.0);
      vTint = tint;
      vRing = step(diameter, 0.0);
    }`,
  fragmentShader: `
    varying vec3 vTint;
    varying float vRing;
    void main() {
      float r = length(gl_PointCoord * 2.0 - 1.0);
      float spark = exp(-r * r * 6.5) + 1.5 * exp(-r * r * 42.0);
      float d = abs(r - 0.82);
      float ring = 1.0 - smoothstep(0.0, 0.055, d);
      gl_FragColor = vec4(vTint * mix(spark, ring, vRing), 1.0);
    }`,
};

function Pulses({
  regions,
  live,
  selection,
  still,
}: {
  regions: Region[];
  live: MutableRefObject<Live>;
  selection: Signal | null;
  still: boolean;
}) {
  const { byId, curves } = useMemo(
    () => ({
      byId: new Map(regions.map((r) => [r.id, r])),
      curves: new Map<string, THREE.CubicBezierCurve3>(),
    }),
    [regions]
  );
  const { geometry, material, positions, colors, sizes, point, tint } = useMemo(() => {
    const capacity = 1024;
    const geometry = new THREE.BufferGeometry();
    const attribute = (name: string, size: number) => {
      const data = new THREE.BufferAttribute(new Float32Array(capacity * size), size);
      geometry.setAttribute(name, data.setUsage(THREE.DynamicDrawUsage));
      return data;
    };
    const material = new THREE.ShaderMaterial({
      ...SPARK,
      uniforms: { halfHeight: { value: 1 } },
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
      toneMapped: false,
    });
    geometry.setDrawRange(0, 0);
    return {
      geometry,
      material,
      positions: attribute('position', 3),
      colors: attribute('tint', 3),
      sizes: attribute('diameter', 1),
      point: new THREE.Vector3(),
      tint: new THREE.Color(),
    };
  }, []);
  useEffect(
    () => () => {
      geometry.dispose();
      material.dispose();
    },
    [geometry, material]
  );

  useFrame(({ invalidate, gl }) => {
    material.uniforms.halfHeight.value = gl.domElement.height * 0.5;
    const t = now();
    const { pulses, lit } = live.current;
    let i = 0;
    const target = selection && byId.get(selection.to);
    if (selection && target) {
      positions.setXYZ(i, ...target.at);
      tint.set(selection.color);
      colors.setXYZ(i, tint.r, tint.g, tint.b);
      sizes.setX(i++, -target.size * 3.25);
    }
    // Keep overlapping signals independent, even ones going opposite ways.
    let kept = 0;
    for (const p of pulses) {
      const age = t - p.start;
      if (age >= PULSE + AFTER + 0.2) continue;
      pulses[kept++] = p;
      const k = age / PULSE;
      if (still || k < 0 || k > 1.22 || i + 32 > sizes.count) continue;
      const key = p.from + '>' + p.to;
      let c = curves.get(key);
      if (!c) {
        const a = byId.get(p.from),
          b = byId.get(p.to);
        if (!a?.runs || !b?.runs) continue;
        c = curve(a, b);
        curves.set(key, c);
      }
      tint.set(p.color);
      const angle = Math.atan2(c.v3.y - c.v0.y, c.v3.x - c.v0.x);
      const x = Math.sin(angle),
        y = -Math.cos(angle);
      const fade = 1 - ease(Math.max(0, (k - 1) / 0.22));
      for (let j = 0; j < 11; j++) {
        const at = k - j * 0.028;
        if (at < 0) break;
        c.getPointAt(Math.min(1, at), point);
        const weight = fade * (1 - j / 11);
        const size = j ? 0.12 * weight : k < 1 ? 0.33 : 0.55 * fade;
        const strength = j ? weight : 2.6 * fade;
        positions.setXYZ(i, point.x, point.y, point.z);
        colors.setXYZ(i, tint.r * strength, tint.g * strength, tint.b * strength);
        sizes.setX(i++, size);
        if (!j) continue;
        const radius = 0.096 * Math.sin(Math.PI * Math.min(1, at)) * Math.sin(j * 0.28);
        const phase = at * 19 - j * 0.24;
        const width = radius * Math.cos(phase),
          depth = radius * Math.sin(phase);
        for (let sign = -1; sign <= 1; sign += 2) {
          positions.setXYZ(
            i,
            point.x + sign * width * x,
            point.y + sign * width * y,
            point.z + sign * depth
          );
          colors.setXYZ(i, tint.r * weight, tint.g * weight, tint.b * weight);
          sizes.setX(i++, 0.096 * weight);
        }
      }
    }
    pulses.length = kept;
    geometry.setDrawRange(0, i);
    if (i) {
      for (const attr of [positions, colors, sizes]) {
        attr.clearUpdateRanges();
        attr.addUpdateRange(0, i * attr.itemSize);
        attr.needsUpdate = true;
      }
    }
    if (still || document.hidden) return;
    if (kept) return invalidate();
    for (const l of lit.values()) if (t - l.at < GLOW) return invalidate();
  });
  return <points geometry={geometry} material={material} frustumCulled={false} />;
}

// One static buffer and one draw call. Cool violet to the left, ice to the right.
// This depth layer cannot obscure a region or produce a moving light of its own.
function Lattice() {
  const [vertices, colours] = useMemo(() => {
    const xyz: number[] = [],
      rgb: number[] = [];
    lattice((a, b, weight) => {
      xyz.push(...a, ...b);
      for (const p of [a, b]) {
        const k = (p[0] + 4) / 8;
        rgb.push(weight * (0.28 - 0.23 * k), weight * (0.22 + 0.43 * k), weight);
      }
    });
    return [new Float32Array(xyz), new Float32Array(rgb)];
  }, []);
  return (
    <lineSegments renderOrder={-1}>
      <bufferGeometry>
        <bufferAttribute attach="attributes-position" args={[vertices, 3]} />
        <bufferAttribute attach="attributes-color" args={[colours, 3]} />
      </bufferGeometry>
      <lineBasicMaterial
        transparent
        opacity={0.34}
        depthWrite={false}
        vertexColors
        toneMapped={false}
        blending={THREE.AdditiveBlending}
      />
    </lineSegments>
  );
}

// A faint cool haze far behind the brain: the dark has depth.
const HAZE = {
  vertexShader: `
    varying vec2 vUv;
    void main() { vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`,
  fragmentShader: `
    uniform vec3 uColor; uniform vec3 uDeep;
    varying vec2 vUv;
    void main() {
      vec2 p = (vUv - vec2(0.5, 0.55)) * vec2(1.7, 1.0);
      float d = length(p);
      float a = exp(-d * d * 7.0) * 0.11 + exp(-d * 3.5) * 0.045;
      gl_FragColor = vec4(mix(uDeep, uColor, exp(-d * 4.0)) * a, a);
    }`,
};

function Haze() {
  const material = useMemo(
    () =>
      new THREE.ShaderMaterial({
        ...HAZE,
        uniforms: {
          uColor: { value: new THREE.Color('#7f9cc4') },
          uDeep: { value: new THREE.Color('#3b4a66') },
        },
        transparent: true,
        depthWrite: false,
        blending: THREE.AdditiveBlending,
        toneMapped: false,
      }),
    []
  );
  useEffect(() => () => material.dispose(), [material]);
  return (
    <mesh position={[0, 0.4, -9]} material={material} renderOrder={-2}>
      <planeGeometry args={[46, 26]} />
    </mesh>
  );
}

// Each region's label follows it on screen, just under its sphere (crisp HTML text, not in the scene): moved
// directly, no React state, and only on a frame that draws.
function Places({
  regions,
  labels,
}: {
  regions: Region[];
  labels: MutableRefObject<Map<string, HTMLElement>>;
}) {
  const at = useMemo(() => new THREE.Vector3(), []);
  const boxes = useRef(new Map<string, [number, number]>()); // (each name's size: read again when the stage resizes)
  const stage = useRef('');
  // When 3D takes over from the flat map, place its labels even if the scene is still.
  const invalidate = useThree((state) => state.invalidate);
  useEffect(() => invalidate(), [invalidate]);
  useFrame(({ camera, size, gl }) => {
    if (gl.getContext().isContextLost()) return; // (the plain view stands in, and places the names itself)
    if (stage.current !== `${size.width}x${size.height}`) {
      stage.current = `${size.width}x${size.height}`;
      boxes.current.clear();
    }
    const placed: Placed[] = [];
    let holder: HTMLElement | null = null;
    for (const r of regions) {
      const el = labels.current.get(r.id);
      if (!el) continue;
      at.set(r.at[0], r.at[1], r.at[2]).project(camera);
      const cx = ((at.x + 1) / 2) * size.width;
      const cy = ((1 - at.y) / 2) * size.height;
      at.set(r.at[0], r.at[1] - r.size * 1.08, r.at[2]).project(camera);
      let box = boxes.current.get(r.id);
      if (!box?.[0]) boxes.current.set(r.id, (box = [el.offsetWidth, el.offsetHeight]));
      const x = inside(((at.x + 1) / 2) * size.width, box[0], size.width);
      const y = ((1 - at.y) / 2) * size.height;
      // (whole pixels: crisp, and still; never lower than its place: on a phone the sphere below is a pixel away)
      const transform = `translate(${Math.round(x)}px, ${Math.floor(y)}px)`;
      if (el.style.transform !== transform) el.style.transform = transform;
      // Where its sphere shows (centre, radius): the page test checks that no name covers another's.
      const ball: [number, number, number] = [
        Math.round(cx),
        Math.round(cy),
        Math.round((y - cy) / 1.08),
      ];
      if (el.dataset.ball !== ball.join(' ')) el.dataset.ball = ball.join(' ');
      placed.push({ id: r.id, x, y: y + 7 + box[1] / 2, w: box[0], h: box[1], ball });
      holder = el.parentElement;
    }
    if (!holder) return;
    const was = holder.dataset.tight === 'true';
    const tight = crowded(placed, was ? 12 : 0); // (back to every name only with room to spare)
    if (tight !== was) holder.dataset.tight = String(tight);
  });
  return null;
}

function Frame({ wide }: { wide: number }) {
  // Far enough back that every region and its label fits, whatever the stage's shape (a phone stands tall), and
  // further when the cortices reach further out (more cards).
  const { camera, scene, size, invalidate } = useThree();
  useEffect(() => {
    const aspect = size.width / Math.max(1, size.height);
    camera.position.z = Math.max(10.6, (11.4 * Math.max(1, (wide + 0.75) / 4.25)) / aspect);
    camera.lookAt(LOOK_AT);
    // The haze keeps its depth from the camera: stepped back (a phone, more cards), the brain is not dimmer.
    if (scene.fog instanceof THREE.Fog) {
      scene.fog.near = camera.position.z + 0.9;
      scene.fog.far = camera.position.z + 11.4;
    }
    invalidate();
  }, [camera, scene, size, invalidate, wide]);
  return null;
}

function Drift({ still }: { still: boolean }) {
  // A slight lean with the pointer, and a slow sway of its own: depth you feel, never a spinning model. The sway rests
  // while the pointer is over the stage, so what you aim at holds still. Under reduced motion the view holds still.
  const invalidate = useThree((state) => state.invalidate);
  const over = useRef(false);
  const swing = useRef(1);
  useEffect(() => {
    if (still) return;
    const move = (e: PointerEvent) => {
      const inside = Boolean((e.target as Element | null)?.closest?.('.vlx-stage'));
      if (inside || over.current) invalidate();
      over.current = inside;
    };
    const out = (e: PointerEvent) => {
      if (!e.relatedTarget) over.current = false; // (it left the window)
    };
    window.addEventListener('pointermove', move);
    document.addEventListener('pointerout', out);
    return () => {
      window.removeEventListener('pointermove', move);
      document.removeEventListener('pointerout', out);
    };
  }, [invalidate, still]);
  useFrame(({ camera, pointer, clock }) => {
    if (still) return;
    const t = clock.elapsedTime;
    swing.current += ((over.current ? 0 : 1) - swing.current) * 0.03;
    // (side to side only: up and down it would move a name onto the sphere under it on a phone, where they all but touch)
    const x = pointer.x * 0.6 + Math.sin(t * 0.11) * 0.35 * swing.current;
    const y = 0.6 + pointer.y * 0.3;
    if (Math.abs(camera.position.x - x) + Math.abs(camera.position.y - y) > 0.002) {
      camera.position.x += (x - camera.position.x) * 0.06;
      camera.position.y += (y - camera.position.y) * 0.06;
      camera.lookAt(LOOK_AT);
      if (over.current && !document.hidden) invalidate();
    }
  });
  return null;
}

function Ambient({ still }: { still: boolean }) {
  // The neurons' slow life: about 20 frames a second while the tab is seen; none under reduced motion.
  const invalidate = useThree((state) => state.invalidate);
  const canvas = useThree((state) => state.gl.domElement);
  useEffect(() => {
    if (still) return;
    let timer: number | undefined;
    const view = new IntersectionObserver((entries) => {
      window.clearInterval(timer);
      if (entries[entries.length - 1].isIntersecting)
        timer = window.setInterval(() => {
          if (!document.hidden) invalidate();
        }, 50);
    });
    view.observe(canvas);
    return () => {
      window.clearInterval(timer);
      view.disconnect();
    };
  }, [canvas, still, invalidate]);
  return null;
}

function Kick({ version, live }: { version: number; live: MutableRefObject<Live> }) {
  // A signal can arrive between frames. Give the neuron its peak on the first drawable frame,
  // once, before its material is updated. Playback and the recorded times stay on their own clock.
  useFrame(({ gl }) => {
    if (!live.current.lit.size || document.hidden || gl.getContext().isContextLost()) return;
    const t = now();
    for (const light of live.current.lit.values()) {
      if (light.pending && t >= light.at) {
        light.at = t;
        light.pending = false;
      }
    }
  }, -1);
  // A new step to show: draw again (the scene otherwise sleeps).
  const invalidate = useThree((state) => state.invalidate);
  useEffect(() => {
    invalidate();
  }, [version, invalidate]);
  return null;
}

// Three rows of what was just drawn, read before the browser shows it. All of it exactly black is a broken frame: the
// background is graphite, never pure black.
function black(gl: THREE.WebGLRenderer): boolean {
  const c = gl.getContext();
  const w = c.drawingBufferWidth;
  const h = c.drawingBufferHeight;
  gl.setRenderTarget(null);
  const row = new Uint8Array(w * 4);
  let zero = 0;
  for (const y of [0.25, 0.5, 0.75]) {
    c.readPixels(0, Math.floor(h * y), w, 1, c.RGBA, c.UNSIGNED_BYTE, row);
    for (let i = 0; i < row.length; i += 4) if (!row[i] && !row[i + 1] && !row[i + 2]) zero++;
  }
  return zero >= w * 3 * 0.98;
}

// The first frames, looked at: the 4th (once what draws is all set up) and the 24th. It draws the scene itself when
// there is no bloom to draw it (`render`).
function Check({
  render,
  priority,
  onHealth,
}: {
  render: boolean;
  priority: number;
  onHealth: (health: Health) => void;
}) {
  const invalidate = useThree((state) => state.invalidate);
  const frames = useRef(0);
  const seen = useRef(-1);
  const done = useRef(false);
  useFrame(({ gl, scene, camera }) => {
    if (render) gl.render(scene, camera);
    if (done.current) return;
    const context = gl.getContext();
    if (context.isContextLost() || !context.drawingBufferWidth || !context.drawingBufferHeight)
      return;
    const drew = gl.info.render.frame !== seen.current;
    seen.current = gl.info.render.frame;
    if (drew) frames.current += 1;
    if (drew && (frames.current === 4 || frames.current === 24)) {
      if (black(gl)) {
        done.current = true;
        onHealth('black');
        return;
      }
      if (frames.current === 4) onHealth('drawn');
      else done.current = true;
    }
    // Start the scene, then check frame 24 when it arrives without forcing idle redraws.
    if (frames.current < 4) invalidate();
  }, priority);
  return null;
}

export default function Scene({
  regions,
  wires,
  selection,
  live,
  labels,
  version,
  hovered,
  picked,
  still,
  bloom,
  onHealth,
}: {
  regions: Region[];
  wires: [string, string][];
  selection: Signal | null;
  live: MutableRefObject<Live>;
  labels: MutableRefObject<Map<string, HTMLElement>> | null;
  version: number;
  hovered: string | null; // (what a pointer or a finger is on: the page finds it, the nearest sphere on screen)
  picked: string | null;
  still: boolean; // reduced motion: no lean, no sway, no drift
  bloom: boolean; // the glow: off only when a frame with it came out black
  onHealth: (health: Health) => void;
}) {
  const byId = useMemo(() => new Map(regions.map((r) => [r.id, r])), [regions]);
  const told = useRef(onHealth);
  told.current = onHealth;
  // (a canvas taken away has its context given up, which a browser says as a loss: after that, nothing is told)
  const here = useRef(true);
  useEffect(() => {
    here.current = true;
    return () => {
      here.current = false;
    };
  }, []);
  return (
    <Canvas
      frameloop="demand"
      dpr={[1, 2]}
      camera={{ position: [0, 0.6, 10.6], fov: 38 }}
      gl={{ antialias: !bloom }}
      onCreated={({ gl }) => {
        gl.domElement.addEventListener(
          'webglcontextlost',
          () => here.current && told.current('lost')
        );
        gl.domElement.addEventListener(
          'webglcontextrestored',
          () => here.current && told.current('restored')
        );
      }}
    >
      <Kick version={version} live={live} />
      <Ambient still={still} />
      <Frame wide={reach(regions)} />
      <color attach="background" args={[BACKGROUND]} />
      <fog attach="fog" args={[BACKGROUND, 11.5, 22]} />
      <Haze />
      <Lattice />
      {wires.map(
        ([a, b]) =>
          byId.has(a) &&
          byId.has(b) && (
            <Axon
              key={`${a}>${b}`}
              a={byId.get(a)!}
              b={byId.get(b)!}
              live={live}
              selected={
                selection?.to === b && selection.from.includes(a)
                  ? 1
                  : selection?.to === a && selection.from.includes(b)
                    ? -1
                    : 0
              }
            />
          )
      )}
      {regions.map((r) => (
        <Neuron
          key={r.id}
          region={r}
          live={live}
          hovered={hovered === r.id}
          picked={picked === r.id}
          still={still}
        />
      ))}
      <Pulses regions={regions} live={live} selection={selection} still={still} />
      {labels && <Places regions={regions} labels={labels} />}
      <Drift still={still} />
      {bloom ? (
        <>
          <EffectComposer multisampling={2}>
            <Bloom
              mipmapBlur
              luminanceThreshold={0.5}
              luminanceSmoothing={0.3}
              intensity={1.55}
              radius={0.82}
            />
          </EffectComposer>
          <Check render={false} priority={2} onHealth={(h) => told.current(h)} />
        </>
      ) : (
        <Check render priority={1} onHealth={(h) => told.current(h)} />
      )}
    </Canvas>
  );
}
