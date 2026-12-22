import type { FaceSize } from '@/components/app/conversation-state';
import type { phoneGlass } from '@/lib/phone-glass';

export type ThreadPosition = { threadTop: number; travel: number; scrolling: boolean };

// Native owns the grabber. The face's grid track stays fixed. Only the
// transcript's top margin changes, keeping its scroller and the draft alive.
export function watchPhoneThread(
  thread: HTMLElement,
  post: (message: ThreadPosition | { glass: string }) => void,
  chooseSize: (size: FaceSize) => void,
  under?: typeof phoneGlass
) {
  const stage = thread.parentElement?.querySelector<HTMLElement>('.vx-stage');
  if (!stage) return;
  const viewport = window.visualViewport;
  const glass = under?.(thread, stage, post);
  let fraction = 0;
  let controls = 58;
  let lift = 0;
  let last: ThreadPosition | undefined;
  const measure = (scrolling = false) => {
    const face = stage.getBoundingClientRect();
    if (!face.width || document.documentElement.hasAttribute('data-viv-call')) return;
    const offset = viewport?.offsetTop ?? 0;
    // Leave room for half of a 44pt hit target below the phone toolbar.
    const travel = Math.max(0, face.bottom - Math.max(face.top, offset + controls) - 22);
    const next = Math.round(fraction * travel * 2) / 2;
    if (next !== lift) {
      lift = next;
      thread.style.setProperty('--thread-lift', `${lift}px`);
      thread.toggleAttribute('data-expanded', lift > 0);
    }
    glass?.lifted(lift);
    const threadTop = thread.getBoundingClientRect().top - offset;
    if (!scrolling && last?.threadTop === threadTop && last.travel === travel) return;
    last = { threadTop, travel, scrolling };
    post(last);
  };
  const resize = () => measure();
  const expand = (event: Event) => {
    const detail = (event as CustomEvent).detail;
    const value = detail?.fraction;
    if (Number.isFinite(detail?.controls)) controls = Math.max(58, detail.controls);
    if (!Number.isFinite(value)) return;
    fraction = Math.min(1, Math.max(0, value));
    measure();
  };
  const size = (event: Event) => {
    const next = (event as CustomEvent).detail?.size;
    if (next === 'auto' || next === 'small' || next === 'large') chooseSize(next);
  };

  // Scroll events also come from automatic following, keyboard resize and
  // history prepends. Report only a person's first vertical move per gesture.
  let touch: Touch | undefined;
  let moved = false;
  const start = (event: TouchEvent) => {
    touch = event.touches.length === 1 ? event.touches[0] : undefined;
    moved = false;
  };
  // The divider fades a moment after the scroll ends, as iOS scroll indicators do: report the end too.
  const end = () => {
    if (moved) measure(true);
    moved = false;
  };
  const move = (event: TouchEvent) => {
    if (!touch || event.touches.length !== 1) return;
    const point = event.touches[0];
    const distance = Math.abs(point.clientY - touch.clientY);
    if (distance < 4 || distance <= Math.abs(point.clientX - touch.clientX)) return;
    touch = undefined;
    moved = true;
    measure(true);
  };
  let wheelAt = -Infinity;
  const wheel = (event: WheelEvent) => {
    if (event.ctrlKey || Math.abs(event.deltaY) <= Math.abs(event.deltaX)) return;
    if (event.timeStamp - wheelAt > 180) measure(true);
    wheelAt = event.timeStamp;
  };

  const observer = new ResizeObserver(resize);
  observer.observe(stage);
  observer.observe(thread);
  window.addEventListener('viv:thread-height', expand);
  window.addEventListener('viv:phone-size', size);
  window.addEventListener('resize', resize);
  viewport?.addEventListener('resize', resize);
  viewport?.addEventListener('scroll', resize);
  thread.addEventListener('touchstart', start, { passive: true });
  thread.addEventListener('touchmove', move, { passive: true });
  thread.addEventListener('touchend', end, { passive: true });
  thread.addEventListener('touchcancel', end, { passive: true });
  thread.addEventListener('wheel', wheel, { passive: true });
  measure();
  return () => {
    observer.disconnect();
    glass?.off();
    window.removeEventListener('viv:thread-height', expand);
    window.removeEventListener('viv:phone-size', size);
    window.removeEventListener('resize', resize);
    viewport?.removeEventListener('resize', resize);
    viewport?.removeEventListener('scroll', resize);
    thread.removeEventListener('touchstart', start);
    thread.removeEventListener('touchmove', move);
    thread.removeEventListener('touchend', end);
    thread.removeEventListener('touchcancel', end);
    thread.removeEventListener('wheel', wheel);
    thread.style.removeProperty('--thread-lift');
    thread.removeAttribute('data-expanded');
  };
}
