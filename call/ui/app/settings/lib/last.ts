// What each Settings page last showed, kept in this page's memory only (never on disk: it names your accounts), so
// a page opened again from the toolbar shows its values at once and refreshes them behind. A new window starts
// empty and shows the server's last look, which the page server keeps the same way.
const last = new Map<string, unknown>();

export function recall<T>(page: string): T | null {
  return (last.get(page) as T | undefined) ?? null;
}

export function remember<T>(page: string, value: T | null): T | null {
  if (value) last.set(page, value);
  return value;
}

// A choice on its way to the Mac, or kept since an answer was asked for: that answer is older than the choice.
let going = 0;
let kept = 0;
export function sending(): () => void {
  going += 1;
  return () => {
    going -= 1;
    kept = Date.now();
  };
}
export const chosenSince = (asked: number) => going > 0 || kept >= asked;

// A paired phone's page is made anew more often (iOS puts it away), and its Mac may be asleep. What it is given names no
// account, key or file (app/api/token/settings/view.ts), so the phone keeps the last of it itself and shows it at once,
// before its Mac has answered. A phone that may not open these settings any more keeps nothing.
const HERE = 'viventium.settings';
export function recallHere<T>(): T | null {
  try {
    return JSON.parse(window.localStorage.getItem(HERE) ?? 'null') as T | null;
  } catch {
    return null;
  }
}

export function keepHere(value: unknown) {
  try {
    if (value) window.localStorage.setItem(HERE, JSON.stringify(value));
    else window.localStorage.removeItem(HERE);
  } catch {
    /* (this page then shows what its Mac answers) */
  }
}
