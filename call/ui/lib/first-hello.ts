// Her very first hello is said to its end, and the person can answer it aloud. Her agent asks
// this page once ("viv.hello", call/agent.py hears_answer); Talk goes on here as a press turns it on, seen as on, and one
// press turns it off. Only in the Mac app's own window: the app says whether that window is in front, macOS allows the
// microphone already and no other program uses one (tools/menubar/main.swift). In a browser, or when the app says nothing,
// it stays off. No imports, so it runs as it is in Node too (tests/first_hello_aloud_test.py).

type Page = {
  free: () => boolean; // nothing chosen or half written on this page yet, the microphone off, the page in view
  hearing: () => string; // why she cannot hear yet, '' once she can
  front: () => Promise<boolean>;
  on: () => Promise<boolean>;
};

/** Turns Talk on for the answer to her first hello, or leaves everything as it is. Whether it is on. */
export async function answerAloud(page: Page, wait = 15_000): Promise<'on' | 'off'> {
  const until = Date.now() + wait;
  while (page.free() && page.hearing() && Date.now() < until)
    await new Promise((resolve) => setTimeout(resolve, 40));
  if (!page.free() || page.hearing() || !(await page.front()) || !page.free()) return 'off';
  try {
    return (await page.on()) ? 'on' : 'off';
  } catch {
    return 'off'; // (nobody pressed anything: the button says what a press of theirs meets)
  }
}

type Host = EventTarget & {
  webkit?: { messageHandlers?: { appearance?: { postMessage?: (said: string) => void } } };
};

/** The Mac app's own word that this window may hear now; no word within `wait` ms is a no. */
export function inFront(host: Host, wait = 2000): Promise<boolean> {
  const app = host.webkit?.messageHandlers?.appearance;
  if (typeof app?.postMessage !== 'function') return Promise.resolve(false);
  return new Promise((resolve) => {
    const end = (yes: boolean) => {
      clearTimeout(timer);
      host.removeEventListener('viventium:command', told);
      resolve(yes);
    };
    const told = (e: Event) => {
      if ((e as CustomEvent<string>).detail === 'hear') end(true);
    };
    const timer = setTimeout(() => end(false), wait);
    host.addEventListener('viventium:command', told);
    app.postMessage?.('hello');
  });
}
