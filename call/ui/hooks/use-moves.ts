import { type RefObject, useEffect, useLayoutEffect, useRef } from 'react';

const VIEW = 'message-scroller-viewport';
const MOVE = { duration: 360, easing: 'cubic-bezier(0.3, 0.7, 0.2, 1)' };

type Form = { compact?: string; size?: string; thread?: string };
const formOf = ({ dataset: { compact, size, thread } }: HTMLElement): Form => ({
  compact,
  size,
  thread,
});

/** Her face goes to its other size, and the words to their other place, in one movement. The page stands in its new form at
 * once and is only drawn on its way there: nothing is laid out anew for each picture, and a line that comes meanwhile comes
 * into its place. `thread`: the box of the words; the section around it is the one that carries `compact`. */
export function useMoves(thread: RefObject<HTMLElement | null>, compact: boolean) {
  const was = useRef(compact);
  const drew = useRef<Form>(undefined); // (what gave the page its form as it was drawn last)
  const moves = useRef<Animation[]>([]);
  // Where the talk stands in its view: one that grows has pushed it on before it can be asked here, and tells it later.
  const place = useRef<number>(undefined);
  useEffect(() => {
    const words = thread.current;
    const keep = ({ target }: Event) => {
      const view = target as HTMLElement;
      if (view.dataset.slot === VIEW) place.current = view.scrollTop;
    };
    words?.addEventListener('scroll', keep, { capture: true, passive: true });
    return () => words?.removeEventListener('scroll', keep, { capture: true });
  }, [thread]);
  useLayoutEffect(() => {
    const words = thread.current;
    const page = words?.parentElement;
    if (!words || !page || was.current === compact) return;
    was.current = compact;
    moves.current.forEach((move) => move.cancel());
    moves.current = [];
    delete page.dataset.moves;
    if (document.hidden || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    const face = page.querySelector<HTMLElement>('.vx-tile :is(.vx-soul, .vx-identity)');
    const list = words.querySelector<HTMLElement>('[data-slot="message-scroller"]');
    const view = words.querySelector<HTMLElement>(`[data-slot="${VIEW}"]`);
    const at = view?.scrollTop;
    // (who reads further up keeps the place; who has just sent a line from there is at the end already)
    const stood = place.current ?? at ?? 0;
    const reads = !!view?.dataset.scrollable?.includes('end') && at! <= stood;
    const stands = (form?: Form) => {
      Object.assign(page.dataset, form);
      return {
        face: face?.getBoundingClientRect(),
        // (where the talk begins: held at its newest line, what its view cannot hold stands above it)
        top:
          words.getBoundingClientRect().top -
          Math.min(
            reads ? stood : Infinity,
            view ? Math.max(0, view.scrollHeight - view.clientHeight) : 0
          ),
      };
    };
    const now = formOf(page);
    const from = stands(drew.current);
    const to = stands(now);
    if (view && at !== undefined && view.scrollTop !== at) view.scrollTop = at;
    if (face && from.face?.width && to.face?.width) {
      const x = from.face.x + from.face.width / 2 - to.face.x - to.face.width / 2;
      const y = from.face.y + from.face.height / 2 - to.face.y - to.face.height / 2;
      const size = from.face.width / to.face.width;
      moves.current.push(
        face.animate(
          [{ transform: `translate(${x}px, ${y}px) scale(${size})` }, { transform: 'none' }],
          MOVE
        )
      );
    }
    const lines = from.top - to.top;
    if (list && Math.abs(lines) >= 1)
      moves.current.push(
        list.animate([{ transform: `translateY(${lines}px)` }, { transform: 'none' }], MOVE)
      );
    // (its small place would cut the larger face)
    page.dataset.moves = '';
    const mine = moves.current;
    void Promise.allSettled(mine.map((move) => move.finished)).then(() => {
      if (moves.current === mine) delete page.dataset.moves;
    });
  }, [thread, compact]);
  useLayoutEffect(() => {
    const page = thread.current?.parentElement;
    if (page) drew.current = formOf(page);
  });
}
