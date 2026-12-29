'use client';

// Mute playback on this device while keeping the microphone and transcript active.
// Only the paired iPhone carries this choice across its home and away pages.
import { useSyncExternalStore } from 'react';
import { nativePair } from '@/lib/native-call';

let off = typeof window !== 'undefined' && !!nativePair() && window.vivChatMuted === true;
const listeners = new Set<() => void>();

function apply(value: boolean): void {
  off = value;
  for (const listener of listeners) listener();
}

// An early press on the phone already saved this choice. Do not echo it
// back across the bridge, where it could land after a newer choice.
if (typeof window !== 'undefined' && nativePair()) window.vivSetChatMuted = apply;

export function setSpeakerOff(value: boolean): void {
  apply(value);
  nativePair()?.postMessage(value ? 'muteChat' : 'unmuteChat');
}

export function useSpeakerOff(): boolean {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    () => off,
    () => false
  );
}
