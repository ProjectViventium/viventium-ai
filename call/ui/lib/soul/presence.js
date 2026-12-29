// The host owns intent, speech, permissions and delivery. This module only draws the current state.
import * as THREE from 'three';
import { colours } from './bodies/common.js';
import { createHeartLayer, createSwarm, loadBody } from './bodies/index.js';
import { createCorona } from './corona.js';
import { createExpression, durationOf, levelsOf, voicePreview } from './expression.js';
import { createHand } from './forces.js';
import { ACTIVITIES, BANDS, PARTICIPATION, createState } from './state.js';
import { createWorld } from './world.js';

const activities = new Set(ACTIVITIES.map((a) => a.id));
const modes = new Set(PARTICIPATION.map((p) => p.id));
const bounded = (x, max = 1) => (Number.isFinite(x) ? Math.min(max, Math.max(0, x)) : 0);
const noMood = () => Object.fromEntries(BANDS.map(({ id }) => [id, 50]));
export const contract = 1;

export async function mount(element, initial = {}) {
  // Event handlers live for the entire room. Do not retain its initial artwork in their options.
  const { art, ...options } = initial;
  const canvas = document.createElement('canvas');
  canvas.setAttribute('aria-hidden', 'true');
  canvas.style.cssText = 'display:block;width:100%;height:100%';
  element.appendChild(canvas);
  const motion = options.motion ?? 'alien';
  const query = matchMedia('(prefers-reduced-motion: reduce)');
  // A media change owns the transition. No media query reads in the draw loop.
  let prefersReduced = query.matches;
  const reduced = () => options.reduced ?? prefersReduced;
  const initialBody = options.body ?? 'field';
  const state = createState({ motion, world: 'water', bands: noMood() });
  const expr = createExpression({ motion, reduced: reduced() });
  const hand = createHand();
  const ray = new THREE.Raycaster();
  const ndc = new THREE.Vector2();
  const plane = new THREE.Plane(new THREE.Vector3(0, 0, 1), 0);
  const point = new THREE.Vector3();
  const stage = element.closest('.vx-stage') ?? element;
  let renderer, world, swarm, heart, corona, shape, leaving, retained, resizeObserver, viewport;
  let dark = options.theme !== 'light',
    generation = 0,
    disposed = false,
    visible = false,
    raf = 0;
  let voice, unpose;
  let last = 0,
    due = 0,
    settling = 0,
    dirty = true,
    hover = false,
    pointValid = false;
  let large = false,
    width = 1,
    pixelCap = 2,
    frames = 0,
    slow = 0;
  const signal = new AbortController();
  const listen = (target, type, fn) =>
    target.addEventListener(type, fn, { passive: true, signal: signal.signal });
  function release(body) {
    if (!body) return;
    body.object.removeFromParent();
    body.dispose();
  }
  // Keep at most one downloaded mesh ready for another look on this canvas.
  function retire(body) {
    if (body?.retainWhileVisible && canSee()) {
      release(retained);
      body.object.removeFromParent();
      retained = body;
    } else release(body);
  }
  function destroy() {
    if (disposed) return;
    disposed = true;
    generation++;
    cancelAnimationFrame(raf);
    clearTimeout(unpose);
    signal.abort();
    resizeObserver?.disconnect();
    viewport?.disconnect();
    for (const layer of [shape, leaving, retained, swarm, heart, corona]) release(layer);
    world?.dispose();
    renderer?.dispose();
    renderer?.forceContextLoss();
    canvas.remove();
  }
  function fail() {
    if (disposed) return;
    destroy();
    options.onFailed?.();
  }
  const canSee = () => visible && !document.hidden && !disposed;
  function wake() {
    if (canSee() && !raf && shape) raf = requestAnimationFrame(frame);
  }
  function touch() {
    dirty = true;
    settling = performance.now() + 620;
    wake();
  }
  let fitted = '';
  const phone = !!element.closest('[data-viv-phone]');
  let pointRatio;
  let supersampled = false,
    sampleCap = 400,
    sampled = 0,
    late = 0;
  function fit(w = Math.max(1, canvas.clientWidth), h = Math.max(1, canvas.clientHeight)) {
    const side = Math.max(w, h);
    // The phone's 335px canvas frames the same pose. Scale screen-space marks with the short axis.
    const scale = phone ? 1 : Math.min(1, Math.min(w, h) / 335);
    const body = shape ? state.body : initialBody;
    const strands = body === 'field' || body === 'filament';
    const density = devicePixelRatio || 1;
    // Three floors the buffer but rounds the viewport. Keep both on the same pixel.
    const detail = strands && pixelCap === 2 && scale < 1 ? sampleCap / side + Number.EPSILON : 0;
    const ratio = Math.min(pixelCap, Math.max(density, detail), 1000 / side);
    pointRatio = scale < 1 ? ratio * scale : undefined;
    supersampled = ratio > density;
    if (fitted === `${w} ${h} ${ratio}`) return false;
    fitted = `${w} ${h} ${ratio}`;
    width = w;
    renderer.setDrawingBufferSize(w, h, ratio);
    world.layout(w, h);
    return true;
  }
  function resize() {
    if (disposed) return;
    const emptied = fit();
    touch();
    // (back from Settings it has its room again a picture before it is said to be in sight)
    if (!emptied || !shape || !canvas.clientWidth || document.hidden) return;
    try {
      draw(1 / 240); // (a new size empties the canvas: she is drawn with the page around her, never one picture later)
    } catch {
      fail();
    }
  }
  // Her picture as she stands now, for a page drawn before a face of its own can run (Settings). Drawn and copied in one
  // go, so it also works while this canvas is out of sight.
  canvas.portrait = (into, id, art) => {
    const same = shape && state.body === id && shape.source === (id === 'art' ? art : undefined);
    if (disposed || !same || !into.clientWidth) return false;
    try {
      fit(into.clientWidth, into.clientHeight);
      into.width = canvas.width;
      into.height = canvas.height;
      shape.uniforms.uFade.value = 1;
      dirty = true;
      draw(1 / 60, null);
      into.getContext('2d').drawImage(canvas, 0, 0);
      return true;
    } catch {
      return false; // (that page waits for its own face, as before)
    } finally {
      resize();
    }
  };
  function visibility() {
    if (!canSee()) {
      release(retained);
      release(leaving);
      retained = leaving = undefined;
      cancelAnimationFrame(raf);
      raf = 0;
      forget();
      hand.reset();
      // A selected preview belongs to Settings until Stop or its timer fires.
      if (!expr.rehearsing) expr.clear();
      last = due = 0;
    } else touch();
    options.onVisible?.(canSee());
  }
  function forget() {
    if (!hover) return;
    hover = pointValid = false;
    state.attention = { x: 0, y: 0, strength: 0 };
    touch();
  }
  function pointer(event) {
    if (!canSee() || reduced() || !event.isPrimary) return;
    // Convert only events over this stage, never track the rest of the desktop.
    const box = canvas.getBoundingClientRect();
    if (!box.width || !box.height) return;
    ndc.set(
      ((event.clientX - box.left) / box.width) * 2 - 1,
      1 - ((event.clientY - box.top) / box.height) * 2
    );
    const radius = ndc.length();
    if (radius >= 1.5) return forget();
    hover = true;
    pointValid = radius < 0.94;
    state.attention = { x: ndc.x, y: ndc.y, strength: Math.max(0.08, 0.69 - radius * 0.31) };
    touch();
  }
  function handStep(dt) {
    let hit = null;
    if (pointValid && !reduced() && last) {
      // Match the visible body even as it wakes, floats or leans forward.
      world.bodyRoot.getWorldPosition(point);
      plane.constant = -point.z;
      ray.setFromCamera(ndc, world.camera);
      if (ray.ray.intersectPlane(plane, point)) {
        hit = world.bodyRoot.worldToLocal(point);
      }
    }
    hand.update(hit, dt);
    if (hand.circled) {
      if (!reduced() && state.participation === 'talk') expr.moment('whirl', false, hand.circled);
      hand.circled = 0;
    }
  }

  // A form change keeps all live signals and the original expression clock.
  async function setBody(id, art) {
    if (disposed || !Object.hasOwn(loadBody, id)) return;
    const local = ++generation;
    const source = id === 'art' ? art : undefined;
    if (shape && state.body === id && shape.source === source) return;
    let next;
    try {
      if (leaving?.meta.id === id && leaving.source === source) {
        next = leaving;
        leaving = undefined;
      } else if (retained?.meta.id === id) {
        next = retained;
        retained = undefined;
      } else {
        const mod = await loadBody[id]();
        if (disposed || local !== generation) return;
        large =
          canvas.clientWidth >= 395 &&
          pixelCap === 2 &&
          !reduced() &&
          (navigator.hardwareConcurrency || 4) >= 6;
        next = await mod.create(THREE, { count: large ? 9000 : 5200, art: source });
        if (source) next.source = source;
        if (disposed || local !== generation) return release(next);
        // Keep the previous shape moving while WebKit prepares the next shaders.
        if (renderer.extensions.has('KHR_parallel_shader_compile')) {
          await renderer.compileAsync(next.object, world.camera, world.scene);
          if (disposed || local !== generation) return release(next);
        }
      }
      retire(leaving);
      // A switch can finish after the canvas hid. No fade will run there.
      leaving = canSee() ? shape : undefined;
      if (!leaving) release(shape);
      shape = next;
      state.body = id;
      if (reduced()) shape.uniforms.uFade.value = 1;
      else if (!shape.object.parent) shape.uniforms.uFade.value = 0;
      world.bodyRoot.add(shape.object);
      if (shape.meta.heart === 'layer' && !heart) {
        heart = createHeartLayer(THREE);
        world.bodyRoot.add(heart.object);
      }
      if (id === 'field' && !corona) {
        corona = createCorona(THREE);
        world.bodyRoot.add(corona.object);
      }
      canvas.dataset.body = id;
      resize();
    } catch {
      if (next && next !== shape) release(next);
      if (local === generation) fail();
    }
  }
  function update(next = {}) {
    if (disposed) return;
    let changed = false;
    if (activities.has(next.activity) && state.activity !== next.activity) {
      state.activity = next.activity;
      if (!reduced()) expr.react('shift');
      changed = true;
    }
    if (modes.has(next.participation) && state.participation !== next.participation) {
      state.participation = next.participation;
      changed = true;
    }
    if (next.bands !== undefined) {
      // This is a full observation. Disabled, missing and invalid levels forget their old value.
      const bands = noMood();
      for (const id of Object.keys(bands)) {
        const level = next.bands?.[id];
        if (Number.isFinite(level)) bands[id] = bounded(level, 100);
      }
      // A disabled band can outlive its input in a heart, yawn or gleam. Retire that expression too.
      const ids = Object.keys(bands);
      if (ids.some((id) => bands[id] !== state.bands[id])) {
        if (ids.some((id) => state.bands[id] !== 50 && !Number.isFinite(next.bands?.[id])))
          expr.clear();
        state.bands = bands;
        changed = true;
      }
    }
    if (next.audio) state.audio = { in: bounded(next.audio.in), out: bounded(next.audio.out) };
    if (next.workload !== undefined && next.workload !== state.workload) {
      state.workload = bounded(next.workload, 1e4);
      changed = true;
    }
    if (changed) touch();
  }
  function draw(dt, input = voice ? voice(reduced()) : options.sample?.()) {
    if (input) update(input);
    // Under Reduce Motion we can still check for the end of speech without redrawing a still pose.
    if (reduced() && !dirty) return;
    dirty = false;
    handStep(dt);
    const f = expr.step(state, dt);
    const env = {
      dark,
      pixelRatio: renderer.getPixelRatio(),
      pointRatio,
      camera: world.camera,
      dt,
      reduced: reduced(),
      world: state.world,
      colours: colours(f, dark),
      hand,
      state,
      viewH: canvas.height,
    };
    world.update(f, env, shape.meta);
    const fade = reduced() ? 1 : 1 - Math.exp(-dt / 0.062);
    shape.uniforms.uFade.value += (1 - shape.uniforms.uFade.value) * fade;
    shape.update(f, env);
    if (leaving) {
      leaving.uniforms.uFade.value *= 1 - fade;
      if (leaving.uniforms.uFade.value < 0.02) {
        retire(leaving);
        leaving = undefined;
      } else leaving.update(f, env);
    }
    if (corona) {
      corona.object.visible = state.body === 'field' && width >= 146;
      if (corona.object.visible) corona.update(f, env, shape.uniforms.uFade.value);
    }
    swarm.update(f, env);
    if (!state.workload) swarm.object.visible = false;
    if (heart) heart.update(f, env, shape.meta.heart === 'layer', shape.meta);
    renderer.clear();
    renderer.render(world.scene, world.camera);
    canvas.drawn?.(); // (this frame can be copied only now: lib/phone-glass.ts)
    const feels = f.expression ?? '';
    if (canvas.dataset.feels !== feels) canvas.dataset.feels = feels;
    if (canvas.dataset.activity !== state.activity) canvas.dataset.activity = state.activity;
    if (canvas.dataset.mode !== state.participation) canvas.dataset.mode = state.participation;
    if (canvas.dataset.workers !== String(state.workload))
      canvas.dataset.workers = String(state.workload);
    if (canvas.dataset.hand !== (hover ? 'near' : 'away'))
      canvas.dataset.hand = hover ? 'near' : 'away';
  }
  function frame(now) {
    raf = 0;
    if (!canSee()) return;
    const busy =
      now < settling || voice || expr.animating || state.audio.out > 0.02 || state.audio.in > 0.02;
    const interval = 1000 / (reduced() ? 12 : busy ? 60 : 30);
    const gap = now - last;
    // Carry small display-clock variations forward. A 15 ms frame is not a missed frame.
    if (!last || now + 3 >= due || (dirty && gap >= 12)) {
      const dt = last ? Math.max(0, Math.min(0.1, (now - last) / 1000)) : 1 / 60;
      last = now;
      try {
        // Give up only the extra samples. Idle delays must not lower detail on a larger screen.
        if (supersampled && !reduced() && gap > 0) {
          if (gap > (busy ? 27 : 44) && ++late === 15) {
            sampleCap = 0;
            fit();
          }
          if (++sampled === 45) sampled = late = 0;
        }
        draw(dt);
        if (pixelCap > 1.25 && !reduced() && gap > 0 && busy) {
          if (gap > 27) slow++;
          if (++frames === 45) {
            if (slow > 14) {
              large = false;
              pixelCap = 1.25;
              resize();
            }
            slow = frames = 0;
          }
        }
        due = Math.max(now - 3, Math.min(due, now + 3)) + interval;
      } catch {
        fail();
        return;
      }
    }
    if (
      !reduced() ||
      now < settling ||
      (options.sample && (state.audio.in > 0.02 || state.audio.out > 0.02))
    )
      wake();
  }

  try {
    renderer = new THREE.WebGLRenderer({
      canvas,
      antialias: (devicePixelRatio || 1) < 2,
      alpha: true,
      powerPreference: 'low-power',
    });
    renderer.debug.onShaderError = () => {
      throw new Error('Soulface shader unavailable');
    };
    renderer.autoClear = false;
    renderer.setClearColor(0x000000, 0);
    renderer.outputColorSpace = THREE.LinearSRGBColorSpace;
    world = createWorld(THREE);
    swarm = createSwarm(THREE);
    world.soul.add(swarm.object);
    resizeObserver = new ResizeObserver(resize);
    resizeObserver.observe(canvas);
    resize();
    viewport = new IntersectionObserver((entries) => {
      visible = entries[entries.length - 1].isIntersecting;
      visibility();
    });
    viewport.observe(canvas);
    listen(document, 'visibilitychange', visibility);
    listen(canvas, 'webglcontextlost', fail);
    listen(canvas, 'redraw', touch);
    listen(query, 'change', (event) => {
      prefersReduced = event.matches;
      expr.setReduced(reduced());
      forget();
      hand.reset();
      canvas.dataset.motion = reduced() ? 'reduced' : 'full';
      touch();
    });
    canvas.dataset.motion = reduced() ? 'reduced' : 'full';
    listen(stage, 'pointermove', pointer);
    listen(stage, 'pointerdown', pointer);
    listen(stage, 'pointerleave', forget);
    listen(stage, 'pointercancel', forget);
    listen(stage, 'pointerup', (event) => {
      if (event.pointerType !== 'mouse') forget();
    });
    listen(window, 'blur', forget);
    // The first download can outlive the panel. Release the context as soon as its owner leaves.
    if (options.signal?.aborted) destroy();
    else {
      if (options.signal) listen(options.signal, 'abort', destroy);
      if (options.bands) {
        // Already in her mood as she is first drawn, never on her way there from none.
        update({ bands: options.bands });
        for (let n = 0; n < 60; n++) expr.step(state, 0.1);
        expr.clear(true);
      }
      await setBody(initialBody, art);
    }
  } catch {
    fail();
  }
  return {
    get ok() {
      return !disposed;
    },
    contract,
    update,
    destroy,
    setBody,
    // Hidden Conversation defers constructing a replacement, but should forget removed pixels now.
    retireArtUnless(source) {
      if (disposed || canSee() || !shape?.source || shape.source === source) return;
      generation++;
      release(shape);
      shape = undefined;
      renderer.clear();
      delete canvas.dataset.body;
    },
    // One real reaction, as she has it. Under Reduce Motion it is a still pose for the same time.
    feel(kind, size) {
      if (disposed || !canSee() || !expr.feel(kind, size, state.body)) return false;
      if (reduced()) {
        clearTimeout(unpose);
        unpose = setTimeout(() => {
          expr.clear();
          touch();
        }, 3200);
      }
      touch();
      return true;
    },
    // Settings uses a private instance. No mood or reaction is sent back to the host.
    durationOf,
    rehearse(kind, body) {
      if (disposed) return;
      expr.clear(true);
      const clock = () => performance.now() / 1000;
      voice = voicePreview(kind, clock);
      if (voice) {
        update({ bands: {} });
      } else {
        update({ bands: levelsOf(kind) });
        const take = expr.rehearse(kind, body, clock);
        if (take) options.onRehearsal?.(take);
      }
      touch();
      return () => {
        if (voice) {
          voice = undefined;
          update({ activity: 'present', audio: { in: 0, out: 0 } });
        }
        expr.clear(true);
        touch();
      };
    },
    react(kind) {
      if (!disposed && !reduced()) {
        expr.react(kind);
        touch();
      }
    },
    setTheme(name) {
      dark = name !== 'light';
      touch();
    },
    invalidate: touch,
  };
}
