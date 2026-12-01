'use client';

import { useEffect, useState } from 'react';
import { type Settings, save as apply } from '../lib/api';
import { Away } from './away';
import type { Save } from './choices';
import { Advanced, Disc, Expand, Pane, Row, Switch } from './glass';

// Where you reach Viventium: four tiles (Telegram, Web, Phone, and + to add one), each opening in place. What most people
// need is in view; the rest (ids, addresses, the certificate) is behind Advanced. Nothing here is a secret: a bot's
// token lives in the Keychain and never comes to the page.

type Pairing = { code: string; until: number };

// A pairing code from this Mac's page (app/api/token/pair: this computer only; five minutes, a few tries; each new one
// voids the last), asked only when a person opens Phone or connects it, never by a poll.
async function newPairing(): Promise<{ pairing?: Pairing; why?: string; off?: boolean }> {
  try {
    const reply = await fetch('/api/token/pair', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: '{}',
    });
    if (reply.ok) return { pairing: await reply.json() };
    return { why: await reply.text(), off: reply.status === 409 };
  } catch {
    return { why: 'Viventium could not be reached.' };
  }
}

// A rounded square as a path (for the finder patterns, so the code looks drawn, and still reads as a QR code)
const rounded = (x: number, y: number, s: number, r: number) =>
  `M${x + r} ${y}h${s - 2 * r}a${r} ${r} 0 0 1 ${r} ${r}v${s - 2 * r}a${r} ${r} 0 0 1 ${-r} ${r}h${2 * r - s}a${r} ${r} 0 0 1 ${-r} ${-r}v${2 * r - s}a${r} ${r} 0 0 1 ${r} ${-r}Z`;

// The code his phone's camera reads: this Mac's phone address (settings/service.py phone: it already ends in /pair) with
// the pairing code after # (never sent to a server by the phone's browser; /pair reads it there and pairs at once). Dark
// on a light plate in both themes: cameras read that way round best.
function PhoneCode({
  page,
  pairing,
  why,
  renew,
}: {
  page: string;
  pairing: Pairing | null;
  why: string;
  renew?: () => void; // (none while this Mac has no network a phone could reach: a new code could not be used)
}) {
  const [grid, setGrid] = useState<boolean[][] | null>(null);
  const [now, setNow] = useState(() => Date.now());
  const link = pairing ? `${page}#code=${pairing.code}` : '';
  useEffect(() => {
    if (!link) return setGrid(null);
    let live = true;
    import('../lib/qr').then(({ qr }) => live && setGrid(qr(link))); // (loaded only now: not on the first screen)
    return () => {
      live = false;
    };
  }, [link]);
  useEffect(() => {
    if (!pairing) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [pairing]);
  const left = pairing ? Math.max(0, Math.round((pairing.until - now) / 1000)) : 0;
  const spent = !!pairing && left === 0;
  const n = grid?.length ?? 0;
  const finder = (r: number, c: number) =>
    (r < 7 && c < 7) || (r < 7 && c >= n - 7) || (r >= n - 7 && c < 7);
  let modules = '';
  grid?.forEach((row, r) =>
    row.forEach((dark, c) => {
      if (dark && !finder(r, c)) modules += `M${c} ${r}h1v1h-1Z`;
    })
  );
  const finders = [
    [0, 0],
    [n - 7, 0],
    [0, n - 7],
  ]
    .map(
      ([x, y]) =>
        rounded(x, y, 7, 1.5) + rounded(x + 1, y + 1, 5, 0.9) + rounded(x + 2, y + 2, 3, 0.7)
    )
    .join('');
  return (
    <div className="vs-qr" data-spent={spent || undefined}>
      <div className="vs-qr-plate">
        {grid ? (
          <svg
            viewBox={`0 0 ${n} ${n}`}
            role="img"
            aria-label="A code to scan with your phone's camera"
            className="vs-qr-code"
          >
            <path d={finders} fillRule="evenodd" />
            <path d={modules} shapeRendering="crispEdges" />
          </svg>
        ) : (
          <span className="vs-qr-wait" aria-hidden="true" />
        )}
        {renew && (spent || (!pairing && why)) && (
          <button type="button" className="vs-act vs-qr-again" onClick={renew}>
            New code
          </button>
        )}
      </div>
      {pairing && !spent ? (
        <span className="vs-qr-under">
          <span className="vs-hint">Or type</span>
          <b className="vs-code" aria-label={`The code: ${pairing.code.split('').join(' ')}`}>
            {pairing.code.slice(0, 4)} {pairing.code.slice(4)}
          </b>
          <span className="vs-hint">
            {Math.floor(left / 60)}:{String(left % 60).padStart(2, '0')}
          </span>
        </span>
      ) : (
        <span className="vs-qr-under vs-hint" role="status">
          {spent ? 'This code has run out.' : why || 'Making a code…'}
        </span>
      )}
    </div>
  );
}

// The app, said as what it is: coming, and not here yet. Until then the phone's browser is the way in.
function AppSoon() {
  return (
    <div className="vs-soon" aria-label="Viventium app, coming soon">
      <span className="vs-soon-icon" aria-hidden="true">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src="/marks/viventium-v.svg" alt="" />
      </span>
      <span className="vs-kv">
        <span className="vs-name">Viventium app</span>
        <span className="vs-hint">Until then, calls open in your phone&rsquo;s browser.</span>
      </span>
      <span className="vs-soon-tag">Coming soon</span>
    </div>
  );
}

function TelegramToken({ save }: { save: Save }) {
  const [value, setValue] = useState('');
  const [busy, setBusy] = useState(false);
  const keep = async (token: string) => {
    if (busy || !token.trim()) return;
    setValue('');
    setBusy(true);
    try {
      await save({ telegram_token: token.trim() });
    } finally {
      setBusy(false);
    }
  };
  return (
    <form
      className="vs-keyform"
      onSubmit={(e) => {
        e.preventDefault();
        keep(value);
      }}
    >
      <input
        className="vs-input"
        type="password"
        autoComplete="off"
        aria-label="Telegram bot token"
        placeholder="Paste bot token from BotFather"
        value={value}
        disabled={busy}
        onChange={(e) => setValue(e.target.value)}
        onPaste={(e) => {
          e.preventDefault();
          keep(e.clipboardData.getData('text'));
        }}
      />
      <button type="submit" className="vs-act" disabled={busy || !value.trim()}>
        {busy ? 'Connecting…' : 'Connect bot'}
      </button>
    </form>
  );
}

// This chat paired to her bot, in one press: a five-minute link to press Start in.
function TelegramPairing({ paired }: { paired: boolean }) {
  const [link, setLink] = useState('');
  const [why, setWhy] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (paired) setLink('');
    if (!link) return;
    const timer = setTimeout(() => setLink(''), 300_000);
    return () => clearTimeout(timer);
  }, [paired, link]);
  const begin = async () => {
    setBusy(true);
    setWhy('');
    try {
      const reply = await apply({ telegram_approvals: true });
      setLink(reply.telegram_approval_link || '');
      setWhy(reply.ok ? '' : reply.why || 'Telegram could not be reached.');
    } catch {
      setWhy('Viventium could not be reached.');
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      {link ? (
        <a className="vs-act" href={link} target="_blank" rel="noreferrer">
          Open your bot and press Start within five minutes
        </a>
      ) : (
        <button type="button" className="vs-act" onClick={begin} disabled={busy}>
          Pair this chat
        </button>
      )}
      {why && <span className="vs-warn">{why}</span>}
    </>
  );
}

// A button that does one thing behind the scenes and says so while it does.
function Quiet({
  label,
  busyLabel,
  run,
}: {
  label: string;
  busyLabel: string;
  run: () => unknown;
}) {
  const [busy, setBusy] = useState(false);
  return (
    <button
      type="button"
      className="vs-act"
      data-quiet="true"
      disabled={busy}
      onClick={async () => {
        setBusy(true);
        try {
          await run();
        } finally {
          setBusy(false);
        }
      }}
    >
      {busy ? busyLabel : label}
    </button>
  );
}

type Id = 'telegram' | 'web' | 'phone' | 'add';

export function Channels({ settings, save }: { settings: Settings; save: Save }) {
  const [open, setOpen] = useState<Id | ''>('');
  const [forgot, setForgot] = useState(false); // (every paired phone unpaired just now: at once, no restart)
  const [pairing, setPairing] = useState<Pairing | null>(null);
  const [pairWhy, setPairWhy] = useState('');
  const [wanted, setWanted] = useState(false); // (Connect pressed: the code comes as soon as the phone's doors are open)
  const tg = settings.channels.telegram;
  const web = settings.channels.web;
  const phone = settings.channels.phone;
  const settled = settings.applying.state === 'idle';

  const ask = async () => {
    setPairWhy('');
    const got = await newPairing();
    setPairing(got.pairing ?? null);
    setPairWhy(got.why ?? '');
    return got;
  };
  // Turned on just now: the page's server comes back with the phone's address (a restart), then the code is made, once.
  useEffect(() => {
    if (!wanted || !phone.on || !settled) return;
    if (!phone.network) return setWanted(false); // (no network a phone could reach: no code to ask for yet)
    let live = true;
    (async () => {
      for (let tries = 0; live && tries < 15; tries++) {
        const got = await ask();
        if (got.pairing || !got.off) break;
        await new Promise((done) => setTimeout(done, 2000)); // (its server not back yet with the address)
      }
      if (live) setWanted(false);
    })();
    return () => {
      live = false;
    };
  }, [wanted, phone.on, settled, phone.network]);
  useEffect(() => {
    if (!phone.on) setPairing(null);
  }, [phone.on]);

  const connectPhone = async () => {
    setOpen('phone');
    setForgot(false);
    setWanted(true);
    if (
      !(await save({ phone: true }, (s) => ({
        ...s,
        channels: { ...s.channels, phone: { ...s.channels.phone, on: true } },
      })))
    )
      setWanted(false);
  };
  const choose = (id: Id) => {
    const next = open === id ? '' : id;
    setOpen(next);
    if (next === 'phone' && phone.on && phone.network && !(pairing && pairing.until > Date.now()))
      ask();
  };

  const tile = (id: Id, name: string, mark: string, on: boolean | null, state: string) => (
    <button
      type="button"
      className="vs-tile"
      data-add={id === 'add' || undefined}
      aria-expanded={open === id}
      aria-label={id === 'add' ? 'Add a channel' : undefined}
      onClick={() => choose(id)}
    >
      <Disc mark={mark} size="lg" />
      <span className="vs-name">{name}</span>
      <span className="vs-state">
        {on !== null && <span className="vs-dot" data-on={on} />}
        {state}
      </span>
    </button>
  );
  const missing = [
    !tg.connected && { id: 'telegram' as const, name: 'Telegram', mark: 'telegram' },
    !phone.on && { id: 'phone' as const, name: 'Phone', mark: 'phone' },
  ].filter((m) => !!m);

  return (
    <Pane title="Channels">
      <div className="vs-channels">
        {tile(
          'telegram',
          'Telegram',
          'telegram',
          tg.on && tg.connected && tg.paired,
          !tg.connected ? 'Not connected' : !tg.paired ? 'Not paired' : tg.on ? 'On' : 'Off'
        )}
        {tile('web', 'Web', 'web', web.on, 'On')}
        {tile('phone', 'Phone', 'phone', phone.on, phone.on ? 'On' : 'Off')}
        {tile('add', 'Add', 'add', null, '')}
      </div>

      <Expand open={open === 'telegram'}>
        <div className="vs-panel">
          {tg.connected ? (
            <>
              <Row name="Telegram" hint={tg.bot || 'Your bot'}>
                <Switch
                  label="Telegram"
                  on={tg.on}
                  onChange={(on) =>
                    save({ telegram: on }, (s) => ({
                      ...s,
                      channels: { ...s.channels, telegram: { ...s.channels.telegram, on } },
                    }))
                  }
                />
              </Row>
              <Row
                name="Your chat"
                hint={
                  tg.paired
                    ? undefined
                    : tg.id && tg.on
                      ? 'Pair it, so Viventium knows it is you'
                      : 'Turn Telegram on to pair your chat'
                }
              >
                {tg.paired ? (
                  <span className="vs-ok">Paired</span>
                ) : (
                  tg.id && tg.on && <TelegramPairing paired={tg.paired} />
                )}
              </Row>
              {/* The voice switch: a voice message gets a voice reply; off, every reply is text. */}
              <Row name="Voice replies" hint="A voice message gets a voice reply">
                <Switch
                  label="Voice replies"
                  on={tg.voice}
                  onChange={(voice) =>
                    save({ telegram_voice: voice }, (s) => ({
                      ...s,
                      channels: { ...s.channels, telegram: { ...s.channels.telegram, voice } },
                    }))
                  }
                />
              </Row>
              <Advanced>
                {tg.id && <Row name="Bot id" hint={tg.id} />}
                <Row name="Its token" hint="In your Keychain" />
                {tg.paired && (
                  <Row name="Another chat" hint="Forget this one, then pair again">
                    <Quiet
                      label="Forget this chat"
                      busyLabel="Forgetting…"
                      run={() => save({ telegram_revoke: true })}
                    />
                  </Row>
                )}
                {/* Her bot let go (its token leaves your Keychain, its paired chat is forgotten, Telegram turns off):
                    the token field comes back, for another bot. */}
                <Row name="Use another bot" hint="This one's token leaves your Keychain">
                  <Quiet
                    label="Disconnect this bot"
                    busyLabel="Disconnecting…"
                    run={() => save({ telegram_disconnect: true })}
                  />
                </Row>
              </Advanced>
            </>
          ) : (
            <>
              <Row
                name="Connect your bot"
                hint="In Telegram, make a bot with BotFather, then paste its token here."
              >
                <a
                  className="vs-act"
                  data-quiet="true"
                  href="https://t.me/BotFather"
                  target="_blank"
                  rel="noreferrer"
                >
                  Open BotFather
                </a>
              </Row>
              <TelegramToken save={save} />
            </>
          )}
        </div>
      </Expand>

      <Expand open={open === 'phone'}>
        <div className="vs-panel">
          <div className="vs-phone">
            {phone.on ? (
              <PhoneCode
                page={phone.page}
                pairing={pairing}
                why={phone.network ? pairWhy : 'Waiting for a network.'}
                renew={phone.network ? ask : undefined}
              />
            ) : (
              <div className="vs-phone-start">
                <Disc mark="phone" size="lg" />
                <span className="vs-h3">Call Viventium from your phone</span>
                <span className="vs-hint">On the same Wi-Fi as this Mac.</span>
                <button
                  type="button"
                  className="vs-act vs-act-lg"
                  onClick={connectPhone}
                  disabled={wanted}
                >
                  {wanted ? 'Connecting…' : 'Connect your phone'}
                </button>
              </div>
            )}
            <div className="vs-phone-side">
              {phone.on && (
                <>
                  <span className="vs-h3">Scan with your phone&rsquo;s camera</span>
                  <span className="vs-hint">
                    On the same Wi-Fi as this Mac. Your phone opens Viventium and pairs at once.
                  </span>
                  <Row name="Calls from your phone">
                    <Switch
                      label="Call from your phone"
                      on={phone.on}
                      onChange={(on) =>
                        save({ phone: on }, (s) => ({
                          ...s,
                          channels: { ...s.channels, phone: { ...s.channels.phone, on } },
                        }))
                      }
                    />
                  </Row>
                </>
              )}
              <AppSoon />
            </div>
          </div>
          <Away settings={settings} save={save} />
          {phone.renewed && (
            <p className="vs-warn">
              Viventium&rsquo;s certificate is new: your phone needs it once more. Scan the code and
              get the certificate on your phone; its fingerprint is under Advanced.
            </p>
          )}
          {!phone.on && phone.still && (
            <p className="vs-warn">
              Something still answers where the phone&rsquo;s doors were: ./vx status says what.
            </p>
          )}
          {phone.on && phone.elsewhere && (
            <p className="vs-warn">
              Another network: the doors open again on the one you turned this on in.
            </p>
          )}
          {!phone.network && (
            <p className="vs-warn">This Mac is not on a network your phone could reach.</p>
          )}
          {phone.moved && (
            <p className="vs-warn">This Mac has a new name: turn this off and on again.</p>
          )}
          {phone.on && (
            <Advanced>
              <Row name="Your phone opens" hint={<span className="vs-select">{phone.page}</span>} />
              {phone.fingerprint && (
                <Row
                  name="Certificate fingerprint"
                  hint={
                    <>
                      Your phone shows it before it trusts Viventium, once.
                      <code className="vs-select vs-print">{phone.fingerprint}</code>
                    </>
                  }
                >
                  <a className="vs-act" data-quiet="true" href="/pair/certificate" download>
                    Save, to AirDrop it
                  </a>
                </Row>
              )}
              <Row
                name="Paired phones"
                hint={forgot ? 'No phone is paired now.' : 'Each one stops working at once.'}
              >
                <Quiet
                  label="Forget paired phones"
                  busyLabel="Forgetting…"
                  run={async () => setForgot(await save({ forget_phones: true }))}
                />
              </Row>
            </Advanced>
          )}
        </div>
      </Expand>

      <Expand open={open === 'web'}>
        <div className="vs-panel">
          <Row name="Reachable from" hint="This Mac only">
            <span className="vs-ok">On</span>
          </Row>
          <Advanced>
            <Row name="Address" hint={web.address} />
            <Row name="Port" hint={web.port} />
          </Advanced>
        </div>
      </Expand>

      <Expand open={open === 'add'}>
        <div className="vs-panel">
          {missing.length ? (
            missing.map((m) => (
              <Row
                key={m.id}
                name={
                  <span className="vs-row-mark">
                    <Disc mark={m.mark} size="sm" />
                    {m.name}
                  </span>
                }
              >
                <button
                  type="button"
                  className="vs-act"
                  onClick={() => (m.id === 'phone' ? connectPhone() : setOpen(m.id))}
                >
                  {m.id === 'phone' ? 'Connect your phone' : 'Connect Telegram'}
                </button>
              </Row>
            ))
          ) : (
            <Row name="Every channel here is set up" hint="Telegram, Web and Phone." />
          )}
        </div>
      </Expand>
    </Pane>
  );
}
