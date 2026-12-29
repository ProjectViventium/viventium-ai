import { playbackWave } from './note-wave';
import { glass } from './note-wave-glass';
import { type WaveSignal, steps, waveField } from './note-wave-signal';

const vertex = `#version 300 es
out vec2 st;
void main(){
 st=vec2((gl_VertexID<<1)&2,gl_VertexID&2);
 gl_Position=vec4(st*2.-1.,0.,1.);
}`;

// One drawing surface and one texture for the whole conversation. Each
// visible note keeps only a copy of its last frame while paused.
const shape = new Float32Array(steps * 12);
let held: { of?: WaveSignal; phase: number; mass: number } | undefined; // (whose resting shape stands in it)
type Style = { dark: boolean; palette: number; native: boolean };
type Card = (
  ctx: CanvasRenderingContext2D,
  style: Style,
  head: number,
  phase: number,
  mass: number,
  alpha: number
) => void;
const refresh = new Set<() => void>();
let back: HTMLCanvasElement | undefined;
let render: Card | undefined;

function prepare() {
  const canvas = document.createElement('canvas');
  back = canvas;
  const gl = canvas.getContext('webgl2', {
    antialias: false,
    depth: false,
    stencil: false,
    powerPreference: 'low-power',
  });
  if (!gl) return;
  const compile = () => {
    // A context that was lost comes back with every extension off.
    const parallel = gl.getExtension('KHR_parallel_shader_compile');
    const program = gl.createProgram();
    for (const [kind, source] of [
      [gl.VERTEX_SHADER, vertex],
      [gl.FRAGMENT_SHADER, glass],
    ] as const) {
      const shader = gl.createShader(kind);
      if (!shader) return;
      gl.shaderSource(shader, source);
      gl.compileShader(shader);
      gl.attachShader(program, shader);
      gl.deleteShader(shader);
    }
    gl.linkProgram(program);
    const ready = () => {
      if (gl.isContextLost()) return;
      if (parallel && !gl.getProgramParameter(program, parallel.COMPLETION_STATUS_KHR)) {
        requestAnimationFrame(ready);
        return;
      }
      if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
        gl.deleteProgram(program);
        return;
      }
      gl.useProgram(program);
      gl.bindTexture(gl.TEXTURE_2D, gl.createTexture());
      for (const param of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER])
        gl.texParameteri(gl.TEXTURE_2D, param, gl.NEAREST);
      gl.texStorage2D(gl.TEXTURE_2D, 1, gl.RGBA32F, steps, 3);
      const params = gl.getUniformLocation(program, 'params');
      const surface = gl.getUniformLocation(program, 'surface');
      const nativeGlass = gl.getUniformLocation(program, 'nativeGlass');
      render = (ctx, style, head, phase, mass, alpha) => {
        const { width, height } = ctx.canvas;
        if (canvas.width !== width || canvas.height !== height) {
          canvas.width = width;
          canvas.height = height;
          gl.viewport(0, 0, width, height);
        }
        gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, steps, 3, gl.RGBA, gl.FLOAT, shape);
        gl.uniform4f(surface, +style.dark, style.palette, width / height, 2 / height);
        gl.uniform4f(params, phase, mass, head, 0.28 * phase);
        gl.uniform1i(nativeGlass, +style.native);
        gl.drawArrays(gl.TRIANGLES, 0, 3);
        if (style.native) ctx.clearRect(0, 0, width, height);
        ctx.globalAlpha = style.native ? 1 : alpha;
        ctx.drawImage(canvas, 0, 0);
        ctx.globalAlpha = 1;
      };
      refresh.forEach((restore) => restore());
    };
    requestAnimationFrame(ready);
  };
  canvas.addEventListener('webglcontextlost', (event) => {
    event.preventDefault();
    render = undefined; // (every note keeps its last picture meanwhile)
  });
  canvas.addEventListener('webglcontextrestored', compile);
  compile();
}

export function noteCard(
  canvas: HTMLCanvasElement,
  signal: WaveSignal,
  bar: HTMLInputElement,
  reduced: boolean
) {
  const ctx = canvas.getContext('2d');
  if (!ctx) return;
  const still = reduced || signal.silent;
  const root = document.documentElement;
  const row = canvas.closest('.vx-voice');
  let seen = false;
  let previous = -1;
  let moving = false;
  const style = { dark: false, palette: 0, native: false };
  function draw(at = 0, position = 0, light = at) {
    if (!ctx || !render || !seen || document.hidden) return;
    const head = Math.min(1, Math.max(0, position));
    const dt = (head - previous) * signal.seconds;
    if (still && moving && Math.floor(head * 40) === Math.floor(previous * 40)) return;
    // A short exposure only for adjacent playing frames. A seek always starts clean.
    const blend = !still && moving && previous >= 0 && dt > 0 && dt < 0.065;
    const alpha = blend ? 1 - Math.exp(-dt / 0.0165) : 1;
    previous = head;
    // At rest and with Reduce Motion the wave keeps one shape, and only the progress moves over it.
    const rests = still || !head;
    if (!rests || held?.of !== signal) {
      const to = Math.min(1, head + (light - at) / signal.seconds);
      held = { of: rests ? signal : undefined, ...waveField(signal, shape, to, rests) };
    }
    render(ctx, style, head, held.phase, held.mass, alpha);
  }
  let play = playbackWave(draw);
  const restore = () => {
    if (!render || !seen || document.hidden) return;
    const { clientWidth: w, clientHeight: h } = canvas;
    if (!w || !h) return;
    const scale = Math.min(960 / w, Math.max(1.65, Math.min(2.25, devicePixelRatio)));
    if (canvas.width !== Math.round(w * scale)) canvas.width = Math.round(w * scale);
    if (canvas.height !== Math.round(h * scale)) canvas.height = Math.round(h * scale);
    const { palette } = root.dataset;
    style.dark = root.classList.contains('dark');
    style.palette = palette === 'ginger' ? 1 : palette === 'mono' ? 2 : 0;
    style.native = root.hasAttribute('data-box-glass') && !!row?.hasAttribute('data-voice-glass');
    moving = false;
    previous = -1;
    play = playbackWave(draw);
    play(bar.valueAsNumber, Number(bar.max));
    row?.setAttribute('data-wave', ''); // (the dotted line goes: composer.css)
  };
  const visible = new IntersectionObserver((entries) => {
    seen = entries[entries.length - 1].isIntersecting;
    if (!seen) return;
    if (!back) prepare();
    restore();
  });
  const resize = new ResizeObserver(restore);
  const changes = new MutationObserver(restore);
  visible.observe(canvas);
  resize.observe(canvas);
  changes.observe(root, { attributeFilter: ['class', 'data-palette', 'data-box-glass'] });
  if (row) changes.observe(row, { attributeFilter: ['data-voice-glass'] });
  document.addEventListener('visibilitychange', restore);
  canvas.addEventListener('contextrestored', restore);
  refresh.add(restore);
  return {
    paint(at: number, duration: number, now?: number) {
      moving = now !== undefined;
      play(at, duration, now);
    },
    dispose() {
      refresh.delete(restore);
      visible.disconnect();
      resize.disconnect();
      changes.disconnect();
      document.removeEventListener('visibilitychange', restore);
      canvas.removeEventListener('contextrestored', restore);
    },
  };
}
