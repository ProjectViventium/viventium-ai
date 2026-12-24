'use client';

import { type ReactNode, useCallback, useEffect, useRef, useState } from 'react';
import { Mark } from '@/components/app/mark';
import { type Settings, unpaired } from '../lib/api';
import { healthy } from '../lib/connection';
import { keepHere } from '../lib/last';
import { Disc, Pane, Row } from './glass';
import './phone-access.css';

type Approval = { status?: 'approved' | 'pair'; phones?: { code: string }[] };
type Action = { remove: string };

// Access checks are small and do not read the settings. No background polling,
// overlapping checks, or old poll winning over an explicit decision.
function useAccess(mac: boolean) {
  const [result, set] = useState<Approval>();
  const [saving, busy] = useState(false);
  const [offline, failed] = useState(false);
  const missed = useRef(0);
  const heard = useRef(false); // (it has answered since this page was last looked at)
  const inFlight = useRef<AbortController | null>(null);
  const refresh = useCallback(
    async (action?: Action) => {
      if (inFlight.current && !action) return;
      inFlight.current?.abort();
      const next = new AbortController();
      inFlight.current = next;
      if (action) busy(true);
      const timer = setTimeout(() => next.abort(), 8000);
      // (on a phone the settings stand at once: that nothing of them can be pressed yet is told sooner than it is given up,
      // until the first answer: a Mac that is only slow is there)
      const slow =
        mac || heard.current
          ? undefined
          : setTimeout(() => inFlight.current === next && failed(true), 2500);
      try {
        const r = await fetch('/api/token/settings?access=1', {
          cache: 'no-store',
          signal: next.signal,
          ...(action
            ? {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(action),
              }
            : {}),
        });
        if (!mac && unpaired(r) && inFlight.current === next) {
          missed.current = 0;
          set({ status: 'pair' });
          failed(false);
          return;
        }
        if (!r.ok) throw new Error();
        const value = await r.json();
        if (inFlight.current !== next) return;
        missed.current = 0;
        heard.current = true;
        set(value);
        failed(false);
      } catch {
        if (inFlight.current !== next) return;
        missed.current += 1;
        // (one lost answer on a phone's way is nothing; one waited for in vain, or two in a row, are told)
        if (mac || next.signal.aborted || missed.current > 1) failed(true);
        if (!mac) set(undefined);
      } finally {
        clearTimeout(timer);
        clearTimeout(slow);
        if (inFlight.current === next) {
          inFlight.current = null;
          busy(false);
        }
      }
    },
    [mac]
  );
  useEffect(() => {
    const check = () => {
      if (!document.hidden) return void refresh();
      if (mac) return;
      heard.current = false;
      inFlight.current?.abort(); // (a phone asleep in between is not a Mac that stays silent)
      inFlight.current = null;
    };
    check();
    const timer = setInterval(check, mac ? 4000 : 2000);
    document.addEventListener('visibilitychange', check);
    return () => {
      clearInterval(timer);
      document.removeEventListener('visibilitychange', check);
      inFlight.current?.abort();
      inFlight.current = null;
    };
  }, [refresh, mac]);
  return { result, saving, offline, refresh };
}

// The settings stand at once: the Mac itself refuses every reading and every change of a phone it has not approved
// (app/api/token/settings), so nothing waits here for that answer. Only a phone that is told to pair again leaves them;
// a Mac that does not answer is told above them.
export function PhoneAccess({ children }: { children: (offline: boolean) => ReactNode }) {
  const { result, offline } = useAccess(false);
  const again = result?.status === 'pair';
  useEffect(() => {
    if (again) keepHere(null);
  }, [again]);
  if (!again) return children(offline);
  return (
    <main className="vs-col vs-access" aria-live="polite">
      <Mark featured size={38} />
      <h2>Pair with your Mac again</h2>
      <p>In Viventium AI on your Mac, open Settings, then Phone, and scan the code.</p>
    </main>
  );
}

// Inside the Phone tile, once a person has opened it: each phone that also opens these settings, and its Remove.
export function PhoneRows() {
  const { result, offline, saving, refresh } = useAccess(true);
  const list = result?.phones ?? [];
  return (
    <>
      {list.map(({ code }, i) => (
        <Row
          key={code}
          name={list.length > 1 ? `Settings from phone ${i + 1}` : 'Settings from your phone'}
        >
          <button
            type="button"
            className="vs-act"
            data-quiet="true"
            disabled={saving}
            onClick={() => refresh({ remove: code })}
          >
            Remove
          </button>
        </Row>
      ))}
      {offline && (
        <p className="vs-warn" role="alert">
          Viventium AI could not be reached.
        </p>
      )}
    </>
  );
}

export function PhoneSystem({ settings: s }: { settings: Settings }) {
  return (
    <Pane title="Accounts" id="accounts">
      <div className="vs-account-status">
        {s.accounts.map((a) => (
          <div key={a.id}>
            <Disc mark={a.mark} />
            <span>{a.product || a.name}</span>
            <span>
              {[a.key, a.mind, a.plan].some((line) => line?.on && line.use && !healthy(line.state))
                ? 'Check on Mac'
                : [a.key, a.mind, a.plan].some((line) => line?.on && line.use)
                  ? 'Connected'
                  : [a.key, a.mind, a.plan].some((line) => line?.on)
                    ? 'Off'
                    : 'Not connected'}
            </span>
          </div>
        ))}
      </div>
    </Pane>
  );
}
