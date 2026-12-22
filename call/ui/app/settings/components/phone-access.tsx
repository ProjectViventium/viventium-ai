'use client';

import { type ReactNode, useCallback, useEffect, useRef, useState } from 'react';
import { Mark } from '@/components/app/mark';
import type { Settings } from '../lib/api';
import { healthy } from '../lib/connection';
import { Pane } from './glass';
import './phone-access.css';

type Grant = { code: string; approved: boolean };
type Approval = {
  status: 'new' | 'pending' | 'approved' | 'pair';
  code?: string;
  requests?: Grant[];
};
type Action = { request: true } | { approve: string } | { revoke: string };

// Access checks are small and do not read the settings. No background polling,
// overlapping checks, or old poll winning over an explicit decision.
function useAccess(mac: boolean) {
  const [result, set] = useState<Approval>();
  const [saving, busy] = useState(false);
  const [offline, failed] = useState(false);
  const inFlight = useRef<AbortController | null>(null);
  const refresh = useCallback(
    async (action?: Action) => {
      if (inFlight.current && !action) return;
      inFlight.current?.abort();
      const next = new AbortController();
      inFlight.current = next;
      if (action) busy(true);
      const timer = setTimeout(() => next.abort(), 8000);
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
        if (!mac && r.status === 403 && inFlight.current === next) {
          set({ status: 'pair' });
          failed(false);
          return;
        }
        if (!r.ok) throw new Error();
        const value = await r.json();
        if (inFlight.current !== next) return;
        set(value);
        failed(false);
      } catch {
        if (inFlight.current !== next) return;
        failed(true);
        if (!mac) set(undefined);
      } finally {
        clearTimeout(timer);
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
      if (!document.hidden) void refresh();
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

export function PhoneAccess({ children }: { children: ReactNode }) {
  const { result, saving, offline, refresh } = useAccess(false);
  if (result?.status === 'approved') return children;
  return (
    <main className="vs-col vs-access" aria-live="polite">
      <Mark featured size={38} />
      {offline ? (
        <>
          <h2>Mac unavailable</h2>
          <p>Check the connection to your paired Mac.</p>
          <button type="button" onClick={() => refresh()}>
            Try again
          </button>
        </>
      ) : result?.status === 'pair' ? (
        <>
          <h2>Pair with your Mac again</h2>
          <p>Open Phone in Viventium Settings on your Mac and scan the new code.</p>
        </>
      ) : !result ? (
        <p>Checking access…</p>
      ) : result.status === 'pending' ? (
        <>
          <h2>Allow on your Mac</h2>
          <p>
            Open Viventium Settings on your Mac. Under iPhone access, match this code and select
            Allow settings.
          </p>
          <strong>{result.code}</strong>
          <p className="vs-hint">
            This page opens automatically after approval. The request lasts five minutes.
          </p>
        </>
      ) : (
        <>
          <h2>Paired Mac</h2>
          <p>Choose how Viventium thinks, sounds and responds across your devices.</p>
          <button type="button" disabled={saving} onClick={() => refresh({ request: true })}>
            Request access
          </button>
          <p className="vs-hint">
            Approve once on your Mac. You can remove access there at any time.
          </p>
        </>
      )}
    </main>
  );
}

export function PhoneAccessManager() {
  const { result, offline, saving, refresh } = useAccess(true);
  const list = result?.requests;
  if (!list?.length) return null;
  return (
    <Pane id="iphone-access" title="iPhone access">
      <p className="vs-hint">
        {list.every((entry) => entry.approved)
          ? 'A phone that scanned this Mac’s code can change'
          : 'Only allow a request if its code matches your iPhone. This lets the phone change'}{' '}
        voice, models, providers, media and personality. Provider charges may apply.
      </p>
      {list.map(({ code, approved }) => (
        <div className="vs-grant" key={code}>
          <strong>{code}</strong>
          {approved ? (
            <span>Allowed</span>
          ) : (
            <button disabled={saving} type="button" onClick={() => refresh({ approve: code })}>
              Allow settings
            </button>
          )}
          <button disabled={saving} type="button" onClick={() => refresh({ revoke: code })}>
            {approved ? 'Remove access' : 'Dismiss'}
          </button>
        </div>
      ))}
      {offline && <p role="alert">Couldn’t confirm access. Checking again…</p>}
    </Pane>
  );
}

export function PhoneChannels({ settings: s }: { settings: Settings }) {
  return (
    <Pane title="Channels">
      <p className="vs-hint">
        iPhone connected · Web {s.channels.web.on ? 'on' : 'off'} · Telegram{' '}
        {s.channels.telegram.connected ? 'connected' : s.channels.telegram.on ? 'on' : 'off'}
      </p>
      <p className="vs-hint">Manage connections and paired devices on your Mac.</p>
    </Pane>
  );
}

export function PhoneSystem({ settings: s }: { settings: Settings }) {
  return (
    <Pane title="System" id="accounts">
      <p className="vs-h3">Accounts</p>
      <div className="vs-account-status">
        {s.accounts.map((a) => (
          <div key={a.id}>
            <span>{a.product || a.name}</span>
            <span>
              {[a.key, a.mind, a.plan].some((line) => line?.on && line.use && !healthy(line.state))
                ? 'Check on Mac'
                : [a.key, a.mind, a.plan].some((line) => line?.on && line.use)
                  ? 'Enabled'
                  : [a.key, a.mind, a.plan].some((line) => line?.on)
                    ? 'Off'
                    : 'Not connected'}
            </span>
          </div>
        ))}
      </div>
      <p className="vs-hint">
        Opens at login · {s.system.login ? 'On' : 'Off'}
        <br />
        Menu bar · {s.system.menubar ? 'On' : 'Off'}
      </p>
      <p className="vs-hint">
        Manage sign-ins, keys, files, installs and system preferences on your Mac.
      </p>
    </Pane>
  );
}
