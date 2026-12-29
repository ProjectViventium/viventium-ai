// Her very first hello is said to its end, and the person can answer it aloud. Her agent asks
// this page once ("viv.hello", call/agent.py hears_answer); Talk goes on here as a press turns it on, seen as on, and one
// press turns it off. Only in the Mac app's own window: the app says whether that window is in front, macOS allows the
// microphone already and no other program uses one (tools/menubar/main.swift). What passes in a moment is asked again. In a
// browser, or when the app says nothing, it stays off. No imports, so it runs as it is in Node too (tests/first_hello_aloud_test.py).

/** The app says as it opens the window of a first setup that her first hello is still to come (window.vivHello). She needs some
 * seconds more, and a dark bar beside her silent window read as "she is off": until that hello has been said and Talk went on, or
 * did not, Talk shows that it comes. It says no more than that: nothing is heard or kept, and a press turns Talk on as ever. */
export const HELLO_OVER = 'vivHelloOver';
export const HELLO_ASKED = 'vivHelloAsked'; // (she said it, and her agent asks for the answer: answerAloud ends it by itself)
export const HELLO_BUSY = 'vivHelloBusy';
export const HELLO_MS = 30_000; // she is here, can hear, and begins no hello for as long: it is not coming any more
export const HELLO_SAID_MS = 8_000; // it was said, and nobody asks for its answer: Talk does not go on by itself

/** Her hello was answered here, or they were quicker (a press, a message). */
export function helloOver() {
  delete (window as { vivHello?: boolean }).vivHello;
  window.dispatchEvent(new Event(HELLO_OVER));
}

type Page = {
  free: () => boolean; // the mode is Talk, nothing chosen or half written on this page yet, the microphone off, the page in view
  hearing: () => string; // why she cannot hear yet, '' once she can
  loads: () => boolean; // that is her hearing on its way here, and the page's line says so
  front: (still: () => boolean, wait: number, busyUntil: number) => Promise<boolean>;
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
  if (!still() || !(await page.front(still, left, asked + loads)) || !still()) return 'off';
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

/** Ask again for a window behind another or a busy microphone. Only the latter can use the rest of the first
 * hello's hearing allowance. Never start after the agent has stopped waiting for the answer. */
export async function inFront(
  host: Host,
  still: () => boolean,
  wait = 15_000,
  busyUntil = 0
): Promise<boolean> {
  const app = host.webkit?.messageHandlers?.appearance;
  if (typeof app?.postMessage !== 'function') return false;
  let word: unknown;
  const most = Date.now() + wait;
  let until = most;
  let busy = false;
  const show = (taken: boolean) => {
    if (busy === taken) return;
    busy = taken;
    host.dispatchEvent(new CustomEvent(HELLO_BUSY, { detail: taken }));
  };
  const told = (e: Event) => {
    const { detail } = e as CustomEvent<unknown>;
    if (detail !== 'hear' && detail !== 'no' && detail !== 'not now' && detail !== 'busy') return;
    word = detail;
    if (detail === 'busy') until = Math.max(most, busyUntil);
    if (detail === 'not now') until = most;
    show(detail === 'busy');
  };
  host.addEventListener('viventium:command', told);
  try {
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
    show(false);
  }
}
