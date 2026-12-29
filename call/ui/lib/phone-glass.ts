// Apple's glass has no public way into a page (WebKit, iOS 27). So the app lays it under this see-through
// page where the messages rise over the face, and this page leaves its own ground and face out there.
// Glass takes its light from what lies beneath it: a small live picture of this page's ground and face.
const WIDTH = 160; // (the glass blurs far more than this loses)
const EVERY = 48; // ms

type FaceCanvas = HTMLCanvasElement & { drawn?: () => void };

export function phoneGlass(
  thread: HTMLElement,
  stage: HTMLElement,
  post: (message: { glass: string }) => void
) {
  const root = document.documentElement;
  const chat = thread.closest<HTMLElement>('.vx-chat')!;
  const small = document.createElement('canvas');
  const pen = small.getContext('2d', { alpha: false })!;
  let face: FaceCanvas | null | undefined; // (undefined: the page before may have left its picture up)
  let at = 0;
  let opening: ReturnType<typeof setTimeout>;
  const still = () => face?.dataset.motion === 'reduced'; // (it draws nothing by itself)

  const copy = () => {
    const now = performance.now();
    if (!face || (now - at < EVERY && !still())) return;
    // The app has the glass up before this page opens onto it. Until then its own blur stays.
    if (!at) opening = setTimeout(() => root.setAttribute('data-glass', ''), 2 * EVERY);
    at = now;
    const page = chat.getBoundingClientRect();
    const box = face.getBoundingClientRect();
    const edge = thread.getBoundingClientRect().top;
    const top = window.visualViewport?.offsetTop ?? 0;
    const scale = WIDTH / page.width;
    const look = getComputedStyle(chat);
    small.width = WIDTH;
    small.height = (page.bottom - top) * scale;
    pen.scale(scale, scale);
    pen.translate(-page.left, -top);
    pen.fillStyle = look.getPropertyValue('--chat-ground');
    pen.fillRect(page.left, top, page.width, page.height);
    // (the same haze as conversation.css draws: 66% by 43%, centred at 50% and 29%)
    pen.save();
    pen.translate(page.left + page.width * 0.5, page.top + page.height * 0.29);
    pen.scale(page.width * 0.66, page.height * 0.43);
    const haze = pen.createRadialGradient(0, 0, 0, 0, 0, 1);
    haze.addColorStop(0, look.getPropertyValue('--chat-haze'));
    haze.addColorStop(1, 'transparent');
    pen.fillStyle = haze;
    pen.fillRect(-1, -1, 2, 2);
    pen.restore();
    // (the face only from the messages' edge down: above it the page's own sharp one shows, and must not double)
    pen.beginPath();
    pen.rect(page.left, edge, page.width, page.height);
    pen.clip();
    pen.drawImage(face, box.left, box.top, box.width, box.height);
    post({ glass: small.toDataURL('image/jpeg', 0.8).split(',')[1] });
  };

  const off = () => {
    delete face?.drawn;
    face = null;
    at = 0;
    clearTimeout(opening);
    root.removeAttribute('data-glass');
    post({ glass: '' });
  };

  return {
    lifted(lift: number) {
      if (!root.hasAttribute('data-viv-glass')) return; // (an older app, or iOS before 26: the blur stays)
      const now = lift > 0 ? stage.querySelector<FaceCanvas>('canvas[data-body]') : null;
      if (!now) return face === null || off();
      const top = `${thread.getBoundingClientRect().top - chat.getBoundingClientRect().top}px`;
      const moved = chat.style.getPropertyValue('--thread-top') !== top;
      chat.style.setProperty('--thread-top', top);
      stage.style.setProperty('--thread-lift', `${lift}px`);
      if (now !== face) {
        face = now;
        face.drawn = copy;
        face.addEventListener('webglcontextlost', off, { once: true });
      } else if (!moved || !still()) return;
      face.dispatchEvent(new Event('redraw'));
    },
    off,
  };
}

// The message box stands on the app's glass too. This page says where on the page, and leaves the box's fill and its own
// plain ground out (conversation.css data-box-glass). Raised messages lie on their glass, and glass never lies on glass:
// the box has its fill then, and on a pinched page.
export function boxGlass(
  box: HTMLElement,
  thread: HTMLElement,
  post: (message: { box: number[] } | { voices: number[][] }) => void
) {
  const root = document.documentElement;
  if (root.getAttribute('data-viv-glass') !== 'box') return; // (an older app, or iOS before 26: the blur stays)
  const unglaze = root.getAttribute('data-viv-voice-glass') === '' && voiceGlass(thread, post);
  const view = window.visualViewport;
  let last = '';
  let opening: ReturnType<typeof setTimeout> | undefined;
  const tell = (place: number[]) => {
    const now = String(place);
    if (now === last) return;
    last = now;
    // (with the next frame: this one is on the screen then, and the glass never stands where the box is not yet)
    requestAnimationFrame(() => {
      post({ box: place });
      // (the glass is up before the fill goes)
      if (now && now === last)
        opening ??= setTimeout(() => root.setAttribute('data-box-glass', ''), 2 * EVERY);
    });
  };
  const off = () => {
    clearTimeout(opening);
    opening = undefined;
    root.removeAttribute('data-box-glass');
    tell([]);
  };
  const look = () => {
    const at = box.getBoundingClientRect();
    if (!at.width || (view?.scale ?? 1) > 1.01 || thread.hasAttribute('data-expanded'))
      return off();
    const page = root.getBoundingClientRect();
    const round = parseFloat(getComputedStyle(box).borderTopLeftRadius);
    tell([at.left - page.left, at.top - page.top, at.width, at.height, round]);
  };
  const sized = new ResizeObserver(look);
  sized.observe(box);
  sized.observe(box.closest('.vx-chat')!);
  const raised = new MutationObserver(look);
  raised.observe(thread, { attributes: true, attributeFilter: ['data-expanded'] });
  view?.addEventListener('resize', look);
  look();
  return () => {
    if (unglaze) unglaze();
    sized.disconnect();
    raised.disconnect();
    view?.removeEventListener('resize', look);
    off();
  };
}

// WebKit scrolls these rows independently of its outer UIScrollView. Keep the page's own
// surfaces in motion and in the edge fades. No per-frame messages, audio or text on this bridge.
function voiceGlass(thread: HTMLElement, post: (message: { voices: number[][] }) => void) {
  const root = document.documentElement;
  const view = thread.querySelector<HTMLElement>('[data-slot="message-scroller-viewport"]');
  if (!view) return;
  const opaque = matchMedia('(prefers-reduced-transparency: reduce)');
  const viewport = window.visualViewport;
  let shown: HTMLElement[] = [];
  let rest: ReturnType<typeof setTimeout>;
  let frame = 0;
  let last = '';
  const clear = () => {
    clearTimeout(rest);
    if (frame) cancelAnimationFrame(frame);
    frame = 0;
    if (!last) return;
    for (const row of shown) {
      size.unobserve(row);
      row.removeAttribute('data-voice-glass');
    }
    shown = [];
    last = '';
    post({ voices: [] });
  };
  const settle = () => {
    if (
      document.hidden ||
      opaque.matches ||
      (viewport?.scale ?? 1) > 1.01 ||
      !root.hasAttribute('data-box-glass') ||
      thread.hasAttribute('data-expanded') ||
      view.querySelector('[data-glides], [data-pinned]')
    )
      return clear();
    const edges = view.getBoundingClientRect();
    const page = root.getBoundingClientRect();
    const mask = getComputedStyle(view);
    const px = (name: string) => parseFloat(mask.getPropertyValue(name)) || 0;
    const top = edges.top + Math.max(px('--fade-over'), px('--whole')) - 0.5;
    const bottom = edges.bottom - px('--clear-under') - px('--fade-under') + 0.5;
    const rows: HTMLElement[] = [];
    const voices: number[][] = [];
    // Only the waveform gets material. Captions can wrap independently below it.
    for (const row of view.querySelectorAll<HTMLElement>('.vx-voice')) {
      const at = row.getBoundingClientRect();
      if (at.top >= bottom) break;
      if (!at.width || at.top < top || at.bottom > bottom) continue;
      const shape = getComputedStyle(row);
      const radius = (value: string) =>
        parseFloat(value) * (value.split(' ')[0].endsWith('%') ? at.width / 100 : 1);
      const round = radius(shape.borderTopLeftRadius);
      if (!round) continue;
      rows.push(row);
      voices.push([
        at.left - page.left,
        at.top - page.top,
        at.width,
        at.height,
        round,
        radius(shape.borderBottomLeftRadius),
        radius(shape.borderBottomRightRadius),
      ]);
    }
    if (!rows.length || rows.length > 12) return clear();
    const key = String(voices);
    if (last === key && rows.every((row, i) => row === shown[i])) return;
    post({ voices });
    for (const row of shown) {
      if (rows.includes(row)) continue;
      size.unobserve(row);
      row.removeAttribute('data-voice-glass');
    }
    for (const row of rows) {
      if (shown.includes(row)) continue;
      row.setAttribute('data-voice-glass', '');
      size.observe(row);
    }
    shown = rows;
    last = key;
  };
  const moved = () => {
    clear();
    rest = setTimeout(settle, 160); // Follow the transcript's whole-line fade, including older iOS without scrollend.
  };
  // Captions can grow inside a short, fixed-height thread. Keep the existing plates
  // until the new frames are known. Never subscribe to another row during resize delivery.
  const reflow = () => {
    if (!last) return moved();
    if (!frame)
      frame = requestAnimationFrame(() => {
        frame = 0;
        settle();
      });
  };
  const size = new ResizeObserver(reflow);
  size.observe(thread);
  if (view.firstElementChild) size.observe(view.firstElementChild);
  const moving = ['data-expanded', 'data-glides', 'data-pinned', 'data-autoscrolling'];
  const content = '.vx-voice, .vx-caption';
  const changed = new MutationObserver((entries) => {
    if (
      entries.some(
        ({ target, attributeName }) =>
          target === root || (attributeName && moving.includes(attributeName))
      )
    )
      return moved();
    if (
      entries.some(
        (entry) =>
          entry.type === 'attributes' ||
          (entry.target instanceof Element && entry.target.closest('.vx-caption')) ||
          [...entry.addedNodes, ...entry.removedNodes].some(
            (node) =>
              node instanceof Element && (node.matches(content) || node.querySelector(content))
          )
      )
    )
      reflow();
  });
  changed.observe(root, { attributeFilter: ['data-box-glass'] });
  changed.observe(view, { attributeFilter: ['style'] }); // --whole can change without data-whole changing.
  changed.observe(thread, {
    subtree: true,
    childList: true,
    attributeFilter: [...moving, 'data-note', 'data-scrollable', 'data-whole'],
  });
  view.addEventListener('scroll', moved, { passive: true });
  viewport?.addEventListener('resize', moved);
  opaque.addEventListener('change', moved);
  document.addEventListener('visibilitychange', moved);
  moved();
  return () => {
    changed.disconnect();
    view.removeEventListener('scroll', moved);
    viewport?.removeEventListener('resize', moved);
    opaque.removeEventListener('change', moved);
    document.removeEventListener('visibilitychange', moved);
    clear();
    size.disconnect();
  };
}
