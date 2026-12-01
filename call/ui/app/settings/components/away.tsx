'use client';

import { type Settings } from '../lib/api';
import type { Save } from './choices';
import { Switch } from './glass';

// Calling from away, through Tailscale (settings/service.py away, call/tailnet.py): one switch under calling from the
// phone, then the one step left, as Tailscale on this Mac says it is (the page looks again by itself every few
// seconds: nothing here asks whether a step is done). Light never signs in to Tailscale or changes it: it opens the
// App Store or the Tailscale app, and the person taps there.
type Step = NonNullable<NonNullable<Settings['channels']['phone']['away']>['step']>;

const NEXT: Record<Step, { say: string; tap?: { what: 'get' | 'open'; name: string } }> = {
  app: { say: 'Get Tailscale on this Mac', tap: { what: 'get', name: 'Get Tailscale' } },
  open: {
    say: 'Open Tailscale on this Mac and click Allow',
    tap: { what: 'open', name: 'Open Tailscale' },
  },
  sign_in: {
    say: 'Sign in to Tailscale on this Mac',
    tap: { what: 'open', name: 'Open Tailscale' },
  },
  connect: { say: 'Connect Tailscale on this Mac', tap: { what: 'open', name: 'Open Tailscale' } },
  wait: { say: 'Tailscale is starting…' },
  magicdns: { say: 'Turn on MagicDNS in Tailscale’s DNS settings' },
  opening: { say: 'Getting ready for calls from anywhere…' },
  phone: {
    say: 'On your phone, get Tailscale, sign in with the same account, tap Allow, then open',
  },
  ready: { say: 'On your phone, open' },
};

export function Away({ settings, save }: { settings: Settings; save: Save }) {
  const phone = settings.channels.phone;
  const away = phone.away ?? { on: false };
  if (!phone.on) return null; // (it lives under calling from the phone)
  const next = away.on && away.step ? NEXT[away.step] : null;
  return (
    <>
      <span className="vs-kv">
        <span className="vs-hint">Away from home too, through Tailscale</span>
        <Switch
          label="Call from anywhere"
          on={away.on}
          onChange={(on) =>
            save({ away: on }, (s) => ({
              ...s,
              channels: {
                ...s.channels,
                phone: { ...s.channels.phone, away: { ...s.channels.phone.away, on } },
              },
            }))
          }
        />
      </span>
      {next && (
        <span className="vs-kv" data-step={away.step}>
          <span className="vs-hint">{next.say}</span>
          {next.tap && (
            <button
              type="button"
              className="vs-act"
              onClick={() => save({ away_step: next.tap!.what })}
            >
              {next.tap.name}
            </button>
          )}
          {away.step === 'magicdns' && (
            <a
              className="vs-quiet-btn"
              href="https://login.tailscale.com/admin/dns"
              target="_blank"
              rel="noreferrer"
            >
              Open Tailscale’s DNS settings
            </a>
          )}
          {away.page && <b className="vs-select">{away.page}</b>}
        </span>
      )}
    </>
  );
}
