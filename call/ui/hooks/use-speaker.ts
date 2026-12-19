'use client';

// Mute playback on this device while keeping the microphone and transcript active.
// Only the paired iPhone carries this choice across its home and away pages.
import { useSyncExternalStore } from 'react';
import { nativePair } from '@/lib/native-call';

let off = typeof window !== 'undefined' && !!nativePair() && window.vivChatMuted === true;
const listeners = new Set<() => void>();

export function setSpeakerOff(value: boolean): void {
  off = value;
  nativePair()?.postMessage(value ? 'muteChat' : 'unmuteChat');
  for (const listener of listeners) listener();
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
