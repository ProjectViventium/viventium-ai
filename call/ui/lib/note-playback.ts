const speeds = [1, 1.25, 1.5, 2];

export const nextSpeed = (rate: number) => speeds[(speeds.indexOf(rate) + 1) % speeds.length];

// Only read on first playback. A private page may have no writable storage.
const speedKey = 'viventium.note.speed';
let rate: number | undefined;
export function playbackSpeed() {
  if (rate === undefined) {
    rate = 1;
    try {
      const saved = Number(window.localStorage.getItem(speedKey));
      if (speeds.includes(saved)) rate = saved;
    } catch {}
  }
  return rate;
}

export function changeSpeed() {
  rate = nextSpeed(playbackSpeed());
  try {
    window.localStorage.setItem(speedKey, String(rate));
  } catch {}
  return rate;
}

// Clockwise, from the top. A scrub to the very end must not start another note.
export function ringTime(x: number, y: number, duration: number) {
  const turn = Math.atan2(x, -y) / (2 * Math.PI);
  return Math.min(Math.max(0, duration - 0.05), (turn < 0 ? 1 + turn : turn) * duration);
}

// A note can unload out of view. Remember its row only while this chat exists.
const finished = new WeakSet<Element>();

function following(item: Element) {
  let next = item.nextElementSibling;
  while (next?.matches('[data-slot="message-scroller-item"]')) {
    if (next.querySelector('[data-film]')) return next;
    next = next.nextElementSibling;
  }
}

export function continueVideo(el: HTMLVideoElement) {
  const item = el.closest('[data-slot="message-scroller-item"]');
  if (!item || !el.ended || document.hidden || window.vivCallActive) return;
  finished.add(item);
  const next = following(item);
  if (!next || finished.has(next)) return;
  const viewport = item.closest<HTMLElement>('[data-slot="message-scroller-viewport"]');
  if (!viewport) return;
  const view = viewport.getBoundingClientRect();
  const current = el.getBoundingClientRect();
  if (current.bottom <= view.top || current.top >= view.bottom) return;
  const film = next.querySelector<HTMLElement>('[data-film]:not([inert])');
  if (!film) return;
  const player = () => film.querySelector<HTMLVideoElement>('.vx-movie video');
  const play = (target: HTMLVideoElement) => {
    if (target.ended || target.error || !target.paused || document.hidden || window.vivCallActive)
      return;
    // Browsers which require another gesture leave the next play button available.
    void target.play().catch(() => {});
  };
  const target = player();
  if (target) return play(target);
  // A long exchange can put the next clip outside the lazy loading margin.
  // Bring only that card into view, then wait for its existing loader.
  if (!film.hasAttribute('data-loading')) {
    if (!film.querySelector('[role="status"]')) return;
    viewport.scrollTop += Math.max(0, film.getBoundingClientRect().top - view.top - 32);
  }
  const wait = new AbortController();
  const cancel = () => wait.abort();
  const observer = new MutationObserver(() => {
    if (!el.ended || !el.isConnected || !film.isConnected || following(item) !== next || film.inert)
      return cancel();
    const loaded = player();
    if (!loaded && (film.hasAttribute('data-loading') || film.querySelector('[role="status"]')))
      return;
    cancel();
    if (loaded) play(loaded);
  });
  // (a film already on its way may take longer, from away: any press or scroll still ends the wait)
  const deadline = setTimeout(() => film.hasAttribute('data-loading') || cancel(), 8000);
  wait.signal.onabort = () => {
    clearTimeout(deadline);
    observer.disconnect();
  };
  observer.observe(film, { childList: true, attributeFilter: ['data-loading', 'inert'] });
  observer.observe(item.parentElement!, { childList: true });
  for (const event of [
    'pointerdown',
    'keydown',
    'wheel',
    'play',
    'visibilitychange',
    'vivCallActive',
  ])
    window.addEventListener(event, cancel, { capture: true, signal: wait.signal });
}

// The larger view brings in rows above the film. They take their own height only as they are drawn, and a picture there
// comes later still: each would push the film's controls under the lower edge. The reader's own scroll ends this.
function keepPlace(box: HTMLElement, view: HTMLElement) {
  const row = box.closest<HTMLElement>('[data-slot="message-scroller-item"]');
  if (!row || !view.firstElementChild) return;
  let top = row.offsetTop;
  const hand = new AbortController();
  const rows = new ResizeObserver(() => {
    if (!box.isConnected || !box.hasAttribute('data-wide')) return hand.abort();
    if (!view.clientHeight) return; // (Settings stands over the conversation: its place comes back by itself)
    const by = row.offsetTop - top;
    top += by;
    if (by) view.scrollTop += by;
  });
  hand.signal.onabort = () => rows.disconnect();
  rows.observe(view.firstElementChild);
  for (const event of ['wheel', 'touchmove', 'keydown'])
    view.addEventListener(event, () => hand.abort(), { passive: true, signal: hand.signal });
}

// Resize once, then animate just the composited circle, not the whole transcript.
export function sizeFilm(box: HTMLElement, wide: boolean) {
  if (box.hasAttribute('data-wide') === wide) return;
  const before = box.getBoundingClientRect();
  const view = box.closest<HTMLElement>('[data-slot="message-scroller-viewport"]');
  // Use the transcript's normal reader gesture so its resize observer doesn't
  // scroll from the movie back to the newest message during the transition.
  if (view && wide) view.dispatchEvent(new WheelEvent('wheel', { bubbles: true }));
  box.toggleAttribute('data-wide', wide);
  if (view && wide) {
    const bounds = view.getBoundingClientRect();
    const rect = box.getBoundingClientRect();
    const top = view.querySelector('[data-pinned]')?.getBoundingClientRect().bottom ?? bounds.top;
    const short = bounds.bottom - top < 312;
    const above = rect.top - top - (short ? 12 : 32);
    const below = rect.bottom - bounds.bottom + (short ? 12 : 68);
    view.scrollTop += Math.min(above, Math.max(0, below));
    keepPlace(box, view);
  }
  if (!before.width || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  const after = box.getBoundingClientRect();
  if (!after.width) return;
  const dx = before.left - after.left;
  const dy = before.top - after.top;
  box.animate(
    [
      { transform: `translate(${dx}px, ${dy}px) scale(${before.width / after.width})` },
      { transform: 'none' },
    ],
    { duration: wide ? 240 : 180, easing: 'cubic-bezier(.22,.78,.25,1)' }
  );
}
