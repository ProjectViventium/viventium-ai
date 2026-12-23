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
  post: (message: { box: number[] }) => void
) {
  const root = document.documentElement;
  if (root.getAttribute('data-viv-glass') !== 'box') return; // (an older app, or iOS before 26: the blur stays)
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
    sized.disconnect();
    raised.disconnect();
    view?.removeEventListener('resize', look);
    off();
  };
}
