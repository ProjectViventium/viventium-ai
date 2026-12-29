'use client';

import { type PointerEvent, useEffect, useState } from 'react';
import { ChevronDown } from 'lucide-react';
import { type Settings, save as apply } from '../lib/api';
import { Away } from './away';
import { type Save, restsAt } from './choices';
import { Advanced, Expand, Pane, Row, Switch } from './glass';
import { PhoneRows } from './phone-access';

// Where you reach Viventium: four chips (Telegram, Web, Phone, and + to add one), each opening in place. What most people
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
    return { why: 'Viventium AI could not be reached.' };
  }
}

// A rounded square as a path (for the finder patterns, so the code looks drawn, and still reads as a QR code)
const rounded = (x: number, y: number, s: number, r: number) =>
  `M${x + r} ${y}h${s - 2 * r}a${r} ${r} 0 0 1 ${r} ${r}v${s - 2 * r}a${r} ${r} 0 0 1 ${-r} ${r}h${2 * r - s}a${r} ${r} 0 0 1 ${-r} ${-r}v${2 * r - s}a${r} ${r} 0 0 1 ${r} ${-r}Z`;

// The code their phone's camera reads: this Mac's phone address (settings/service.py phone: it already ends in /pair) as
// the app's own link (viventium://, so the iPhone's Camera opens Viventium AI straight away, never a browser), with the
// pairing code after # and the SHA-256 of the root their Mac's doors use (root=: the app trusts that root only, with
// nothing to install). The app reads it as the https address of the same door (ios LightCore Address.https).
// Dark on a light plate in both themes: cameras read that way round best.
function PhoneCode({
  page,
  root,
  pairing,
  why,
  renew,
  browser,
  onBrowser,
}: {
  page: string;
  root: string; // (the root's fingerprint as Settings shows it: pairs of hex digits)
  pairing: Pairing | null;
  why: string;
  renew?: () => void; // (none while this Mac has no network a phone could reach: a new code could not be used)
  browser: boolean; // (a phone without the app: the same code, for its browser)
  onBrowser: (browser: boolean) => void;
}) {
  const [grid, setGrid] = useState<boolean[][] | null>(null);
  const [now, setNow] = useState(() => Date.now());
  const named = root.replace(/[^0-9A-Fa-f]/g, '').toLowerCase();
  const link = pairing
    ? `${browser ? page : page.replace(/^https:\/\//, 'viventium://')}#code=${pairing.code}${named.length === 64 ? `&root=${named}` : ''}`
    : '';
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
      {pairing && !spent && (
        <button type="button" className="vs-qr-other vs-hint" onClick={() => onBrowser(!browser)}>
          {browser ? 'Pair with the app' : 'No app on this phone? Pair in the browser'}
        </button>
      )}
    </div>
  );
}

// The app, said as what it is: coming soon. Where it is installed, the code opens it; on any other phone, the phone's
// browser is the way in.
function AppSoon() {
  return (
    <div className="vs-soon" aria-label="Viventium AI, app coming soon">
      <span className="vs-soon-icon" aria-hidden="true">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src="/marks/viventium-v.svg" alt="" />
      </span>
      <span className="vs-name">Viventium AI</span>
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

// This chat paired to her bot, in one press: a five-minute link to press Start in. done: the chat is paired from here
// now (its approvals), and the link closes; a chat known from a first contact is paired already, so not that.
function TelegramPairing({ done }: { done: boolean }) {
  const [link, setLink] = useState('');
  const [why, setWhy] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (done) setLink('');
    if (!link) return;
    const timer = setTimeout(() => setLink(''), 300_000);
    return () => clearTimeout(timer);
  }, [done, link]);
  const begin = async () => {
    setBusy(true);
    setWhy('');
    try {
      const reply = await apply({ telegram_approvals: true });
      setLink(reply.telegram_approval_link || '');
      setWhy(reply.ok ? '' : reply.why || 'Telegram could not be reached.');
    } catch {
      setWhy('Viventium AI could not be reached.');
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

const channelLines = {
  web: (
    <>
      <circle cx="12" cy="12" r="8" />
      <path d="M4 12h16M12 4c2.4 2.3 3.6 5 3.6 8s-1.2 5.7-3.6 8c-2.4-2.3-3.6-5-3.6-8s1.2-5.7 3.6-8Z" />
    </>
  ),
  phone: (
    <>
      <rect x="7.5" y="3" width="9" height="18" rx="2.8" />
      <path d="M10.8 5.8h2.4" />
      <circle cx="12" cy="17.7" r="0.9" fill="currentColor" stroke="none" />
      <path d="M19.6 9a5 5 0 0 1 0 6M4.4 9a5 5 0 0 0 0 6" opacity="0.55" />
    </>
  ),
  add: <path d="M12 6.5v11M6.5 12h11" />,
};

function ChannelMark({ id }: { id: Id }) {
  if (id === 'telegram')
    return (
      <svg className="vs-channel-mark" data-mark={id} viewBox="4.3 5.25 14 14" aria-hidden="true">
        <path
          fill="#26A5E4"
          d="M16.906 7.224c.1-.002.321.023.465.14a.506.506 0 0 1 .171.325c.016.093.036.306.02.472-.18 1.898-.962 6.502-1.36 8.627-.168.9-.499 1.201-.82 1.23-.696.065-1.225-.46-1.9-.902-1.056-.693-1.653-1.124-2.678-1.8-1.185-.78-.417-1.21.258-1.91.177-.184 3.247-2.977 3.307-3.23.007-.032.014-.15-.056-.212s-.174-.041-.249-.024c-.106.024-1.793 1.14-5.061 3.345-.48.33-.913.49-1.302.48-.428-.008-1.252-.241-1.865-.44-.752-.245-1.349-.374-1.297-.789.027-.216.325-.437.893-.663 3.498-1.524 5.83-2.529 6.998-3.014 3.332-1.386 4.025-1.627 4.476-1.635z"
        />
      </svg>
    );
  return (
    <svg
      className="vs-channel-mark"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.6}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {channelLines[id]}
    </svg>
  );
}

function followChip(e: PointerEvent<HTMLButtonElement>) {
  const chip = e.currentTarget;
  const box = chip.getBoundingClientRect();
  chip.style.setProperty('--mx', `${e.clientX - box.left}px`);
  chip.style.setProperty('--my', `${e.clientY - box.top}px`);
}

export function Channels({ settings, save }: { settings: Settings; save: Save }) {
  const [open, setOpen] = useState<Id | ''>('');
  const [forgot, setForgot] = useState(false); // (every paired phone unpaired just now: at once, no restart)
  const [pairing, setPairing] = useState<Pairing | null>(null);
  const [pairWhy, setPairWhy] = useState('');
  const [browser, setBrowser] = useState(false); // (the code is the one for a phone's browser)
  const [wanted, setWanted] = useState(false); // (Connect pressed: the code comes as soon as the phone's doors are open)
  const [moved, setMoved] = useState(false); // (their press moved calling from the phone to this Wi-Fi: said once, plainly)
  const tg = settings.channels.telegram;
  // (a chat known from a first contact, before this page could pair it, keeps her bot but not your ChatGPT plan there:
  // chat/telegram.py _owners_own. With that plan as her chat AI, Pair this chat stays on its row until it is paired
  // here once; with any other AI it changes nothing, so the row just says Paired)
  const enrol =
    tg.paired &&
    tg.on &&
    settings.choices.mind.id === 'chatgpt-plan' &&
    (tg.enrol ?? (!tg.approvals && !!tg.id));
  const web = settings.channels.web;
  // (on a paired phone, the same tiles: what needs a key, a code or this Mac's own network is set up on the Mac)
  const mac = !settings.companion;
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
    setBrowser(false);
    setForgot(false);
    setWanted(true);
    if (phone.on && phone.elsewhere) setMoved(true); // (Use this Wi-Fi, or their press on the tile: said once, plainly)
    if (
      !(await save({ phone: true }, (s) => ({
        ...s,
        channels: { ...s.channels, phone: { ...s.channels.phone, on: true } },
      })))
    )
      setWanted(false);
  };
  const choose = (id: Id, pressed = true) => {
    const next = open === id ? '' : id;
    setOpen(next);
    setBrowser(false); // (opened again, the first code is the one that opens the app)
    // (their press on the Phone tile on another Wi-Fi than the phone's doors: they move here at once, as Use this Wi-Fi
    // does, so the code shown is always one the phone can reach, never one for doors that are closed. Only their press:
    // a page opened at #phone, which any link can do, saves nothing)
    // (a Mac renamed since: its doors' address is new, so that save would restart her; the tile says so instead)
    if (next === 'phone' && pressed && phone.on && phone.network && phone.elsewhere && !phone.moved)
      return void (wanted || connectPhone());
    if (next === 'phone' && phone.on && phone.network && !(pairing && pairing.until > Date.now()))
      ask();
  };
  // Opened at the phone (/settings#phone: /call on Telegram, while the phone cannot call yet): Phone open, as a click on
  // its tile opens it, and taken to where Channels rests. Opening it saves nothing (choose: only a press moves the doors). The jump is at once: the panel, as it
  // opens, measures itself and puts the page back where it was, which would undo a smooth scroll still on its way.
  useEffect(() => {
    if (window.location.hash !== '#phone') return;
    choose('phone', false);
    const part = document.getElementById('channels');
    if (part) window.scrollTo({ top: restsAt(part), behavior: 'instant' });
  }, []); // eslint-disable-line react-hooks/exhaustive-deps -- once, as the page is first drawn

  const tile = (id: Id, name: string, state?: string) => (
    <button
      type="button"
      className="vs-tile"
      data-add={id === 'add' || undefined}
      aria-expanded={open === id}
      title={state}
      aria-label={id === 'add' ? 'Add a channel' : state ? `${name} ${state}` : undefined}
      onClick={() => choose(id)}
      onPointerMove={followChip}
    >
      <ChannelMark id={id} />
      <span className="vs-channel-name">
        <span className="vs-name">{name}</span>
        {state && state !== 'On' && state !== 'Off' && <span className="vs-state">{state}</span>}
      </span>
      {state && <span className="vs-dot" data-on={state === 'On'} aria-hidden="true" />}
      <ChevronDown className="vs-channel-arrow" size={16} aria-hidden="true" />
    </button>
  );
  const missing = [
    !tg.connected && { id: 'telegram' as const, name: 'Telegram' },
    !phone.on && { id: 'phone' as const, name: 'Phone' },
  ].filter((m) => !!m);

  return (
    <Pane title="Channels" id="channels">
      <div className="vs-channels">
        {tile(
          'telegram',
          'Telegram',
          !tg.connected
            ? 'Not connected'
            : tg.paired === false
              ? 'Not paired'
              : tg.on
                ? 'On'
                : 'Off'
        )}
        {tile('web', 'Web', web.on ? 'On' : 'Off')}
        {tile('phone', 'Phone', phone.on ? 'On' : 'Off')}
        {mac && tile('add', 'Add')}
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
                  enrol && mac
                    ? 'Pair it once here to use your ChatGPT plan in Telegram'
                    : tg.paired && !enrol
                      ? undefined
                      : !mac
                        ? 'Set up on Mac'
                        : tg.id && tg.on
                          ? 'Pair it, so Viventium AI knows it is you'
                          : 'Turn Telegram on to pair your chat'
                }
              >
                {tg.paired && !enrol ? (
                  <span className="vs-ok">Paired</span>
                ) : (
                  tg.id && tg.on && <TelegramPairing done={tg.approvals} />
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
              {mac && (
                <Advanced>
                  {tg.id && <Row name="Bot id" hint={tg.id} />}
                  <Row name="Its token" hint="In your Mac’s saved passwords" />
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
                  <Row
                    name="Use another bot"
                    hint="This one's token is removed from your Mac’s saved passwords"
                  >
                    <Quiet
                      label="Disconnect this bot"
                      busyLabel="Disconnecting…"
                      run={() => save({ telegram_disconnect: true })}
                    />
                  </Row>
                </Advanced>
              )}
            </>
          ) : !mac ? (
            <Row name="Telegram" hint="Set up on Mac" />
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

      <Expand open={!mac && open === 'phone'}>
        <div className="vs-panel">
          <Row name="This phone">
            <span className="vs-ok">Paired</span>
          </Row>
        </div>
      </Expand>

      <Expand open={mac && open === 'phone'}>
        <div className="vs-panel">
          <div className="vs-phone">
            {phone.on ? (
              <PhoneCode
                page={phone.page}
                root={phone.fingerprint ?? ''}
                pairing={phone.elsewhere ? null : pairing}
                why={
                  !phone.network
                    ? 'Waiting for a network.'
                    : phone.elsewhere
                      ? wanted
                        ? 'Opening this Wi-Fi…'
                        : 'Not on this Wi-Fi yet.'
                      : pairWhy
                }
                renew={phone.network ? ask : undefined}
                browser={browser}
                onBrowser={setBrowser}
              />
            ) : (
              <div className="vs-phone-start">
                <ChannelMark id="phone" />
                <span className="vs-h3">Call Viventium AI from your phone</span>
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
                  <span className="vs-hint" role="status">
                    {browser
                      ? 'On the same Wi-Fi as this Mac. A phone new to this Mac warns once: choose to go on, and the page shows how to trust it.'
                      : moved && !phone.elsewhere
                        ? 'Calls from your phone are now on for this Wi-Fi.'
                        : 'On the same Wi-Fi as this Mac. With the app on your phone, it pairs at once: calls, chat and Settings.'}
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
              {/* (also while calls from the phone are off: a phone let into Settings can still be removed) */}
              <PhoneRows />
              <Away settings={settings} save={save} />
              <AppSoon />
            </div>
          </div>
          {phone.renewed && (
            <p className="vs-warn">
              Viventium AI&rsquo;s certificate is new: your phone needs it once more. Scan the code
              and get the certificate on your phone; its fingerprint is under Advanced.
            </p>
          )}
          {phone.on && phone.elsewhere && (
            <Row
              name="Another Wi-Fi"
              hint="Your phone calls on one Wi-Fi at a time. This one stays until you choose another, so back home, choose home again."
            >
              <button type="button" className="vs-act" onClick={connectPhone} disabled={wanted}>
                {wanted ? 'Connecting…' : 'Use this Wi-Fi'}
              </button>
            </Row>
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
                      Your phone shows it before it trusts Viventium AI, once.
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
          <Row name="Reachable from" hint={mac ? 'This Mac only' : 'Your Mac only'}>
            <span className="vs-ok">On</span>
          </Row>
          {mac && (
            <Advanced>
              <Row name="Address" hint={web.address} />
              <Row name="Port" hint={web.port} />
            </Advanced>
          )}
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
                    <ChannelMark id={m.id} />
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
