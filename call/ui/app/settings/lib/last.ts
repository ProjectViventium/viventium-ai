// What each Settings page last showed, kept in this page's memory only (never on disk: it names your accounts), so
// a page opened again from the toolbar shows its values at once and refreshes them behind. A new window starts
// empty and shows the server's last look, which the page server keeps the same way.
const last = new Map<string, unknown>();
let closed = false; // (this phone was turned off: nothing is kept here until its Mac answers it again)

export function recall<T>(page: string): T | null {
  return (last.get(page) as T | undefined) ?? null;
}

export function remember<T>(page: string, value: T | null): T | null {
  if (value && !closed) last.set(page, value);
  return value;
}

// When the Mac last told a page. A paired phone whose Mac does not answer draws no words of theirs older than a minute:
// they may have asked to forget them since (lib/kept.ts).
export const OLD = 60_000;
const told = new Map<string, number>();
export const toldAt = (page: string) => told.get(page) ?? 0;
export const tell = (page: string) => {
  closed = false;
  told.set(page, Date.now());
};

// Words that were not saved (prompts/page.tsx) outlast a reload too, and a phone that drops its page: this window keeps
// them, with the reason, until they are let go. Nothing else of a page is kept there.
const UNSAVED = 'viventium.unsaved:';
export function recallUnsaved<T>(name: string): T | null {
  try {
    return recall(name) ?? JSON.parse(window.sessionStorage.getItem(UNSAVED + name) ?? 'null');
  } catch {
    return null;
  }
}

export function keepUnsaved(name: string, value: unknown) {
  if (closed) return;
  last.set(name, value);
  try {
    window.sessionStorage.setItem(UNSAVED + name, JSON.stringify(value));
  } catch {
    /* (this page's memory has them) */
  }
}

// (what they just asked to forget is not drawn once more by a page that had it)
export function letGo(page: string) {
  last.delete(page);
  try {
    window.sessionStorage.removeItem(UNSAVED + page);
  } catch {
    /* (nothing was kept there) */
  }
}

// A choice on its way to the Mac, or kept since an answer was asked for: that answer is older than the choice.
let going = 0;
let kept = 0;
// A paired phone may replace this page on a route change. Share completion only, never the edits.
declare global {
  interface Window {
    vivSettingsSaved?: Promise<void>;
  }
}
let finish: (() => void) | undefined;
export function sending(): () => void {
  if (!going && typeof window !== 'undefined') {
    window.vivSettingsSaved = new Promise<void>((resolve) => {
      finish = resolve;
    });
  }
  going += 1;
  return () => {
    going -= 1;
    kept = Date.now();
    if (!going && finish) {
      finish();
      finish = undefined;
      delete window.vivSettingsSaved;
    }
  };
}
export const chosenSince = (asked: number) => going > 0 || kept >= asked;

// Words typed on a phone whose box was left while its Mac was away: sent as it is back (components/typed.ts, on-phone.tsx).
let owed: (() => void)[] = [];
export const owe = (send: () => void) => void owed.push(send);
export function settle() {
  const all = owed;
  owed = [];
  for (const send of all) send();
}

// A paired phone's page is made anew more often (iOS puts it away), and its Mac may be asleep. What it is given names no
// address, key or file (app/api/token/settings/view.ts), so the phone keeps the last of it itself and shows it at once,
// before its Mac has answered; what the pages of their own show (reminders, memories) stays in this page's memory only.
// A phone that may not open these settings any more keeps nothing of either.
const HERE = 'viventium.settings';
export function recallHere<T>(): T | null {
  try {
    return JSON.parse(window.localStorage.getItem(HERE) ?? 'null') as T | null;
  } catch {
    return null;
  }
}

export function keepHere(value: unknown) {
  closed = !value;
  if (!value) last.clear();
  try {
    if (value) window.localStorage.setItem(HERE, JSON.stringify(value));
    else {
      window.localStorage.removeItem(HERE);
      window.localStorage.removeItem('viventium.palette');
      window.sessionStorage.clear();
    }
  } catch {
    /* (this page then shows what its Mac answers) */
  }
}
