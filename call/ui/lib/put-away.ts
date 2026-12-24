import { useSyncExternalStore } from 'react';

// The person closed the Mac app's window: its page stays in the hidden window, so opening her again is there at once
// (tools/menubar/main.swift windowShouldClose). Meanwhile this page hears nothing and plays nothing, and holds no conversation:
// she waits in the room for half an hour, as she does for a phone that dropped off (call/agent.py seen, app.tsx AWAY_MS).
// (window.vivAway: made ready behind a window nobody has opened yet, main.swift prepare: it is away from its first line on)
let away =
  typeof window !== 'undefined' && (window as Window & { vivAway?: boolean }).vivAway === true;
const told = new Set<() => void>();

function putAway(now: boolean): void {
  if (now === away) return;
  away = now;
  told.forEach((tell) => tell());
}

// (listened for from here, not from a component: the window may be opened before the first one is drawn)
if (typeof window !== 'undefined')
  window.addEventListener('viventium:command', (event) => {
    const name = (event as CustomEvent<unknown>).detail;
    if (name === 'away' || name === 'here') putAway(name === 'away');
  });

const follow = (tell: () => void) => {
  told.add(tell);
  return () => {
    told.delete(tell);
  };
};

/** Whether it is put away at this moment, for what is not drawn (components/app/live.ts). */
export const isAway = () => away;

export const useAway = () => useSyncExternalStore(follow, isAway, () => false);
