import { useSyncExternalStore } from 'react';

const REDUCED = '(prefers-reduced-motion: reduce)';
function follow(told: () => void) {
  const media = matchMedia(REDUCED);
  media.addEventListener('change', told);
  return () => media.removeEventListener('change', told);
}
// Known as a page is first drawn, not one picture later; undefined only while a page the server drew wakes up.
export function useStill() {
  return useSyncExternalStore<boolean | undefined>(
    follow,
    () => matchMedia(REDUCED).matches,
    () => undefined
  );
}

type Light = {
  draw: (dt: number, x: number, y: number, near: number) => void;
  resize?: (width: number, height: number) => void;
  dispose?: () => void;
};

// A small surface with one draw per frame. The clock sleeps with the canvas.
export function lightCanvas(
  canvas: HTMLCanvasElement,
  vertex: string,
  fragment: string,
  setup: (
    gl: WebGL2RenderingContext,
    uniform: (name: string) => WebGLUniformLocation | null
  ) => Light,
  { still = false, compact = false, glass = false } = {}
) {
  const context = canvas.getContext('webgl2', {
    alpha: true,
    antialias: false,
    depth: false,
    powerPreference: 'low-power',
  });
  if (!context || context.isContextLost()) return;
  const gl = context;
  function prepare(context: WebGL2RenderingContext) {
    const program = context.createProgram();
    for (const [type, source] of [
      [context.VERTEX_SHADER, vertex],
      [context.FRAGMENT_SHADER, fragment],
    ] as const) {
      const shader = context.createShader(type)!;
      context.shaderSource(shader, source);
      context.compileShader(shader);
      context.attachShader(program, shader);
      context.deleteShader(shader);
    }
    context.linkProgram(program);
    if (!context.getProgramParameter(program, context.LINK_STATUS)) {
      context.deleteProgram(program);
      return;
    }
    context.useProgram(program);
    const layer = setup(context, (name) => context.getUniformLocation(program, name));
    return {
      draw: layer.draw,
      resize: layer.resize,
      dispose() {
        layer.dispose?.();
        context.useProgram(null);
        context.deleteProgram(program);
      },
    };
  }
  let layer = prepare(gl);
  if (!layer) return;
  let seen = false,
    raf = 0,
    last = 0,
    due = 0,
    movingUntil = 0;
  let x = 0.5,
    y = 0.5,
    targetX = x,
    targetY = y,
    target = 0,
    near = 0;
  function paint(dt: number) {
    layer!.draw(dt, x, y, near);
    if (!canvas.dataset.lit) canvas.dataset.lit = 'yes';
  }
  function frame(ms: number) {
    raf = 0;
    if (!seen || document.hidden || !layer || !canvas.width || !canvas.height) return;
    if (!still) raf = requestAnimationFrame(frame);
    if (ms + 2 < due) return;
    const dt = last ? Math.min(0.05, (ms - last) / 1000) : 0;
    last = ms;
    due = Math.max(ms - 2, Math.min(due, ms + 2)) + 1000 / (compact && ms > movingUntil ? 30 : 60);
    const ease = 1 - Math.exp(-dt * 11);
    x += (targetX - x) * ease;
    y += (targetY - y) * ease;
    near += (target - near) * (1 - Math.exp(-dt * 7));
    paint(dt);
  }
  function refresh() {
    cancelAnimationFrame(raf);
    last = due = raf = 0;
    if (seen && !document.hidden && layer) raf = requestAnimationFrame(frame);
    else near = target = 0;
  }
  function resize() {
    const w = canvas.clientWidth,
      h = canvas.clientHeight;
    if (!w || !h) return;
    const density = glass
      ? Math.min(3, Math.max(2, devicePixelRatio))
      : Math.min(devicePixelRatio, 2, Math.sqrt((compact ? 780000 : 1600000) / (w * h)));
    const width = Math.round(w * density),
      height = Math.round(h * density);
    if (canvas.width !== width || canvas.height !== height) {
      canvas.width = width;
      canvas.height = height;
    }
    gl.viewport(0, 0, width, height);
    layer?.resize?.(w, h);
    if (layer) paint(0); // (with the page around it, never one picture later)
    refresh();
  }
  function move(event: PointerEvent) {
    if (!seen || !event.isPrimary) return;
    const box = canvas.getBoundingClientRect();
    if (!box.width || !box.height) return;
    const u = (event.clientX - box.left) / box.width;
    const v = (event.clientY - box.top) / box.height;
    const distance = glass ? Math.hypot(u - 0.5, v - 0.5) / 1.55 : Math.abs(v - 0.5) / 0.76;
    target = Math.max(0, Math.min(1, (1 - distance) * 3));
    if (!target || (compact && Math.abs(u - 0.5) < 0.12)) {
      target = 0;
      return;
    }
    if (near < 0.002) {
      x = u;
      y = v;
    }
    targetX = u;
    targetY = v;
    movingUntil = performance.now() + 450;
  }
  const leave = () => {
    target = 0;
  };
  const lost = (event: Event) => {
    event.preventDefault();
    layer = undefined;
    delete canvas.dataset.lit;
    refresh();
  };
  const restored = () => {
    layer = prepare(gl);
    resize();
  };
  const signal = new AbortController();
  const options = { passive: true, signal: signal.signal };
  if (!still) {
    window.addEventListener('pointermove', move, options);
    window.addEventListener('pointerdown', move, options);
    window.addEventListener(
      'pointerup',
      (e) => {
        if (e.pointerType !== 'mouse') leave();
      },
      options
    );
    window.addEventListener('blur', leave, options);
    document.addEventListener('pointerleave', leave, options);
    document.addEventListener('pointercancel', leave, options);
  }
  canvas.addEventListener('webglcontextlost', lost);
  canvas.addEventListener('webglcontextrestored', restored);
  document.addEventListener('visibilitychange', refresh, options);
  const io = new IntersectionObserver((entries) => {
    seen = entries[entries.length - 1].isIntersecting;
    refresh();
  });
  const ro = new ResizeObserver(resize);
  io.observe(canvas);
  ro.observe(canvas);
  resize();
  return () => {
    signal.abort();
    ro.disconnect();
    io.disconnect();
    cancelAnimationFrame(raf);
    canvas.removeEventListener('webglcontextlost', lost);
    canvas.removeEventListener('webglcontextrestored', restored);
    layer?.dispose();
    layer = undefined;
    // Theme and motion changes reuse the canvas. On removal, return its context
    // before another trip to Settings can evict the live conversation. (Asked a
    // moment later: as a layout effect ends, its canvas still stands in the page.)
    queueMicrotask(() => {
      if (!canvas.isConnected && !gl.isContextLost())
        gl.getExtension('WEBGL_lose_context')?.loseContext();
    });
  };
}
