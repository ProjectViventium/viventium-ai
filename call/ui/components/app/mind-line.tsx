'use client';

import { createContext, useContext, useEffect, useState } from 'react';
import Link from 'next/link';
import './mind-line.css';

// The last start's verdict on her mind (app/api/token: mind.ts), looked at when the page opens, every half minute and
// when the page is back in view: her mind answering, or a later start that hears her, takes the line away by itself.
const LOOK_AGAIN_MS = 30_000;

/** Her ears cannot start here: only then is there nothing to wait for. Anything else said about them passes by itself. */
export const NO_HEARING = 'Local speech could not start. You can still type.';
export const Hearing = createContext('');
export function useHearing() {
  return useContext(Hearing);
}

interface CallStatus {
  down: boolean;
  phone: boolean;
  backup: boolean;
  hearing: string;
}

export function useCallStatus(connection: string) {
  const [seen, setSeen] = useState<CallStatus>({
    down: false,
    phone: false,
    backup: false,
    hearing: 'Checking microphone availability…',
  });
  useEffect(() => {
    let stopped = false;
    let timer: number;
    let current: AbortController | undefined;
    const look = async () => {
      window.clearTimeout(timer);
      current?.abort();
      const request = new AbortController();
      current = request;
      const timeout = window.setTimeout(() => request.abort(), 5000);
      let next = 2000;
      try {
        const reply = await fetch('/api/token', { cache: 'no-store', signal: request.signal });
        if (!reply.ok) {
          if (reply.status === 403) next = LOOK_AGAIN_MS;
          return;
        }
        const said = await reply.json();
        if (stopped || current !== request || typeof said?.ready !== 'boolean') return;
        const hearing =
          said.hearing === 'failed'
            ? NO_HEARING
            : said.hearing === 'preparing'
              ? 'Getting local speech ready. You can type now.'
              : '';
        setSeen({
          down: said.mind === 'down',
          phone: said.here === 'phone',
          backup: said.backup === true,
          hearing,
        });
        next = hearing ? 1000 : LOOK_AGAIN_MS;
      } catch {
        // Keep the last confirmed state until the page can check again.
      } finally {
        window.clearTimeout(timeout);
        if (!stopped && current === request) timer = window.setTimeout(back, next);
      }
    };
    const back = () => {
      if (document.visibilityState === 'visible') void look();
    };
    void look();
    document.addEventListener('visibilitychange', back);
    window.addEventListener('online', back);
    return () => {
      stopped = true;
      current?.abort();
      window.clearTimeout(timer);
      document.removeEventListener('visibilitychange', back);
      window.removeEventListener('online', back);
    };
  }, [connection]);
  return seen;
}

// The start found her mind cannot answer until something is changed (a clean Mac: the page said nothing of it
// until something was typed): one plain line at the top, its advice a link to Settings at Brain, where another is
// chosen; on a paired phone, where Settings does not open, the same advice for the Mac. Nothing more.
export function MindLine({ down, phone, backup }: CallStatus) {
  if (!down && !backup) return null;
  // (on the page's own ground, as the bar below is: a message scrolled under it never shows through its words; above her
  // presence, and clear of the header's corners)
  return (
    <div className="pointer-events-none relative z-10 flex justify-center px-4 pt-2">
      <p
        role={down ? 'alert' : 'status'}
        data-mind-down={down || undefined}
        className="text-muted-foreground bg-background max-w-md rounded-xl px-3 py-1 text-center text-xs leading-4 md:text-sm md:leading-5"
      >
        {!down ? (
          // (fallbacks are named when they take over: this phone came by the home Wi-Fi's address, not Tailscale)
          'Using your home Wi-Fi address, not Tailscale.'
        ) : (
          <>Viventium AI&apos;s mind is not answering. </>
        )}
        {!down ? null : phone ? (
          'On your Mac, choose another Conscious mind in Settings, Brain.'
        ) : (
          <Link
            href="/settings#brain"
            className="text-foreground pointer-events-auto underline-offset-4 hover:underline"
          >
            Choose another Conscious mind in Settings, Brain.
          </Link>
        )}
      </p>
    </div>
  );
}
