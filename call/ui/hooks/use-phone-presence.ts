'use client';

import { useEffect, useRef } from 'react';
import { nativePair } from '@/lib/native-call';

// Presentation only. The app owns its microphone and call, including when the web process sleeps.
// No track, text, credentials, command or second audio player crosses this boundary.
type Meter = {
  top: number;
  height: number;
  live: boolean;
  mode: string;
  input: number;
  output: number;
};

declare global {
  interface Window {
    vivPresent?: (meter: Meter | null) => boolean;
  }
}

export function usePhonePresence(invalidate: () => void) {
  const latest = useRef<Meter | null>(null);
  useEffect(() => {
    if (!nativePair()) return;
    const root = document.documentElement;
    const restoreChat = () => {
      root.removeAttribute('data-viv-call');
      root.style.removeProperty('--call-top');
      root.style.removeProperty('--call-height');
    };
    const clear = () => {
      latest.current = null;
      restoreChat();
      invalidate();
    };
    window.vivPresent = (meter) => {
      if (!meter) {
        clear();
        return false;
      }
      const old = latest.current;
      // Zero height means a native call alongside text chat. Only the
      // presentation changes. Keep live levels without moving the keyboard.
      if (meter.height === 0) {
        if (old?.height) restoreChat();
      } else if (old?.height !== meter.height || old?.top !== meter.top) {
        if (!old?.height && document.activeElement instanceof HTMLElement)
          document.activeElement.blur();
        root.style.setProperty('--call-top', meter.top + 'px');
        root.style.setProperty('--call-height', meter.height + 'px');
        root.setAttribute('data-viv-call', '');
      }
      latest.current = meter;
      invalidate();
      return !!document.querySelector('.vx-soul canvas[data-body][data-activity]');
    };
    return () => {
      delete window.vivPresent;
      clear();
    };
  }, [invalidate]);
  return latest;
}
