'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { nativeCall, nativePair } from '@/lib/native-call';

// The phone, on the same Wi-Fi as this Mac. Once: trust Viventium's own certificate (so the page and the call are
// private on the local network), then type the code this Mac shows (Settings, Channels, Phone). Paired, the call page works
// from here as it does on the Mac (app/api/token: only the phone address, and only a phone paired this way).
// (mac: this page opened on this Mac itself, which needs no pairing: app/api/token answers who asks)
type Seen = 'looking' | 'mac' | 'unpaired' | 'paired' | 'wrong' | 'away';

const LETTERS = /[^23456789ABCDEFGHJKMNPQRSTVWXYZ]/g; // (the code's own letters: app/api/token/pairing.ts)

// (their Mac out of reach while this page asks: it says so, instead of staying blank)
const WAIT_MS = 8000;

// The shell keeps the scanned link while it retries. Leave its waiting screen up, without showing browser setup.
function unavailable(setSeen: (seen: Seen) => void, fallback: Seen = 'away') {
  const bridge = nativePair();
  if (!bridge) return setSeen(fallback);
  bridge.postMessage('retry');
  setSeen('looking');
}

// The code this phone was let in with. It works once, so the same link opened again is known here, not refused.
const USED = 'viventium.pair.used';

async function spend(code: string) {
  const reply = await fetch('/api/token/pair', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ code }),
    signal: AbortSignal.timeout(WAIT_MS),
  });
  try {
    if (reply.status === 204) localStorage.setItem(USED, code);
  } catch {
    /* (a private page keeps nothing) */
  }
  return reply;
}

function letIn(code: string) {
  try {
    return localStorage.getItem(USED) === code;
  } catch {
    return false;
  }
}

// The app keeps waiting and retries a stalled navigation itself. Only older versions need a fallback link.
function open(setSeen: (seen: Seen) => void) {
  window.location.replace('/');
  if (!nativePair()) setTimeout(() => setSeen('paired'), 3000);
}

// Viventium's root made new since this phone trusted one (app/api/token: a new name for the Mac, a new rule, its years
// run out): its new fingerprint, and the call's door, which this phone reaches only once it trusts the new root.
type Renewal = { fingerprint: string; door: string | null };

export default function PairPage() {
  const [seen, setSeen] = useState<Seen>('looking');
  const [code, setCode] = useState('');
  const [renewal, setRenewal] = useState<Renewal | null>(null);
  // (does this phone trust the new root yet? its browser reaching the call's door says so; then its cookie marks it)
  const check = useCallback(async (now: Renewal) => {
    if (!now.door) return;
    try {
      await fetch(now.door, { mode: 'no-cors', cache: 'no-store' });
    } catch {
      return; // (not yet: the steps stay)
    }
    const reply = await fetch('/api/token/pair', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ trusted: true }),
    }).catch(() => null);
    if (reply?.status === 204) setRenewal(null);
  }, []);
  // (scanned from this Mac's Phone panel: the code came after # in the address; it is taken from the address at once,
  // so reloading never spends a try on a later code. The page fills in the scanned code automatically.)
  const [linked, setLinked] = useState(false);
  const started = useRef(false);
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    const given = new URLSearchParams(window.location.hash.slice(1)).get('code') ?? '';
    const scanned = given.toUpperCase().replace(LETTERS, '').slice(0, 8);
    if (window.location.hash)
      window.history.replaceState(null, '', window.location.pathname + window.location.search);
    if (scanned.length === 8) setCode(scanned);
    fetch('/api/token', { cache: 'no-store', signal: AbortSignal.timeout(WAIT_MS) })
      .then(async (r) => {
        if (r.status >= 500) return unavailable(setSeen);
        const said = r.ok ? await r.json() : {};
        if (said.here === 'mac') return setSeen('mac');
        // Chat access can outlive Settings access. The existing cookie cannot
        // confirm a new scan and a rejected scan must not remove that cookie.
        if (r.ok && scanned.length === 8 && !letIn(scanned)) {
          const reply = await spend(scanned);
          if (reply.status >= 500) return unavailable(setSeen);
          if (reply.status !== 204) return setSeen('wrong');
        }
        if (r.ok && nativeCall()) return open(setSeen);
        if (r.status === 403 && scanned.length === 8) return pair(scanned, true);
        setSeen(r.ok ? 'paired' : r.status === 403 ? 'unpaired' : 'away');
        if (said.renewed) {
          const now = { fingerprint: String(said.fingerprint ?? ''), door: said.door ?? null };
          setRenewal(now);
          await check(now);
        }
      })
      .catch(() => unavailable(setSeen));
  }, [check]);
  const pair = async (typed: string, scanned = false) => {
    try {
      const reply = await spend(typed);
      if (reply.status >= 500) return unavailable(setSeen, 'wrong');
      if (reply.status !== 204) return setSeen('wrong');
      // (in their phone's app the page came over a connection the app trusted: straight to the conversation)
      if (nativeCall()) return open(setSeen);
      setSeen('paired');
      // (scanned in a browser: this phone may not trust Viventium's certificate yet, which the call needs; the page says
      // how first)
      if (scanned) setLinked(true);
      else setTimeout(() => window.location.assign('/'), 900);
    } catch {
      unavailable(setSeen);
    }
  };
  const shown = code.length > 4 ? `${code.slice(0, 4)} ${code.slice(4)}` : code;
  // (nothing shown until the page knows this phone, and while a scanned code pairs: no steps flashed at a phone that
  // needs none)
  if (seen === 'looking') return <main className="min-h-svh" aria-busy="true" />;
  const scanner = nativePair();
  if (scanner && (seen === 'wrong' || seen === 'unpaired'))
    return (
      <main className="mx-auto flex min-h-svh max-w-md flex-col justify-center gap-6 px-6 py-16">
        <h1 className="text-3xl font-semibold tracking-tight">
          {seen === 'wrong' ? 'That code expired or is no longer valid' : 'Pair this iPhone again'}
        </h1>
        <p>Get a new code in Phone settings on your Mac.</p>
        <button
          type="button"
          className="bg-foreground text-background w-fit rounded-full px-6 py-3 font-semibold"
          onClick={() => scanner.postMessage('scan')}
        >
          Scan a new code
        </button>
      </main>
    );
  if (seen === 'mac')
    return (
      <main className="mx-auto flex min-h-svh max-w-md flex-col justify-center gap-8 px-6 py-16">
        <h1 className="text-3xl font-semibold tracking-tight">
          This is your Mac: calls start here
        </h1>
        <section className="flex flex-col gap-4">
          <Link
            href="/"
            className="bg-foreground text-background w-fit rounded-full px-6 py-3 font-semibold"
          >
            Start a call
          </Link>
          <p className="text-muted-foreground text-sm">
            To call from your phone: Settings, Channels, Phone on this Mac.
          </p>
        </section>
      </main>
    );
  return (
    <main className="mx-auto flex min-h-svh max-w-md flex-col justify-center gap-8 px-6 py-16">
      <h1 className="text-3xl font-semibold tracking-tight">Call Viventium AI from this phone</h1>
      {seen === 'paired' ? (
        <section className="flex flex-col gap-4">
          {renewal ? (
            <>
              <p>
                Viventium AI&rsquo;s certificate on your Mac is new. Trust it on this phone once
                more.
              </p>
              <a
                href="/pair/certificate"
                className="bg-foreground/10 w-fit rounded-full px-5 py-2.5 font-medium"
              >
                Get the certificate
              </a>
              <p className="text-muted-foreground text-sm leading-relaxed">
                Then in Settings: General, VPN &amp; Device Management, install it, after checking
                its SHA-256 fingerprint is this one, as your Mac shows it:{' '}
                <span className="font-mono break-all">{renewal.fingerprint}</span>. Then General,
                About, Certificate Trust Settings, turn on Viventium AI. Come back to this page.
              </p>
              <button
                type="button"
                className="bg-foreground/10 w-fit rounded-full px-5 py-2.5 font-medium"
                onClick={() => check(renewal)}
              >
                Check again
              </button>
            </>
          ) : linked ? (
            <>
              <p>This phone is paired.</p>
              <p className="text-muted-foreground text-sm leading-relaxed">
                If this phone has not trusted Viventium AI yet, do it once before your first call:
              </p>
              <a
                href="/pair/certificate"
                className="bg-foreground/10 w-fit rounded-full px-5 py-2.5 font-medium"
              >
                Get the certificate
              </a>
              <p className="text-muted-foreground text-sm leading-relaxed">
                Then in Settings: General, VPN &amp; Device Management, install it, after checking
                its SHA-256 fingerprint is the one your Mac shows (Settings, Channels, Phone,
                Advanced). Then General, About, Certificate Trust Settings, turn on Viventium AI.
              </p>
            </>
          ) : (
            <p className="text-muted-foreground">This phone is paired.</p>
          )}
          <Link
            href="/"
            className="bg-foreground text-background w-fit rounded-full px-6 py-3 font-semibold"
          >
            Start a call
          </Link>
        </section>
      ) : (
        <>
          <section className="flex flex-col gap-3" aria-labelledby="trust">
            <h2 id="trust" className="text-lg font-semibold">
              1. Trust Viventium AI on this phone, once
            </h2>
            <a
              href="/pair/certificate"
              className="bg-foreground/10 w-fit rounded-full px-5 py-2.5 font-medium"
            >
              Get the certificate
            </a>
            <p className="text-muted-foreground text-sm leading-relaxed">
              Then in Settings: General, VPN &amp; Device Management, install it, after checking its
              SHA-256 fingerprint is the one your Mac shows (Settings, Channels, Phone, Advanced).
              Then General, About, Certificate Trust Settings, turn on Viventium AI. Come back and
              reload this page.
            </p>
          </section>
          <section className="flex flex-col gap-3" aria-labelledby="code">
            <h2 id="code" className="text-lg font-semibold">
              2. Type the code your Mac shows
            </h2>
            <p className="text-muted-foreground text-sm">
              On your Mac: Settings, Channels, Phone. Or scan the code there with this phone&rsquo;s
              camera.
            </p>
            <form
              className="flex gap-2"
              onSubmit={(e) => {
                e.preventDefault();
                if (code.length === 8) pair(code);
              }}
            >
              <input
                aria-label="The code your Mac shows"
                inputMode="text"
                autoCapitalize="characters"
                autoComplete="one-time-code"
                spellCheck={false}
                className="bg-foreground/5 w-44 rounded-full px-5 py-3 font-mono text-lg tracking-widest"
                value={shown}
                onChange={(e) => {
                  setCode(e.target.value.toUpperCase().replace(LETTERS, '').slice(0, 8));
                  if (seen === 'wrong') setSeen('unpaired');
                }}
              />
              <button
                type="submit"
                disabled={code.length !== 8}
                className="bg-foreground text-background rounded-full px-6 py-3 font-semibold disabled:opacity-40"
              >
                Pair
              </button>
            </form>
            <p role="status" aria-live="polite" className="text-sm">
              {seen === 'wrong' && 'That code did not work. Ask your Mac for a new one.'}
              {seen === 'away' &&
                'Viventium AI could not be reached. Is your Mac on the same Wi-Fi?'}
            </p>
          </section>
        </>
      )}
    </main>
  );
}
