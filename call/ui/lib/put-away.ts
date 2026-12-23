import { useSyncExternalStore } from 'react';

// The person closed the Mac app's window: its page stays in the hidden window for half an hour, so opening her again is there at
// once, in the same conversation (tools/menubar/main.swift windowShouldClose). Meanwhile this page hears nothing and plays nothing,
// and holds no conversation: she waits in the room as she does for a phone that dropped off (call/agent.py seen).
let away = false;
const told = new Set<() => void>();

export function putAway(now: boolean): void {
  if (now === away) return;
  away = now;
  told.forEach((tell) => tell());
}

const follow = (tell: () => void) => {
  told.add(tell);
  return () => {
    told.delete(tell);
  };
};

export const useAway = () =>
  useSyncExternalStore(
    follow,
    () => away,
    () => false
  );
