import { nativePair } from '@/lib/native-call';
import { macWindow } from '@/lib/start-call';

// Her room, for the app's own window to come back to: the pass its page was last given. On a phone and on a Mac it can end
// without a goodbye (iOS throws a sleeping page away, an update puts the new app in), and its next page is then the same one
// in the same room.
// Two copies of the Mac's app can run for a while, each with a window of its own (window.vivBeside, told to the second one's:
// tools/menubar/main.swift show). What is kept is the first one's, which may be in use: the second neither takes it, nor
// writes over it, nor clears it. Left as the only one (viv-alone: main.swift aloneNow), it keeps its own from there on.
const KEY = 'viv.pass';
const appWindow = () => !window.vivBeside && (!!nativePair() || macWindow());

export function keptPass(): string {
  try {
    return (appWindow() && window.localStorage.getItem(KEY)) || '';
  } catch {
    return '';
  }
}

export function keepPass(pass: string): void {
  try {
    if (!appWindow()) return;
    if (pass) window.localStorage.setItem(KEY, pass);
    else window.localStorage.removeItem(KEY);
  } catch {
    // (only this page's own return then)
  }
}

/** The other copy went and this window is the only one: `pass`, the room this page is in, is kept in the place of that copy's. A
 * page that is in none yet comes into that one. */
export function keptAlone(pass: () => string): () => void {
  const alone = () => {
    if (pass()) keepPass(pass());
  };
  window.addEventListener('viv-alone', alone);
  return () => window.removeEventListener('viv-alone', alone);
}
