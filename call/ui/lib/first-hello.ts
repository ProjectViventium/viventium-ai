// Her very first hello is said to its end, and the person can answer it aloud. Her agent asks
// this page once ("viv.hello", call/agent.py hears_answer); Talk goes on here as a press turns it on, seen as on, and one
// press turns it off. Only in the Mac app's own window: the app says whether that window is in front, macOS allows the
// microphone already and no other program uses one (tools/menubar/main.swift). What passes in a moment is asked again. In a
// browser, or when the app says nothing, it stays off. No imports, so it runs as it is in Node too (tests/first_hello_aloud_test.py).

type Page = {
  free: () => boolean; // the mode is Talk, nothing chosen or half written on this page yet, the microphone off, the page in view
  hearing: () => string; // why she cannot hear yet, '' once she can
  loads: () => boolean; // that is her hearing on its way here, and the page's line says so
  front: (still: () => boolean, wait: number) => Promise<boolean>; // (asked for as long as `still`, at most `wait` ms)
  on: () => Promise<boolean>;
};

/** Turns Talk on for the answer to her first hello, or leaves everything as it is. Whether it is on. On a new Mac her hearing
 * may still be on its way: waited for as long as an early press of Talk is (lib/native-call.ts EARS_MS). */
export async function answerAloud(
  page: Page,
  wait = 15_000,
  loads = 90_000
): Promise<'on' | 'off'> {
  const asked = Date.now();
  while (page.free() && page.hearing() && Date.now() - asked < (page.loads() ? loads : wait))
    await new Promise((resolve) => setTimeout(resolve, 40));
  const still = () => page.free() && !page.hearing();
  const left = Math.max(5_000, wait - (Date.now() - asked)); // (her agent waits for this answer longer than for both)
  if (!still() || !(await page.front(still, left)) || !still()) return 'off';
  try {
    return (await page.on()) ? 'on' : 'off';
  } catch {
    return 'off'; // (nobody pressed anything: the button says what a press of theirs meets)
  }
}

type Host = EventTarget & {
  webkit?: { messageHandlers?: { appearance?: { postMessage?: (said: string) => void } } };
};

const AGAIN = 500; // ms

/** The Mac app's own word on whether this window may hear now: "hear", "no", or "not now" for what can pass in a moment
 * (another window in front), and then it is asked again. A busy app says it late. No yes within `wait` ms is a no. */
export async function inFront(host: Host, still: () => boolean, wait = 15_000): Promise<boolean> {
  const app = host.webkit?.messageHandlers?.appearance;
  if (typeof app?.postMessage !== 'function') return false;
  let word: unknown;
  const told = (e: Event) => {
    const { detail } = e as CustomEvent<unknown>;
    if (detail === 'hear' || detail === 'no' || detail === 'not now') word = detail;
  };
  host.addEventListener('viventium:command', told);
  try {
    const until = Date.now() + wait;
    let asked = -Infinity;
    while (still() && Date.now() < until) {
      if (word === 'hear' || word === 'no') return word === 'hear';
      if (asked < 0 || (word && Date.now() - asked >= AGAIN)) {
        word = undefined;
        asked = Date.now();
        app.postMessage('hello');
      }
      await new Promise((resolve) => setTimeout(resolve, 40));
    }
    return false;
  } finally {
    host.removeEventListener('viventium:command', told);
  }
}
