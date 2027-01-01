'use client';

import { useEffect, useRef, useState } from 'react';
import { ArrowRight, Check, ChevronRight, GripVertical, Plus, X } from 'lucide-react';
import { Reorder, useDragControls } from 'motion/react';
import type { Account, Added, Settings } from '../lib/api';
import { type Connection, type Uses, connectionUses } from '../lib/connection';
import { refused as keyRefused } from '../lib/needed';
import { PALETTES } from '../lib/palette';
import './accounts.css';
import { OPEN_ACCOUNT, type Save } from './choices';
import { AddCredit, Connect, outOfCredit } from './connect';
import { Disc, Expand, Pane, Switch } from './glass';
import { Install } from './install';

// The Mac's app makes the file itself (tools/menubar/main.swift savesReport), so the row stands in its window alone.
const macApp = () =>
  (
    globalThis as {
      webkit?: { messageHandlers?: { appearance?: { postMessage: (said: string) => void } } };
    }
  ).webkit?.messageHandlers?.appearance;

// On a paired phone the same rows, with what keeps or ends a sign-in, a key or a program left to the Mac.
const OnMac = () => <span className="vs-hint">Set up on Mac</span>;

// Show one row per connected provider, with its logo, name and status. Each row
// opens in place, one at a time, to its plan and its API key, each with its own switch, and any further account. A
// company not connected is under Add account. Nothing it could do before is gone: each is one click deeper.

// How a line was last found when it is not answering (core/accounts.py), in a word or two.
const NOT_USABLE = 'This account cannot be used with Viventium AI';
const FOUND: Record<string, string> = {
  limited: 'Limit reached',
  sign_in: 'Log in again',
  refused: NOT_USABLE,
  down: 'Not answering',
};

// A refusal alone does not tell us why.
const refusedBy = (name: string) => `${name} did not answer. Viventium AI will try again.`;

// How the last sign-in for her chat ended, when it did not.
const LAST: Record<string, string> = {
  denied: 'The sign-in was refused.',
  expired: 'The code expired before it was approved.',
  failed: 'The sign-in could not finish.',
  ended: 'The sign-in ended at its provider.',
  keychain_locked: 'Your Mac’s saved passwords are locked. Log in to your Mac, then try again.',
};

const CHATGPT_STATE: Record<string, string> = {
  limited: 'Limit reached',
  unavailable: 'Not answering',
  down: 'Not answering',
  keychain_locked: 'Saved passwords locked',
  refresh_unavailable: 'Sign-in could not refresh',
  session_expired: 'Sign-in expired',
  unauthorized: 'Sign-in rejected',
  scope_missing: 'Plan access missing',
  sign_in: 'Log in again',
  refused: NOT_USABLE,
  revoked: 'Disconnected',
  revocation_unconfirmed: 'Disconnected',
  revoking: 'Disconnecting',
};

// A sign-in that does not let her in now, whatever it says: one to make again (ChatGPT's own words for it included).
const OUT = new Set([
  'sign_in',
  'refused',
  'revoked',
  'revoking',
  'revocation_unconfirmed',
  'session_expired',
  'unauthorized',
  'scope_missing',
]);
const planRetry = (state?: string) =>
  ['down', 'unavailable', 'refused', 'limited'].includes(state ?? '');
const NOT_ANSWERING = new Set(['down', 'unavailable', 'refresh_unavailable']);
// A sign-in that is gone (expired, logged out, revoked, rejected): its row says so on its one line and offers its one
// Sign in where its switch was. A refused plan or missing access keeps its switch beside Sign in, and so does a plan
// whose chat works while only its Workers' sign-in is gone.
const GONE = new Set(['sign_in', 'session_expired', 'unauthorized', 'revoked']);

// What macOS was told no to (settings/runtime.py ASKED), in the words of the lines beside it.
const REFUSED: Record<string, string> = {
  Documents: 'Use your Documents folder',
  Desktop: 'Use your Desktop',
  Downloads: 'Use your Downloads folder',
  Calendar: 'See your calendar',
};

// An API's own name, where it is not its maker's (xAI's is Grok's).
const KEY_NAME: Record<string, string> = { xai: 'Grok' };

type Sub = 'mind' | 'plan';
// Which of a subscription's two sign-ins, in plain words (ChatGPT and Grok: her chat's own, and her Workers').
const WHICH: Record<Sub, string> = { mind: 'chat', plan: 'Workers' };

// A subscription's sign-ins still to make, chat's first: the Workers' own (Claude Code, Codex, Grok Build) is missing
// until its tool is installed and signed in, or, where its tool cannot say (Grok), while they are known to need it (plan.needed).
// Never one while the Keychain has not said yet (mind.checking).
function toSignIn(a: Account): Sub[] {
  const out: Sub[] = [];
  const { mind, plan } = a;
  if (
    mind &&
    !mind.checking &&
    (!kept(a, 'mind') || OUT.has(mind.state) || mind.last === 'keychain_locked')
  )
    out.push('mind');
  const own =
    plan?.needed === undefined
      ? !plan?.on || (OUT.has(plan.state) && plan.state !== 'refused')
      : plan.needed || !plan.installed;
  if (plan && !plan.removed && own) out.push('plan');
  return out;
}

// The sign-in a subscription's one Sign in starts, closed or opened: the one something chosen uses, else chat's.
function nextSignIn(a: Account, roles: Uses): Sub | undefined {
  const missing = toSignIn(a);
  return missing.find((line) => roles[line].length > 0) ?? missing[0];
}

// A subscription connected for chat whose Workers still ask for a sign-in of their own: its closed row offers that one
// button whether or not a Worker of it is chosen yet, so nobody has to look for it. Not before its program is here (it comes
// by itself behind her first line) and has said that nobody is signed in, nor where an account added for them does the jobs:
// then the row says what it is, connected.
function jobsNext(a: Account, need?: Sub): 'ask' | 'rest' | undefined {
  if (need !== 'plan' || a.plan?.needed !== undefined) return; // (Grok's program cannot say: as before)
  if (!a.plan?.use || !a.mind?.on || !a.mind.use) return;
  const does = a.plan.accounts.some((x) => x.status === 'ready' && x.use);
  return a.plan.installed && !a.plan.checking && !does ? 'ask' : 'rest';
}

// A new plan has no saved account to choose. Keep the chooser for reconnects and another account.
function firstChat(a: Account) {
  const { mind, plan } = a;
  if (
    a.companion ||
    a.key.on ||
    !plan?.use ||
    plan.on ||
    plan.removed ||
    plan.accounts.length ||
    plan.signing_in
  )
    return false;
  if (mind?.id !== 'chatgpt_mind' || !mind.use || mind.on || mind.pending || mind.checking)
    return false;
  return (
    !mind.reconnect &&
    !mind.registrations?.length &&
    !mind.last &&
    (!mind.state || mind.state === 'signed_out')
  );
}

type Closed = { word: string; warn?: boolean; act?: Sub | 'add' | 'replace' };

// The names of her voice's two parts, as the page shows them (a use of a key: Talking, Listening).
type VoiceParts = { talk: string; listen: string };

// Whether what found a key's fault uses the key now: her voice's own provider (by "voice") while she
// speaks through it; else a turn of her mind's (chat, its backup), while anything but her voice uses it. Before, a chat
// turn's refusal asked to replace a key only her voice used, and it spoke all day.
// (One made in the browser serves her voice and her hearing alike: whichever found it.)
function keyFaultUsed(a: Account, roles: Uses, parts: VoiceParts) {
  if (a.key.browser) return roles.key.length > 0;
  return a.key.by === 'voice'
    ? roles.key.includes(parts.talk)
    : roles.key.some((use) => use !== parts.talk && use !== parts.listen);
}

// What a company's closed row says: the one thing that needs you, as its button (a sign-in, a
// key to add, or a refused key to replace), else Limit reached, Not answering, Off or Connected. Only lines something
// chosen uses count: an old fault on a key nothing uses is said inside the row, never here. Its plan is fine while
// one of its sign-ins that is on works (once Claude's first sign-in was refused, its second signed in, and the row said
// Refused): what is wrong with another is said on its own line inside; only when none works is the worst said here.
function closedState(
  a: Account,
  roles: Uses,
  parts: VoiceParts,
  waiting: boolean,
  answered: boolean,
  paused?: Sub
): Closed {
  if (waiting || a.mind?.setup?.url || a.mind?.pending || a.plan?.signing_in || a.key.browser?.url)
    return { word: 'Signing in' };
  if (a.mind?.id === 'chatgpt_mind' && a.mind.checking) return { word: 'Checking' };
  const used = (line: Connection) => roles[line].length > 0;
  const fault = keyFaultUsed(a, roles, parts);
  const need = nextSignIn(a, roles);
  const jobs = jobsNext(a, need);
  if (need && used(need) && jobs !== 'rest') return { word: '', act: need };
  if (used('key') && !a.key.on) return { word: '', act: 'add' };
  if (used('key') && fault && (a.key.state === 'refused' || a.key.state === 'sign_in'))
    return { word: '', act: 'replace' };
  const lines = (['mind', 'plan', 'key'] as const).filter((line) => kept(a, line));
  const planWorks =
    (kept(a, 'plan') && !!a.plan?.use && !a.plan.state) ||
    !!a.plan?.accounts.some((x) => x.status === 'ready' && x.use && !x.state);
  const live = lines
    .filter(
      (line) =>
        (used(line) || (line !== 'key' && planRetry(a[line]?.state))) &&
        a[line]!.use &&
        (line !== 'key' || fault)
    )
    .map((line) => {
      if (line === 'plan' && planWorks) return '';
      return line === a.declined ? 'declined' : a[line]!.state;
    });
  if (live.includes('declined')) return { word: 'Request declined', warn: true };
  if (
    live.includes('limited') ||
    (a.mind?.transport === 'codex' && a.mind.use && a.mind.state === 'limited')
  )
    return { word: a.key.browser ? 'Out of credit' : 'Limit reached', warn: true };
  if (live.includes('refused')) return { word: 'Refused', warn: true };
  if (answered && !paused && lines.some((line) => line !== 'key' && a[line]?.use))
    return { word: 'Answered last' };
  if (a.setupCheck?.action === 'retry' || live.some((state) => NOT_ANSWERING.has(state)))
    return { word: 'Not answering', warn: true };
  if (paused) return { word: `Off for ${WHICH[paused]}` };
  const added = a.plan?.accounts.filter((x) => x.status === 'ready') ?? [];
  if (
    lines.some((line) => used(line) && !a[line]!.use) ||
    (lines.length + added.length > 0 &&
      lines.every((line) => !a[line]!.use) &&
      added.every((x) => !x.use))
  )
    return { word: 'Off' };
  if (firstChat(a)) return { word: '', act: 'mind' };
  // (one you added for its Workers does the jobs already: nothing to ask for)
  if (jobs === 'ask' && !added.length) return { word: '', act: 'plan' };
  return { word: lines.length + added.length ? 'Connected' : '' };
}

// A line of a company that is there to use: signed in or kept, and not removed from the page (this Mac's own sign-in).
// (chat on this Mac's own ChatGPT is 'off', never on, while that is switched off: there as long as that sign-in is)
function kept(a: Account, line: 'mind' | 'plan' | 'key'): boolean {
  if (line === 'mind' && a.mind?.state === 'off') return kept(a, 'plan');
  return !!a[line]?.on && !(line === 'plan' && a.plan?.removed);
}

// A company is shown once anything of it is kept, chosen somewhere, or signing in; the rest wait under Add account.
function connected(a: Account, roles: Uses) {
  return (
    a.key.on ||
    kept(a, 'plan') ||
    !!a.mind?.on ||
    !!a.plan?.accounts.length ||
    !!a.plan?.signing_in ||
    !!a.mind?.setup?.url ||
    !!a.mind?.pending ||
    roles.key.length + roles.mind.length + roles.plan.length > 0
  );
}

// A subscription's plan and how much is left ("Max plan · 5 h: 60% left · ..."); "not known" is said as such.
function planLine(plan?: string, line?: string) {
  return [plan && `${plan} plan`, line].filter(Boolean).join(' · ');
}

// The connections an account itself brings to jobs, by its own names.
function Brings({ names }: { names?: string[] }) {
  if (!names?.length) return null;
  const few = names.length > 5 ? [...names.slice(0, 4), `${names.length - 4} more`] : names;
  return (
    <small className="vs-hint">Brings {new Intl.ListFormat('en-GB').format(few)} to jobs.</small>
  );
}

// Use the first sign-in first. Each row announces its position.
// Drag its handle or focus it and move it with the arrow keys.
const PLACE = [
  'first',
  'second',
  'third',
  'fourth',
  'fifth',
  'sixth',
  'seventh',
  'eighth',
  'ninth',
  'tenth',
];

function Sub({
  id,
  name,
  label,
  at,
  count,
  move,
  dropped,
  handle,
  children,
}: {
  id: string;
  name: string;
  label: string;
  at: number;
  count: number;
  move: (id: string, by: number) => void;
  dropped: () => void;
  handle: (id: string, el: HTMLButtonElement | null) => void;
  children: React.ReactNode;
}) {
  const controls = useDragControls();
  const [dragged, setDragged] = useState(false);
  return (
    <Reorder.Item
      as="li"
      value={id}
      className="vs-co-sub"
      data-sub={id || 'own'}
      data-dragged={dragged || undefined}
      dragListener={false}
      dragControls={controls}
      onDragStart={() => setDragged(true)}
      onDragEnd={() => {
        setDragged(false);
        dropped();
      }}
    >
      {count > 1 && (
        <button
          type="button"
          className="vs-co-handle"
          ref={(el) => handle(id, el)}
          aria-label={`${name}, ${label}, ${PLACE[at] ?? at + 1} of ${count}. Press up or down to move`}
          onPointerDown={(e) => {
            e.preventDefault();
            controls.start(e);
          }}
          onKeyDown={(e) => {
            if (e.key !== 'ArrowUp' && e.key !== 'ArrowDown') return;
            e.preventDefault();
            move(id, e.key === 'ArrowUp' ? -1 : 1);
          }}
        >
          <GripVertical aria-hidden="true" />
        </button>
      )}
      <div className="vs-co-sub-body">{children}</div>
    </Reorder.Item>
  );
}

// Removing a sign-in, asked once in place: what it does, in a line (an added one's sign-in here is deleted; this Mac's
// own stays signed in, since their other apps use it).
function Removing({
  label,
  said,
  cancel,
  remove,
}: {
  label: string;
  said: string;
  cancel: () => void;
  remove: () => void;
}) {
  return (
    <div className="vs-plan-copy vs-confirm" role="group" aria-label={`Remove ${label}`}>
      <span className="vs-kv" role="status">
        {said}
      </span>
      <button type="button" className="vs-act" data-quiet="true" autoFocus onClick={cancel}>
        Cancel
      </button>
      <button type="button" className="vs-act" onClick={remove}>
        Remove
      </button>
    </div>
  );
}

// A sign-in that is her Workers' last way to run, at its switch or its ×: why it stays, in the settings' own words, and
// nothing is offered that they would refuse.
function Stays({ why, close }: { why: string; close: () => void }) {
  return (
    <div className="vs-plan-copy vs-confirm" role="group" aria-label="Why it stays">
      <span className="vs-kv" role="status">
        {why}
      </span>
      <a href="#brain" className="vs-choose-model" onClick={close}>
        Show choices
      </a>
      <button type="button" className="vs-act" autoFocus onClick={close}>
        OK
      </button>
    </div>
  );
}

// Another account you added for a company (xPerfect's own sign-in, for her Workers): its sign-in until it is done, then
// a line like the others (how it is, a switch), removed with its ×. One signed in as the same account as another is said
// so: it is no backup.
function AddedLine({
  account,
  added,
  onRemove,
  save,
}: {
  account: Account;
  added: Added;
  onRemove: () => void;
  save: Save;
}) {
  const [code, setCode] = useState('');
  const [removing, setRemoving] = useState(false);
  const [why, setWhy] = useState(''); // (why it stays, once its switch or its × was pressed)
  const label = added.email || added.label;
  const ready = added.status === 'ready';
  const signIn = account.companion ? (
    <OnMac />
  ) : (
    <button
      type="button"
      className="vs-act"
      aria-label={`Sign in to ${label}`}
      onClick={() => save({ account_signin: { id: account.id, account: added.id } })}
    >
      Sign in
    </button>
  );
  const said = !ready
    ? added.setup?.url || added.setup?.again
      ? ''
      : added.checking
        ? 'Checking'
        : 'Signing in'
    : added.same
      ? `Same account as ${added.same}, so it is no backup.`
      : !added.use
        ? 'Off'
        : added.advice ||
          (added.state
            ? added.state === 'refused'
              ? refusedBy(account.product || account.name)
              : (FOUND[added.state] ?? 'Not answering')
            : planLine(added.plan_name, added.line) || 'Signed in');
  return (
    <>
      <div className="vs-co-line" data-route={`added-${added.id}`}>
        <span className="vs-co-what">
          <span className="vs-name">{label}</span>
          {said && (
            <small className={ready && added.use && added.state ? 'vs-warn' : 'vs-hint'}>
              {said}
            </small>
          )}
          {ready && added.use && !added.same && <Brings names={added.brings} />}
        </span>
        <span className="vs-co-acts">
          {ready &&
            added.use &&
            planRetry(added.state) &&
            account.plan?.id === 'claude' &&
            !account.companion && (
              <button
                type="button"
                className="vs-act"
                onClick={() => save({ retry_plan: `claude-code@${added.id}` })}
              >
                Try again
              </button>
            )}
          {ready ? (
            added.use && added.state === 'sign_in' && signIn
          ) : added.setup?.url ? (
            <a className="vs-act" href={added.setup.url} target="_blank" rel="noreferrer">
              {added.setup.code ? added.setup.code : 'Finish in your browser'}
            </a>
          ) : (
            added.setup?.again && signIn
          )}
        </span>
        {ready && (
          <Switch
            label={`Use ${label}`}
            on={added.use}
            onChange={(on) =>
              !on && added.stays
                ? setWhy(added.stays)
                : save({ account: { id: account.id, line: 'account', account: added.id, use: on } })
            }
          />
        )}
        {!account.companion && (
          <button
            type="button"
            className="vs-x"
            aria-label={`Remove ${label}`}
            title="Remove"
            onClick={() => (added.stays ? setWhy(added.stays) : setRemoving(true))}
          >
            <X />
          </button>
        )}
      </div>
      {why && <Stays why={why} close={() => setWhy('')} />}
      {removing && (
        <Removing
          label={label}
          said={`Remove ${label}? Its sign-in here is deleted.`}
          cancel={() => setRemoving(false)}
          remove={() => {
            // (gone from the page at once; put back with the reason if it could not be removed)
            onRemove();
            save({ remove_account: { id: account.id, account: added.id } }, (s) => ({
              ...s,
              accounts: s.accounts.map((a) =>
                a.id !== account.id || !a.plan
                  ? a
                  : {
                      ...a,
                      plan: {
                        ...a.plan,
                        accounts: a.plan.accounts.filter((x) => x.id !== added.id),
                      },
                    }
              ),
            }));
          }}
        />
      )}
      <Expand open={!ready && !!added.setup?.input}>
        <form
          className="vs-keyform"
          onSubmit={(e) => {
            e.preventDefault();
            if (code.trim()) save({ account_input: { account: added.id, value: code.trim() } });
            setCode('');
          }}
        >
          <input
            className="vs-input"
            autoComplete="off"
            aria-label={`The code for ${label}`}
            placeholder="Paste the code it shows you"
            value={code}
            onChange={(e) => setCode(e.target.value)}
          />
          <button type="submit" className="vs-play" aria-label="Send this code">
            <ArrowRight />
          </button>
        </form>
      </Expand>
    </>
  );
}

// One company: its closed row (logo, name, one state or the one button it needs, an arrow), and in place under it its
// lines: Plan (its sign-ins, one switch for both), the other accounts added for it, and its API key (Pay per use).
function Company({
  account,
  answered,
  roles,
  parts,
  speaks,
  open,
  onOpen,
  onRemove,
  save,
}: {
  account: Account;
  answered: boolean;
  roles: Uses;
  parts: VoiceParts;
  speaks: boolean; // (her voice or hearing waits for the Workers' sign-in here too)
  open: boolean;
  onOpen: (open: boolean) => void;
  onRemove: () => void; // (its open row no longer keeps it on the page)
  save: Save;
}) {
  const keyInput = useRef<HTMLInputElement>(null);
  const opened = useRef(0); // (when a sign-in page was last opened from here)
  const [keyOpen, setKeyOpen] = useState(false);
  const [keyError, setKeyError] = useState('');
  const [keeping, setKeeping] = useState(false);
  const [value, setValue] = useState('');
  const [asked, setAsked] = useState<string>();
  const [failed, setFailed] = useState(false);
  const [connecting, setConnecting] = useState(false);
  const [registration, setRegistration] = useState('');
  // Turned off, Light stops using it (her Workers, her chat, her voice); the log-in and the Keychain item stay.
  const [review, setReview] = useState<'sub' | 'key'>();
  const [removingOwn, setRemovingOwn] = useState(false);
  const [why, setWhy] = useState(''); // (why this Mac's own stays, once its switch or its × was pressed)
  const { mind, plan, key, companion } = account;
  const chatgpt = mind?.id === 'chatgpt_mind' ? mind : undefined;
  const name = account.product || account.name;
  const keyName = KEY_NAME[account.id] ?? account.name;
  const lines = (['plan', 'mind'] as const).filter((line) => kept(account, line));
  // Keep a single switch when both uses agree. Otherwise give the paused use its own target.
  const paused =
    lines.length === 2 && mind && plan && mind.use !== plan.use
      ? plan.use
        ? 'mind'
        : 'plan'
      : undefined;
  const active = paused && (paused === 'mind' ? 'plan' : 'mind');
  const stays = (paused !== 'plan' && kept(account, 'plan') && plan?.stays) || '';
  const subOn = lines.length > 0;
  const subUse = lines.some((line) => account[line]!.use);
  const subRoles = active ? roles[active] : [...new Set([...roles.mind, ...roles.plan])];
  const missing = toSignIn(account);
  const next = nextSignIn(account, roles);
  const waiting = !!asked && asked === plan?.id && !plan.on;
  const closed = closedState(account, roles, parts, waiting, answered, paused);
  const jobs = closed.act === 'plan' && jobsNext(account, next) === 'ask';
  const set = (line: 'plan' | 'key' | 'mind', on: boolean) =>
    save({ account: { id: account.id, line, use: on } }, (s) => ({
      ...s,
      accounts: s.accounts.map((a) =>
        a.id !== account.id
          ? a
          : line === 'key'
            ? { ...a, key: { ...a.key, use: on } }
            : line === 'mind'
              ? { ...a, mind: a.mind && { ...a.mind, use: on } }
              : { ...a, plan: a.plan && { ...a.plan, use: on } }
      ),
    }));
  const turn = async (what: 'sub' | 'key', on: boolean, confirmed = false) => {
    if (what === 'sub' && !on && stays) return setWhy(stays);
    if (!on && !confirmed && (what === 'key' ? roles.key : subRoles).length) {
      setReview(what);
      return;
    }
    setReview(undefined);
    if (what === 'key') return set('key', on);
    // (its Workers' sign-in first: the one that can be refused, when it is her Workers' last way to run)
    for (const line of lines) if (line !== paused && !(await set(line, on))) return;
  };
  const keep = async (typed: string) => {
    if (keeping) return;
    if (typed.trim().length < 16) {
      setKeyError('Check that you pasted the full key.');
      keyInput.current?.focus();
      return;
    }
    setKeeping(true);
    setKeyError('');
    setValue('');
    const ok = await save({ key: { name: key.name, value: typed.trim() } });
    setKeeping(false);
    if (ok) setKeyOpen(false);
    else {
      setKeyError('The key was not saved. Check it and try again.');
      keyInput.current?.focus();
    }
  };
  const connect = async (id: string) => {
    opened.current = Date.now();
    setFailed(false);
    setAsked(id);
    if (!(await save({ sign_in: id }))) {
      setFailed(true);
      setAsked(undefined);
    } else if (id === mind?.id || id === 'claude' || id === 'codex') {
      setAsked(undefined);
    }
  };
  // ChatGPT's own sign-in: its account to choose first (the one in use, or a new one once it was revoked or refused).
  const change = () => {
    setRegistration(chatgpt?.reconnect ?? '');
    setConnecting(true);
  };
  // Another account for her chat, from a row signed in (at its limit or not): the same form, its account to choose
  // first another one she holds, else a new one. Her Workers' sign-in on this Mac is not touched.
  const another = () => {
    setRegistration(
      chatgpt?.registrations?.find((row) => row.account !== chatgpt?.account)?.account ?? ''
    );
    setConnecting(true);
  };
  // Only this press can open the second page. Closing the row or acting by hand spends it.
  const [follow, setFollow] = useState(false);
  const approved = useRef(0);
  useEffect(() => {
    if (!follow) return;
    const look = () => window.dispatchEvent(new Event('vs-look'));
    window.addEventListener('focus', look);
    return () => window.removeEventListener('focus', look);
  }, [follow]);
  useEffect(() => {
    if (!follow) return;
    if (
      !open ||
      removingOwn ||
      review ||
      keyOpen ||
      connecting ||
      !chatgpt?.use ||
      !plan?.use ||
      plan.removed ||
      plan.on ||
      plan.signing_in ||
      plan.accounts.length ||
      chatgpt.last ||
      chatgpt.transport === 'codex' ||
      plan.install?.state === 'failed'
    )
      return setFollow(false);
    if (asked === chatgpt.id || chatgpt.pending || chatgpt.checking) return;
    const row = document.getElementById('account-' + account.id)?.getBoundingClientRect();
    if (
      !chatgpt.on ||
      chatgpt.state !== 'connected' ||
      document.visibilityState === 'hidden' ||
      !row ||
      row.bottom <= 0 ||
      row.top >= window.innerHeight ||
      document.activeElement?.matches('input,textarea,[contenteditable=true]')
    )
      return setFollow(false);
    approved.current ||= Date.now();
    if (Date.now() - approved.current >= 60000) return setFollow(false);
    if (jobsNext(account, next) !== 'ask' || !document.hasFocus()) return;
    setFollow(false);
    opened.current = Date.now();
    setAsked(plan.id);
    void save({ sign_in: plan.id, sign_in_for: chatgpt.id }).finally(() => setAsked(undefined));
  }, [
    follow,
    open,
    removingOwn,
    review,
    keyOpen,
    connecting,
    asked,
    account,
    chatgpt,
    plan,
    next,
    save,
  ]);
  const start = async (which: Sub) => {
    if (asked && asked === account[which]?.id) return;
    if (which === 'mind' && firstChat(account)) {
      setFollow(true);
      opened.current = Date.now();
      approved.current = 0;
      setAsked(mind?.id);
      if (!(await save({ chatgpt: { action: 'connect' } }))) setFollow(false);
      setAsked(undefined);
      return;
    }
    setFollow(false);
    if (which === 'mind') return chatgpt ? change() : connect(mind!.id);
    if (plan?.installed) connect(plan.id);
  };
  // Its program is not here yet: the same one press gets it, and its sign-in opens as soon as it is there.
  const [wanted, setWanted] = useState(false);
  const here = !!plan?.installed;
  const getting = plan?.install?.state;
  useEffect(() => {
    if (getting === 'failed') setWanted(false); // (what comes later by another way opens nothing by itself)
  }, [getting]);
  useEffect(() => {
    if (!wanted || !here) return;
    setWanted(false);
    if (plan && !plan.on && !plan.signing_in) connect(plan.id);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- (once, as its program comes: connect is new at each look)
  }, [wanted, here]);
  const install = plan && !here && (
    <Install
      item={plan.install}
      quiet={false}
      ask={plan.needed === false ? undefined : 'Sign in'}
      onAsk={() => setWanted(plan.needed !== false)}
    />
  );
  // The closed row's one button: the row opens, and what it needs starts (its key's field, or its sign-in).
  const go = () => {
    onOpen(true);
    if (closed.act === 'add' || closed.act === 'replace') setKeyOpen(true);
    else if (closed.act) start(closed.act);
  };
  const locked = mind?.last === 'keychain_locked';
  const chatgptSaid = !!(chatgpt?.last && !chatgpt.on && !chatgpt.pending);
  const said = chatgptSaid
    ? (LAST[chatgpt!.last!] ?? LAST.failed)
    : mind && !mind.setup && mind.last && (!mind.on || locked) && (LAST[mind.last] ?? LAST.failed);
  const linked = chatgpt?.transport === 'codex' && chatgpt.on;
  const reset =
    linked && chatgpt.state === 'limited' && chatgpt.reset && chatgpt.reset * 1000 > Date.now()
      ? new Date(chatgpt.reset * 1000).toLocaleString(undefined, {
          month: 'short',
          day: 'numeric',
          hour: 'numeric',
          minute: '2-digit',
        })
      : '';
  const problem =
    account.advice ||
    (failed
      ? 'Could not connect'
      : chatgpt
        ? reset
          ? 'Limit reached · resets ' + reset
          : CHATGPT_STATE[chatgpt.state]
        : (mind?.on && mind.state && (FOUND[mind.state] ?? 'Not answering')) ||
          (plan?.on &&
            plan.state &&
            (plan.state === 'refused' ? refusedBy(name) : (FOUND[plan.state] ?? 'Not answering'))));
  const address =
    chatgpt?.email ||
    (mind?.on && (mind.email || mind.name)) ||
    (plan?.on && (plan.plan_name ? `${plan.plan_name} plan` : plan.email)) ||
    (subOn ? 'Subscription' : 'Not signed in');
  const both = !!(mind && plan);
  // (its tool to install is not a sign-in to ask for: that button says so itself)
  const asks = plan?.needed === false ? missing.filter((which) => which !== 'plan') : missing;
  // (one its provider does not let in is never asked for the same sign-in again)
  const signWord = (which: string) =>
    which === 'mind' && mind?.state === 'refused' ? 'Use another account' : 'Sign in';
  const ask =
    next &&
    asks.includes(next) &&
    signWord(next) === 'Sign in' &&
    (both
      ? asks.length === 2
        ? next === 'mind'
          ? 'Sign in for chat, then for Workers'
          : 'Sign in for Workers, then for chat'
        : `Sign in for ${speaks && next === 'plan' ? 'voice and ' : ''}${WHICH[next]}${subOn ? ' too' : ''}`
      : subOn
        ? 'Sign in again'
        : '');
  const off =
    subOn && !subUse && subRoles.length ? `Off, still chosen for ${subRoles.join(', ')}` : '';
  const signLabel = (which: Sub) => (both ? `Sign in for ${WHICH[which]}` : `Sign in to ${name}`);
  const signIn = (which: Sub) => (
    <button
      type="button"
      className="vs-act"
      aria-label={signLabel(which)}
      disabled={asked === (which === 'mind' ? mind?.id : plan?.id)}
      onClick={() => start(which)}
    >
      {signWord(which)}
    </button>
  );
  // (its page was closed or lost: a press opens it again, as in setup, but not while the first is still on its way)
  const finish = (again: () => void) => (
    <button
      type="button"
      className="vs-act"
      aria-label={`Finish in browser, open the ${name} sign-in again`}
      onClick={() => {
        if (Date.now() - opened.current <= 3000) return;
        opened.current = Date.now();
        again();
      }}
    >
      Finish in browser
    </button>
  );
  const check = account.setupCheck;
  const again = check?.action === 'retry';
  const retry =
    mind?.on && mind.use && (planRetry(mind.state) || again)
      ? mind.id
      : plan?.id === 'claude' && plan.on && plan.use && (planRetry(plan.state) || again)
        ? 'claude-code'
        : '';
  const planActs = companion ? (
    next && !mind?.pending && !plan?.signing_in && <OnMac />
  ) : mind?.setup?.url ? (
    <>
      <a className="vs-act" href={mind.setup.url} target="_blank" rel="noreferrer">
        {mind.setup.code || 'Finish in your browser'}
      </a>
      <button
        type="button"
        className="vs-x"
        aria-label="Cancel this sign-in"
        title="Cancel"
        onClick={() => save({ sign_in_cancel: mind.id })}
      >
        <X />
      </button>
    </>
  ) : chatgpt?.pending ? (
    <>
      <button
        className="vs-co-link"
        type="button"
        onClick={() => {
          setFollow(false);
          void save({ chatgpt: { action: 'cancel' } });
        }}
      >
        Cancel
      </button>
      {finish(() => save({ chatgpt: { action: 'again' } }))}
    </>
  ) : plan && next === 'plan' && (waiting || plan.signing_in) ? (
    <>
      {plan.id === 'claude' && (
        <button
          className="vs-co-link"
          type="button"
          onClick={() => save({ sign_in_cancel: plan.id })}
        >
          Cancel
        </button>
      )}
      {finish(() => connect(plan.id))}
    </>
  ) : (
    <>
      {retry && (
        <button type="button" className="vs-act" onClick={() => save({ retry_plan: retry })}>
          Try again
        </button>
      )}
      {chatgpt?.state === 'limited' && chatgpt.usage && (
        <a className="vs-co-link" target="_blank" rel="noreferrer" href={chatgpt.usage}>
          ChatGPT Usage
        </a>
      )}
      {chatgpt?.on && !connecting && (chatgpt.state !== 'refused' || next === 'plan') && (
        <button className="vs-co-link" type="button" onClick={another}>
          Use another account
        </button>
      )}
      {next === 'plan' && install ? install : next && signIn(next)}
    </>
  );
  const browser = key.browser; // (made in the browser: nothing to paste)
  const refused = key.on && keyRefused(key);
  const keyWord = refused
    ? browser
      ? 'No longer connected'
      : 'Pay per use · Last attempt refused'
    : key.on && key.state
      ? outOfCredit(account)
        ? 'Used up'
        : (FOUND[key.state] ?? 'Not answering')
      : key.on && !key.use && roles.key.length
        ? `Off, still chosen for ${roles.key.join(', ')}`
        : 'Pay per use';
  const reviewRoles = review === 'key' ? roles.key : subRoles;
  const reviewTarget =
    roles.targets[
      review === 'sub' ? (active ?? (roles.mind.length ? 'mind' : 'plan')) : (review ?? 'key')
    ];
  // The order of this subscription's sign-ins ("" this Mac's own, else an added account's id), held here while they drag
  // (the page looks every two seconds) and kept on the server when they let go, or at each key press.
  const ownListed = !!plan && !plan.removed;
  // (her chat's own sign-in where no ChatGPT stands for it, Grok's: its address first, else its name)
  const ownKept = !chatgpt && !!mind?.on;
  const ownLabel = plan?.email || (ownKept && (mind?.email || mind?.name)) || `${name} on this Mac`;
  // (the line names her chat's own sign-in when this Mac's Codex is on another account, her Workers': never that one as
  // if it were her chat's)
  const chatLabel =
    chatgpt?.email && plan?.email && chatgpt.email !== plan.email
      ? chatgpt.email
      : companion && chatgpt?.on
        ? name // (a phone is not told which account it is, so not that it is this Mac's either)
        : ownLabel;
  // Its second line, as every sign-in's: its plan if known, then how much is left; nothing known, "Signed in" (a problem
  // is said on its own line instead). A ChatGPT sign-in named by its company says its address here.
  const second = chatgpt?.checking
    ? ''
    : linked
      ? [chatgpt.plan, plan?.line].filter(Boolean).join(' · ')
      : plan?.on
        ? planLine(plan.plan_name || plan.job_plan_name, plan.line) ||
          (chatgpt?.email && chatgpt.email !== chatLabel ? chatgpt.email : '') ||
          (problem ? '' : 'Signed in')
        : address;
  const present = [...(ownListed ? [''] : []), ...(plan?.accounts ?? []).map((x) => x.id)];
  const given = (plan?.order ?? []).filter((id) => present.includes(id));
  const serverIds = [...given, ...present.filter((id) => !given.includes(id))];
  const [ids, setIds] = useState(serverIds);
  const dragging = useRef(false);
  const handles = useRef<Record<string, HTMLButtonElement | null>>({});
  const [focusing, setFocusing] = useState<string>();
  const serverKey = JSON.stringify(serverIds);
  useEffect(() => {
    if (!dragging.current) setIds(JSON.parse(serverKey));
  }, [serverKey]);
  useEffect(() => {
    if (focusing !== undefined) handles.current[focusing]?.focus();
  }, [focusing, ids]);
  const keepOrder = (order: string[]) =>
    save({ accounts_order: { id: account.id, order } }, (s) => ({
      ...s,
      accounts: s.accounts.map((a) =>
        a.id !== account.id || !a.plan ? a : { ...a, plan: { ...a.plan, order } }
      ),
    }));
  const dropped = () => {
    dragging.current = false;
    setIds((now) => {
      if (JSON.stringify(now) !== serverKey) keepOrder(now);
      return now;
    });
  };
  const move = (id: string, by: number) => {
    const from = ids.indexOf(id);
    const to = from + by;
    if (from < 0 || to < 0 || to >= ids.length) return;
    const now = [...ids];
    now.splice(to, 0, ...now.splice(from, 1));
    setIds(now);
    setFocusing(id);
    keepOrder(now);
  };
  const signing =
    !!next && GONE.has(account[next]?.state ?? '') && !mind?.setup?.url && !chatgpt?.pending;
  const lineOf = signing ? problem || said || ask || second : '';
  // (its chat's sign-in works: its one switch is there, though its Workers' own is still to make)
  const chatReady = !!mind?.on && !missing.includes('mind');
  // Remove takes it out of her list, and ends the ChatGPT sign-in Viventium made for her chat; the sign-in of the app on
  // this Mac is never touched, only no longer used. It says what stops using it.
  const chatgptKept = !!chatgpt && (chatgpt.on || chatgpt.state === 'scope_missing');
  const removable = !companion && ((ownListed && !!plan?.on) || chatgptKept || ownKept);
  const leaving = stays ? roles.mind : subRoles; // (her Workers keep this Mac's: only what runs on her chat's own)
  const users =
    leaving.length > 1
      ? `${leaving.slice(0, -1).join(', ')} and ${leaving[leaving.length - 1]}`
      : leaving[0];
  const stopping = users
    ? `${users} will no longer use it`
    : stays
      ? ''
      : 'Viventium AI stops using it';
  const ending = chatgptKept
    ? 'Viventium AI ends the ChatGPT sign-in it made'
    : ownKept
      ? `Viventium AI ends the ${name} sign-in it made`
      : '';
  const removeSaid =
    `Remove ${ownLabel}? ${[stopping, ending].filter(Boolean).join(', and ')}.` +
    (ownListed && plan?.on && !ownKept ? ` You stay signed in to ${name} on this Mac.` : '');
  // (this Mac's own sign-in of a company with a subscription; none for a key alone)
  const ownLine = (mind || plan) && (
    <>
      {paused && (
        <div className="vs-co-line" data-route={account[paused]!.id}>
          <span className="vs-co-what">Off for {WHICH[paused]}</span>
          <Switch
            label={`Use your ${name} subscription for ${WHICH[paused]}`}
            on={false}
            onChange={(on) => set(paused, on)}
          />
        </div>
      )}
      <div
        className="vs-co-line"
        data-route={active ? account[active]!.id : (next === 'plan' || !mind ? plan! : mind).id}
        data-also={both && !active ? (next === 'plan' ? mind!.id : plan!.id) : undefined}
      >
        <span className="vs-co-what">
          <span className="vs-name">{chatLabel}</span>
          {active && <small className="vs-hint">On for {WHICH[active]}</small>}
          {signing && lineOf && (
            <small className={problem || said ? 'vs-warn' : 'vs-hint'}>{lineOf}</small>
          )}
          {!signing && second && <small className="vs-hint">{second}</small>}
          {!account.advice && check?.sentence && (!check.done || !problem) && (
            <small className={check.done ? 'vs-hint' : 'vs-warn'}>{check.sentence}</small>
          )}
          {mind?.setup?.url && (
            <small className="vs-hint">Approve it in your browser with this code.</small>
          )}
          {companion && mind?.pending && <small className="vs-hint">Signing in</small>}
          {!signing && problem && <small className="vs-warn">{problem}</small>}
          {!signing && said && <small className="vs-warn">{said}</small>}
          {!signing && ask && !mind?.setup?.url && !chatgpt?.pending && (
            <small className="vs-hint">{ask}</small>
          )}
          {!signing && off && <small className="vs-hint">{off}</small>}
          {plan?.on && plan.use && chatLabel === ownLabel && <Brings names={plan.brings} />}
        </span>
        <span className="vs-co-acts">{planActs}</span>
        {subOn && (!signing || chatReady) && (
          <Switch
            label={`Use your ${name} subscription` + (active ? ` for ${WHICH[active]}` : '')}
            on={subUse}
            onChange={(on) => turn('sub', on)}
          />
        )}
        {removable && (
          <button
            type="button"
            className="vs-x"
            aria-label={`Remove ${ownLabel}`}
            title="Remove"
            onClick={() =>
              stays && !chatgptKept && !ownKept ? setWhy(stays) : setRemovingOwn(true)
            }
          >
            <X />
          </button>
        )}
      </div>
      {why && <Stays why={why} close={() => setWhy('')} />}
      {removingOwn && (
        <Removing
          label={ownLabel}
          said={removeSaid}
          cancel={() => setRemovingOwn(false)}
          remove={async () => {
            setRemovingOwn(false);
            onRemove();
            const listed = ownListed && !!plan?.on && !stays && !ownKept; // (Grok's Workers run on that same sign-in)
            // (the whole row goes at the press; a refusal of either puts it back. While its chat sign-in is being ended,
            // signing in again starts a new one, and Add account does not offer yet what is about to go)
            const gone = (s: Settings, ending = false): Settings => ({
              ...s,
              accounts: s.accounts.map((a) =>
                a.id !== account.id
                  ? a
                  : {
                      ...a,
                      mind:
                        a.mind && (chatgptKept || ownKept)
                          ? { ...a.mind, on: false, state: 'revoked', reconnect: '' }
                          : a.mind,
                      plan:
                        a.plan && listed
                          ? { ...a.plan, removed: true, use: false, on: !ending && a.plan.on }
                          : a.plan,
                    }
              ),
            });
            if (
              chatgptKept &&
              !(await save({ chatgpt: { action: 'disconnect' } }, (s) => gone(s, true)))
            )
              return;
            if (ownKept && !(await save({ grok: { action: 'disconnect' } }, (s) => gone(s, true))))
              return;
            if (listed) save({ remove_account: { id: account.id, account: '' } }, (s) => gone(s));
          }}
        />
      )}
      {chatgpt && (
        <Expand open={connecting && !chatgpt.pending}>
          <div className="vs-account-form">
            <div className="vs-kv">
              {!!chatgpt.registrations?.length && (
                <select
                  aria-label="ChatGPT account"
                  value={registration}
                  onChange={(event) => setRegistration(event.target.value)}
                >
                  {chatgpt.registrations.map((row) => (
                    <option key={row.account} value={row.account}>
                      {[row.workspace, row.email].filter(Boolean).join(' · ') || 'ChatGPT account'}
                    </option>
                  ))}
                  <option value="">Use another account</option>
                </select>
              )}
              <div className="vs-account-actions">
                <button
                  className="vs-act"
                  type="button"
                  onClick={async () => {
                    opened.current = Date.now();
                    if (
                      await save({
                        chatgpt: { action: 'connect', account: registration || undefined },
                      })
                    )
                      setConnecting(false);
                  }}
                >
                  Continue with ChatGPT
                </button>
                <button
                  className="vs-act"
                  type="button"
                  data-quiet="true"
                  onClick={() => setConnecting(false)}
                >
                  Cancel
                </button>
              </div>
            </div>
          </div>
        </Expand>
      )}
    </>
  );
  const more = `account-${account.id}-more`;
  return (
    <div className="vs-co" id={`account-${account.id}`}>
      <div className="vs-co-head">
        <button
          type="button"
          className="vs-co-open"
          aria-expanded={open}
          aria-controls={open ? more : undefined}
          onClick={() => onOpen(!open)}
        >
          <Disc mark={account.mark} />
          <span className="vs-co-name">{name}</span>
          <span className="vs-co-state" data-warn={closed.warn || undefined}>
            {closed.word || (companion && closed.act && 'Set up on Mac')}
          </span>
          <ChevronRight className="vs-co-arrow" aria-hidden="true" />
        </button>
        {companion ? null : !open && closed.act && browser ? (
          <span className="vs-co-go">
            <Connect account={account} />
          </span>
        ) : !open && closed.act === 'plan' && install ? (
          <span className="vs-co-go">{install}</span>
        ) : (
          !open &&
          closed.act && (
            <button
              type="button"
              className="vs-act vs-co-go"
              aria-label={
                closed.act === 'add'
                  ? `Add key for ${keyName}`
                  : closed.act === 'replace'
                    ? `Replace key for ${keyName}`
                    : jobs
                      ? `Sign in for Workers with ${name}`
                      : both
                        ? `Sign in to ${name} for ${WHICH[closed.act]}`
                        : `Sign in to ${name}`
              }
              disabled={
                !!asked &&
                (closed.act === 'mind' || closed.act === 'plan') &&
                asked === account[closed.act]?.id
              }
              onClick={go}
            >
              {closed.act === 'add'
                ? 'Add key'
                : closed.act === 'replace'
                  ? 'Replace key'
                  : jobs
                    ? 'Sign in for Workers'
                    : signWord(closed.act)}
            </button>
          )
        )}
      </div>
      <Expand open={open}>
        <div className="vs-co-more" id={more}>
          {!ownListed && mind && ownLine}
          {ids.length > 0 && (
            <Reorder.Group
              as="ul"
              axis="y"
              values={ids}
              onReorder={(now: string[]) => {
                dragging.current = true;
                setIds(now);
              }}
              className="vs-co-subs"
              aria-label={`${name} subscriptions`}
            >
              {ids.map((id, at) => {
                const added = plan?.accounts.find((x) => x.id === id);
                return (
                  <Sub
                    key={id || 'own'}
                    id={id}
                    name={name}
                    label={id ? added?.email || added?.label || '' : ownLabel}
                    at={at}
                    count={ids.length}
                    move={move}
                    dropped={dropped}
                    handle={(key, el) => {
                      handles.current[key] = el;
                    }}
                  >
                    {id
                      ? added && (
                          <AddedLine
                            account={account}
                            added={added}
                            onRemove={onRemove}
                            save={save}
                          />
                        )
                      : ownLine}
                  </Sub>
                );
              })}
            </Reorder.Group>
          )}
          {account.credit && (
            <div className="vs-co-line" data-route="credit">
              <span className="vs-co-what">
                <span className="vs-name">Monthly API credit</span>
                <small className="vs-hint">
                  Comes with your {account.credit.plan} plan · claimed once at OpenAI
                </small>
              </span>
              <span className="vs-co-acts">
                <a
                  className="vs-co-link"
                  aria-label={`Claim your monthly API credit at ${account.name}`}
                  href={account.credit.url}
                  target="_blank"
                  rel="noreferrer"
                >
                  Claim
                </a>
              </span>
            </div>
          )}
          <div className="vs-co-line" data-route="key">
            <span className="vs-co-what">
              <span className="vs-name">
                {browser ? `Your credit at ${account.name}` : 'API key'}
              </span>
              <small className={refused || (key.on && key.state) ? 'vs-warn' : 'vs-hint'}>
                {key.advice || keyWord}
              </small>
            </span>
            <span className="vs-co-acts">
              {companion && (!key.on || refused) && <OnMac />}
              {!companion && browser && (!key.on || refused) && <Connect account={account} />}
              {!companion && outOfCredit(account) && <AddCredit />}
              {keyOpen && key.page && (
                <a
                  className="vs-co-link"
                  aria-label={`Get an API key at ${account.name}`}
                  href={key.page}
                  target="_blank"
                  rel="noreferrer"
                >
                  Get a key
                </a>
              )}
              {!companion && !browser && !keyOpen && (
                <button
                  type="button"
                  className={key.on ? 'vs-co-link' : 'vs-act'}
                  aria-label={key.on ? 'Replace key' : 'Add key'}
                  onClick={() => setKeyOpen(true)}
                >
                  {key.on ? 'Replace' : 'Add'}
                </button>
              )}
            </span>
            {key.on && (
              <span data-refused={refused || undefined}>
                <Switch
                  label={`Use your ${keyName} API key${refused ? ' · Last attempt refused' : ''}`}
                  on={key.use}
                  onChange={(on) => turn('key', on)}
                />
              </span>
            )}
          </div>
          <Expand open={keyOpen}>
            <form
              data-route="key-field"
              className="vs-keyform"
              onSubmit={(e) => {
                e.preventDefault();
                keep(value);
              }}
            >
              <input
                className="vs-input"
                type="password"
                ref={keyInput}
                aria-invalid={!!keyError}
                readOnly={keeping}
                autoComplete="off"
                autoFocus
                aria-label={`Your ${account.name} API key`}
                placeholder="Paste API key"
                value={value}
                onChange={(e) => {
                  setKeyError('');
                  setValue(e.target.value);
                }}
                onPaste={(e) => {
                  const pasted = e.clipboardData.getData('text');
                  if (!account.key.on && pasted.trim().length >= 16) {
                    e.preventDefault();
                    keep(pasted);
                  }
                }}
              />
              <button
                type="submit"
                disabled={keeping}
                className={account.key.on ? 'vs-act' : 'vs-play'}
                aria-label={account.key.on ? 'Replace this key' : 'Keep this key'}
              >
                {account.key.on ? 'Replace' : <ArrowRight />}
              </button>
              <button
                type="button"
                className="vs-x"
                aria-label="Cancel API key"
                disabled={keeping}
                onClick={() => {
                  setKeyError('');
                  setValue('');
                  setKeyOpen(false);
                }}
              >
                <X />
              </button>
            </form>
            {keyError && (
              <p className="vs-warn" role="alert">
                {keyError}
              </p>
            )}
          </Expand>
          {review && (
            <div className="vs-plan-copy vs-confirm" role="group" aria-label="Review connection">
              <span className="vs-kv" role="status">
                {review === 'key' ? 'Pay per use' : 'Plan'} · {reviewRoles.join(' · ')}
                <span className="vs-hint">
                  These choices may stop working. Choose a replacement first.
                </span>
              </span>
              <a
                href={'#' + (reviewTarget ?? 'brain')}
                className="vs-choose-model"
                onClick={() => setReview(undefined)}
              >
                Show choices
              </a>
              <button
                type="button"
                className="vs-act"
                autoFocus
                onClick={() => setReview(undefined)}
              >
                Cancel
              </button>
              <button
                type="button"
                className="vs-act"
                data-quiet="true"
                onClick={() => turn(review, false, true)}
              >
                Turn off anyway
              </button>
            </div>
          )}
        </div>
      </Expand>
    </div>
  );
}

export function System({ settings, save }: { settings: Settings; save: Save; saving?: boolean }) {
  // Show the latest press immediately, but only the Mac's answer can change either device's cache.
  const [preview, setPreview] = useState<Settings['palette']>();
  const latest = useRef(0);
  const pickPalette = async (palette: Settings['palette']) => {
    const press = ++latest.current;
    setPreview(palette);
    await save({ palette });
    if (latest.current === press) setPreview(undefined);
  };
  const [adding, setAdding] = useState(false);
  const [open, setOpen] = useState<string>();
  // (a company not connected yet, chosen under Add account or called from elsewhere: shown while you set it up)
  const [picked, setPicked] = useState<string[]>([]);
  useEffect(() => {
    // Another part of the page calls a company (Brain's "Needs your key", a link to #account-…): its row opens.
    const called = (event: Event) => {
      const id = (event as CustomEvent<string>).detail;
      setPicked([id]);
      setOpen(id);
    };
    window.addEventListener(OPEN_ACCOUNT, called);
    return () => window.removeEventListener(OPEN_ACCOUNT, called);
  }, []);
  const row = (name: 'login' | 'menubar' | 'update_count', title: string, detail?: string) => (
    <label className="vs-toggle">
      <Switch
        label={title}
        on={settings.system[name] === true}
        onChange={(on) =>
          save({ [name]: on }, (s) => ({ ...s, system: { ...s.system, [name]: on } }))
        }
      />
      <span className="vs-words">
        <span className="vs-name">{title}</span>
        {detail && <span className="vs-sub">{detail}</span>}
      </span>
    </label>
  );
  const parts = { talk: settings.parts.talk.name, listen: settings.parts.listen.name };
  const listed = settings.accounts.map((account) => ({
    account,
    roles: connectionUses(settings, account),
  }));
  const shown = listed.filter(
    ({ account, roles }) =>
      picked.includes(account.id) || connected(account, roles) || firstChat(account)
  );
  // (a company whose own sign-in was removed is offered back below, not set up again from here)
  const hidden = listed
    .filter((one) => !shown.includes(one) && !one.account.plan?.removed)
    .map(({ account }) => account);
  // (another account of a company whose subscription is signed in here: for her Workers, xPerfect's own sign-in)
  const more = settings.accounts.filter((a) => a.plan?.on);
  // One row open at a time. A company not connected stays only while its row is open: closed with nothing kept, it is
  // back under Add account.
  const openOne = (id: string, now: boolean) => {
    setOpen(now ? id : undefined);
    setPicked(now ? [id] : []);
  };
  return (
    <Pane title="Accounts" id="accounts">
      <div className="vs-accounts">
        {shown.map(({ account, roles }) => (
          <Company
            key={account.id}
            account={account}
            answered={
              !!account.product &&
              account.product === settings.last_mind?.provider &&
              (settings.last_mind.seen ?? 0) >=
                Math.max(
                  settings.backup_seen ?? 0,
                  account.failed_at ?? 0,
                  account.setupCheck?.failed_at ?? 0
                )
            }
            roles={roles}
            parts={parts}
            speaks={[...settings.parts.talk.options, ...settings.parts.listen.options].some(
              (o) => o.needs === `signin:${account.plan?.id}`
            )}
            open={open === account.id}
            onOpen={(now) => openOne(account.id, now)}
            onRemove={() => setPicked([])}
            save={save}
          />
        ))}
      </div>
      {settings.companion && !shown.length && <OnMac />}
      {!settings.companion && (hidden.length > 0 || more.length > 0) && (
        <button
          type="button"
          className="vs-co-add"
          aria-expanded={adding}
          onClick={() => setAdding(!adding)}
        >
          <Plus size={16} aria-hidden="true" />
          Add account
        </button>
      )}
      <Expand open={adding}>
        <div className="vs-co-adding" role="group" aria-label="Add account">
          {hidden.map((a) => (
            <button
              key={a.id}
              type="button"
              className="vs-co-pick"
              onClick={() => {
                setAdding(false);
                setPicked([a.id]);
                setOpen(a.id);
              }}
            >
              <Disc mark={a.mark} />
              <span className="vs-name">{a.product || a.name}</span>
            </button>
          ))}
          {more.length > 0 && <span className="vs-hint">Another account for your Workers</span>}
          {more.map((a) => {
            const product = a.product || a.name;
            const another = () => {
              setAdding(false);
              openOne(a.id, true);
              save({ add_account: { id: a.id } });
            };
            // This Mac's own sign-in, removed before: back with one press, nothing to sign in again.
            return a.plan?.removed ? (
              <div key={a.id} className="vs-co-back">
                <button
                  type="button"
                  className="vs-co-pick"
                  onClick={() => {
                    setAdding(false);
                    setPicked([a.id]);
                    setOpen(a.id);
                    save({ add_back: { id: a.id } }, (s) => ({
                      ...s,
                      accounts: s.accounts.map((x) =>
                        x.id !== a.id || !x.plan
                          ? x
                          : { ...x, plan: { ...x.plan, removed: false, use: true } }
                      ),
                    }));
                  }}
                >
                  <Disc mark={a.mark} />
                  <span className="vs-name">
                    {a.plan.email || `${product} on this Mac`}, already signed in on this Mac
                  </span>
                </button>
                <button
                  type="button"
                  className="vs-co-pick"
                  aria-label={`Sign in with another ${product} account`}
                  onClick={another}
                >
                  <Disc mark={a.mark} />
                  <span className="vs-name">Sign in with another account</span>
                </button>
              </div>
            ) : (
              <button key={a.id} type="button" className="vs-co-pick" onClick={another}>
                <Disc mark={a.mark} />
                <span className="vs-name">Another {product} account</span>
              </button>
            );
          })}
        </div>
      </Expand>
      {!settings.companion && (
        <div id="system" className="vs-system">
          <div id="this-mac">
            <div className="vs-col-head">
              <span className="vs-h3">This Mac</span>
            </div>
            {settings.system.update && (
              <div role="status">
                <p>Viventium AI · {settings.system.update.version}</p>
                {settings.system.update.reason && <p>{settings.system.update.reason}</p>}
              </div>
            )}
            <div className="vs-toggles">
              {row('menubar', 'Show in the menu bar')}
              {row('login', 'Open at login')}
              {settings.system.update_count !== undefined &&
                row(
                  'update_count',
                  'Share a daily count',
                  'Once a day: this version, and roughly how long since the last count. No ID.'
                )}
              {/* (only what macOS was told no to; the press makes macOS ask again) */}
              {settings.system.refused?.map(({ id, asking }) => (
                <div key={id} className="vs-toggle">
                  <button
                    type="button"
                    className="vs-act"
                    aria-label={`Allow: ${REFUSED[id]}`}
                    disabled={asking}
                    onClick={() => save({ allow: id })}
                  >
                    Allow
                  </button>
                  <span className="vs-name">{REFUSED[id]}</span>
                </div>
              ))}
              {macApp() && (
                <div className="vs-toggle">
                  <button
                    type="button"
                    className="vs-act"
                    data-quiet="true"
                    onClick={() => macApp()?.postMessage('report')}
                  >
                    Save a report
                  </button>
                  <span className="vs-sub">
                    Includes app and extension names and two days of activity times. Your words stay
                    out.
                  </span>
                </div>
              )}
            </div>
            {/* macOS asks once before a background program may read Documents, Desktop or Downloads */}
            <Expand open={settings.system.blocked}>
              <p className="vs-blocked" role="status">
                <span>
                  macOS is asking whether Viventium AI may read its own folder. Until you allow it,
                  Viventium AI cannot start by itself.
                </span>
                <button type="button" className="vs-act" onClick={() => save({ show: 'privacy' })}>
                  Show me where
                </button>
              </p>
            </Expand>
            {/* (the files you sent are kept and removed as before: their part of the page is hidden) */}
          </div>
        </div>
      )}
      <div id="theme" className="vs-theme">
        <h3 className="vs-h3">Theme</h3>
        <div className="vs-palettes" role="group" aria-label="Theme">
          {PALETTES.map((palette) => (
            <button
              key={palette}
              type="button"
              data-color={palette}
              aria-pressed={(preview ?? settings.palette ?? 'sand') === palette}
              onClick={() => pickPalette(palette)}
            >
              {palette[0].toUpperCase() + palette.slice(1)}
              <Check aria-hidden="true" size={18} strokeWidth={2.35} />
            </button>
          ))}
        </div>
      </div>
    </Pane>
  );
}
