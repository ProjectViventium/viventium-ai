import { type RefObject, useLayoutEffect, useRef } from 'react';

const MOVE = { duration: 360, easing: 'cubic-bezier(0.3, 0.7, 0.2, 1)' };

/** Her face goes to its other size, and the words to their other place, in one movement. The page stands in its new form at
 * once and is only drawn on its way there: nothing is laid out anew for each picture, and a line that comes meanwhile comes
 * into its place. `thread`: the box of the words; the section around it is the one that carries `compact`. */
export function useMoves(thread: RefObject<HTMLElement | null>, compact: boolean) {
  const was = useRef(compact);
  const moves = useRef<Animation[]>([]);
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
    const view = words.querySelector<HTMLElement>('[data-slot="message-scroller-viewport"]');
    const at = view?.scrollTop;
    const stands = (form: boolean) => {
      page.dataset.compact = String(form);
      return {
        face: face?.getBoundingClientRect(),
        // (where the talk begins: held at its newest line, what its view cannot hold stands above it)
        top:
          words.getBoundingClientRect().top -
          (view ? Math.max(0, view.scrollHeight - view.clientHeight) : 0),
      };
    };
    const from = stands(!compact);
    const to = stands(compact);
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
}
