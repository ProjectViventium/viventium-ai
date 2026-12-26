'use client';

import { type ReactNode, useId, useRef, useState } from 'react';
import { ChevronDown, Clapperboard, Image as ImageIcon } from 'lucide-react';
import type { Account, Change, Option, Settings, Where } from '../lib/api';
import { refusedKey } from '../lib/needed';
import { AddCredit, Connect, outOfCredit } from './connect';
import { Check, Disc, Expand, GroupHead, Play, Segmented, useChoiceKeys } from './glass';
import { Install } from './install';
import { VoiceName, Voices, voiceOf } from './voices';

// What every table of choices on the page shares: groups named once (pay as you go, your subscription, this
// Mac), one option's plain facts, its thinking effort, and where to go when it still needs a key or a sign-in.

export type Save = (change: Change, now?: (s: Settings) => Settings) => Promise<boolean>;

export const ORDER: Where[] = ['key', 'plan', 'mac']; // online first, this Mac last, the same in every table

export function Effort({
  option,
  value,
  names,
  onChange,
}: {
  option: Option;
  value: string;
  names: Record<string, string>;
  onChange: (level: string) => void;
}) {
  if (!option.efforts?.length) return null;
  return (
    <span className="vs-effort">
      <span className="vs-effort-name">Thinking effort</span>
      <Segmented
        label={`Thinking effort for ${option.model}`}
        size="sm"
        value={value}
        options={option.efforts.map((id) => ({ id, name: names[id] ?? id }))}
        onChange={onChange}
      />
    </span>
  );
}

// "Speed and smarts": two plain words in colour, with the time measured here when there is one.
const TONE = {
  fast: 'good',
  ok: 'mid',
  slow: 'low',
  smart: 'good',
  balanced: 'mid',
  simple: 'low',
} as const;
export function Bench({ option, settings }: { option: Option; settings: Settings }) {
  return (
    <span className="vs-tags">
      {option.pick && (
        <span className="vs-tag" data-tone="pick">
          Recommended
        </span>
      )}
      {option.speed && (
        <span className="vs-tag" data-tone={TONE[option.speed]}>
          {settings.speed[option.speed]}
          {option.timed ? ` · ${option.timed}` : ''}
        </span>
      )}
      {option.smart && (
        <span className="vs-tag" data-tone={TONE[option.smart]}>
          {settings.smart[option.smart]}
        </span>
      )}
      {option.decides !== undefined && (
        <span
          className="vs-tag"
          data-tone={option.decides ? 'good' : 'mid'}
          title={
            option.decides
              ? 'It decides itself when work goes to a Worker.'
              : 'A quick check beside it decides when work goes to a Worker.'
          }
        >
          {option.decides ? 'Decides itself' : 'With a quick check'}
        </span>
      )}
    </span>
  );
}

// Where a part of the page rests: its place in the layout, which no scale or other transform moves. (scrollIntoView
// reads the part as it is drawn. When Settings is opened at a part, the column may still be coming in, scaled
// (settings.css vs-together), and a jump read then came to rest some pixels above the window.)
const topOf = (el: HTMLElement) => {
  let top = 0;
  for (let at: HTMLElement | null = el; at; at = at.offsetParent as HTMLElement | null)
    top += at.offsetTop;
  return top;
};
export function restsAt(el: HTMLElement) {
  const bar =
    document.querySelector('.vx-toolbar, .vs-phone-jump')?.getBoundingClientRect().height ?? 0;
  if (el.id !== 'soulface') return Math.max(0, topOf(el) - bar - 12);
  // Centre the whole picker with its card's title and switch. Leave room to scroll on, even in a tall window.
  const top = topOf(el.closest<HTMLElement>('.vs-pane') ?? el);
  const middle = (window.innerHeight - (topOf(el) + el.offsetHeight - top)) / 2;
  const end = document.documentElement.scrollHeight - window.innerHeight;
  return Math.max(0, Math.min(top - Math.max(bar + 12, middle), end - bar - 12));
}

// A company's row in Accounts is called open by this (components/system.tsx): from Brain, or a link to #account-….
export const OPEN_ACCOUNT = 'vs-open-account';

// A person who has started to move the page (a wheel, a touch, a key that scrolls) is never moved by Settings arriving
// at an account after that.
let moved = false;
if (typeof window !== 'undefined') {
  const scrolls = new Set(['ArrowDown', 'ArrowUp', 'PageDown', 'PageUp', 'Home', 'End', ' ']);
  const mark = (e: Event) => {
    if (!(e instanceof KeyboardEvent) || scrolls.has(e.key)) moved = true;
  };
  for (const name of ['wheel', 'touchmove', 'keydown'])
    window.addEventListener(name, mark, { capture: true, passive: true });
}

// A choice that cannot run yet says so in two words and points at the one place accounts are kept (Accounts): its
// company's row opens there, and once it is drawn the line it needs takes the focus. arriving: Settings was opened at
// it (a link from another page, a reload), not called from this page. off: all it needs is its switch.
export function goToAccount(id?: string, route?: string, arriving = false, off = false) {
  if (!id) return land(undefined, undefined, arriving);
  window.dispatchEvent(new CustomEvent(OPEN_ACCOUNT, { detail: id }));
  requestAnimationFrame(() => requestAnimationFrame(() => land(id, route, arriving, off)));
}

function land(id?: string, route?: string, arriving = false, off = false) {
  const el = document.getElementById(id ? `account-${id}` : 'accounts');
  if (!el) {
    window.location.assign(`/settings#${id ? `account-${id}` : 'accounts'}`);
    return;
  }
  const row =
    route &&
    Array.from(el.querySelectorAll<HTMLElement>('[data-route]')).find(
      (r) => r.dataset.route === route || r.dataset.also === route
    );
  const target = row || el;
  el.setAttribute('data-called', 'true');
  target.setAttribute('data-called', 'true');
  if (id) {
    const focus = target.matches('button, input')
      ? target
      : (off && target.querySelector<HTMLElement>('[role=switch]')) ||
        target.querySelector<HTMLElement>('.vs-keyform input') ||
        (row && target.querySelector<HTMLElement>('.vs-act:not(:disabled)')) || // (before "Use another account")
        target.querySelector<HTMLElement>('button:not(:disabled), a[href]');
    focus?.focus({ preventScroll: true });
  }
  // Arriving, at once: a smooth scroll is cut short there. The row opening as the page comes in is measured by motion
  // (its height to auto), which puts the page back where it read it (window.scrollTo), and the page stayed at its top
  // (recorded). An instant jump is read back where it landed.
  const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (!(arriving && moved)) {
    // (a person already moving the page stays where they take it)
    if (id)
      target.scrollIntoView({
        block: 'center',
        behavior: reduce || arriving ? 'instant' : 'smooth',
      });
    else window.scrollTo({ top: restsAt(el), behavior: 'instant' });
  }
  window.setTimeout(() => {
    el.removeAttribute('data-called');
    target.removeAttribute('data-called');
  }, 2400);
}

// Where a press on an AI that cannot run yet leads (nowhere for one that installs right there; on a phone only to one
// that is turned off: the rest is set up on the Mac).
export function toItsAccount(option: Option, refused?: boolean, off = false) {
  if ((!option.needs && !refused) || option.needs === 'model' || (option.companion && !off)) return;
  const need = option.needs.slice(option.needs.indexOf(':') + 1);
  return () => goToAccount(option.account, option.where === 'key' ? 'key' : need, false, off);
}

// The line of its account that a sign-in belongs to, and whether what it needs is there and only turned off in Accounts.
const lineOf = (option: Option, account?: Account) =>
  [account?.mind, account?.plan].find(
    (l) => l?.id === option.needs.slice(option.needs.indexOf(':') + 1)
  );
export function turnedOff(option: Option, account?: Account) {
  if (option.needs.startsWith('key')) return !!account?.key.on && !account.key.use;
  const line = lineOf(option, account);
  return !!line?.on && !line.use && !(line === account?.plan && account?.plan?.removed);
}

// What it needs, in the words of its press; a tick's name says it too where only its company's first row shows the press.
export const askFor = (option: Option, refused?: boolean, off?: boolean) =>
  refused
    ? 'Review key'
    : off
      ? 'Off in Accounts'
      : option.needs.startsWith('key')
        ? 'Needs your key'
        : 'Needs your login';

// account: its company's, where the row may say that you are signed in there for chat and this asks for one more. off:
// what it needs is there and only turned off.
export function Missing({
  option,
  refused,
  account,
  off = turnedOff(option, account),
}: {
  option: Option;
  refused?: boolean;
  account?: Account;
  off?: boolean;
}) {
  if (!option.needs && !refused) return null;
  if (option.needs === 'model' && !option.companion) return <Install item={option.install} />; // one click gets it
  const line = lineOf(option, account);
  if (option.companion && (refused || !off)) return <span className="vs-hint">Set up on Mac</span>;
  const more = line === account?.plan && !line?.on && account?.mind?.on;
  return (
    <button
      type="button"
      className="vs-missing"
      data-link="true"
      data-long={(more && !off) || undefined}
      onClick={(e) => {
        e.stopPropagation();
        toItsAccount(option, refused, off)?.();
      }}
    >
      {!refused && !off && more && !option.needs.startsWith('key')
        ? `One more ${account!.product || account!.name} sign-in`
        : askFor(option, refused, off)}
    </button>
  );
}

const DRAWN_MARK: Record<string, React.ComponentType<{ strokeWidth?: number }>> = {
  image: ImageIcon,
  film: Clapperboard,
};
export function Mark({ mark, size }: { mark: string; size?: 'lg' | 'sm' }) {
  const Drawn = DRAWN_MARK[mark];
  if (!Drawn) return <Disc mark={mark} size={size} />;
  return (
    <span className="vs-disc" data-size={size} aria-hidden="true">
      <Drawn strokeWidth={1.7} />
    </span>
  );
}

// A row of a model that runs on this Mac carries its maker's own mark: Whisper is OpenAI's, as Parakeet is NVIDIA's.
const MAKER: Record<string, string> = { whisper: 'openai' };
const markOf = (o: Option) => MAKER[o.id] ?? o.mark;

// One option where only one may be chosen (ears, voice, photos, videos): what it is, in a few plain words; hear
// it; tick it. The whole tile is the control.
export function OptionTile({
  option,
  on,
  bench,
  settings,
  silent,
  onSilent,
  onChoose,
}: {
  option: Option;
  on: boolean;
  bench?: boolean;
  settings: Settings;
  silent: string;
  onSilent: (id: string) => void;
  onChoose: (voice?: string) => void;
}) {
  const refused = refusedKey(option, settings);
  const ready = !option.needs && !option.cannot;
  const account = settings.accounts.find((a) => a.id === option.account);
  const [few, setFew] = useState<string[] | null>(null); // (Grok's row: its voices open in it, the few shown first)
  const others = useId();
  const voice = voiceOf(option);
  const model = voice?.name ?? option.model;
  const name = option.title ? (voice?.name ?? option.title) : `${option.provider} ${model}`;
  const opens = ready && (option.voices?.length ?? 0) > 1;
  return (
    <div
      className="vs-opt"
      data-on={on}
      data-ready={ready}
      data-voices={opens || undefined}
      data-cannot={option.cannot}
      onClick={() => ready && !on && onChoose()}
    >
      <Mark mark={markOf(option)} />
      <span className="vs-opt-main">
        <span className="vs-opt-name">
          {opens ? (
            <VoiceName
              name={name}
              open={!!few}
              controls={others}
              onOpen={() =>
                setFew(few ? null : option.voices!.filter((v) => !v.more).map((v) => v.id))
              }
            />
          ) : (
            <span className="vs-name">{name}</span>
          )}
          {/* (one of this Mac's own is its name alone: which version of it says nothing to a person) */}
          {option.title && option.where !== 'mac' && (
            <span className="vs-sub">{option.detail}</span>
          )}
        </span>
        {bench ? (
          <Bench option={option} settings={settings} />
        ) : (
          <span className="vs-plain">
            {[
              ...(option.words ?? []),
              // (its key missing while it is chosen: its backup speaks, said only then)
              ...(on && option.backup_name
                ? [
                    option.needs
                      ? `Backup selected: ${option.backup_name}`
                      : `Backup: ${option.backup_name}`,
                  ]
                : []),
            ].join(' · ')}
          </span>
        )}
        {silent === option.id && (
          <small className="vs-warn" role="status">
            {name} could not be played just now.
          </small>
        )}
      </span>
      <span className="vs-opt-side">
        {option.sample && (
          <Play
            key={voice?.id}
            sample={voice?.sample ?? option.sample}
            by={voice && option.id}
            name={voice?.name ?? option.title ?? option.model}
            onSilent={(none) => onSilent(none ? option.id : '')}
          />
        )}
        {refused &&
          (account?.key.browser ? (
            <Connect account={account} row={option.id} />
          ) : (
            <Missing option={option} refused />
          ))}
        {on && !option.companion && outOfCredit(account) && <AddCredit />}
        {ready || option.cannot ? (
          <Check
            role="radio"
            on={on}
            disabled={option.cannot}
            label={[`${option.provider} ${model}`, ...((option.cannot && option.words) || [])].join(
              '. '
            )}
            onChange={() => !on && onChoose()}
          />
        ) : (
          !refused &&
          (account?.key.browser && !account.key.on ? (
            <Connect account={account} row={option.id} />
          ) : (
            <Missing option={option} account={account} />
          ))
        )}
      </span>
      {opens && (
        <Voices
          option={option}
          on={on}
          few={few}
          id={others}
          silent={silent}
          onSilent={onSilent}
          onPick={onChoose}
        />
      )}
    </div>
  );
}

// What works now, or is one click away on this Mac, stands in sight, and so does the one chosen and a key that was
// refused. The rest needs a key or a sign-in first.
const inSight = (o: Option, chosen: string, settings: Settings) =>
  !o.needs || o.where === 'mac' || o.id === chosen || refusedKey(o, settings);

// What needs a key or a sign-in first: one line that shows whose they are, and opens in place.
function Folded({
  label,
  options,
  settings,
  children,
}: {
  label: string;
  options: Option[];
  settings: Settings;
  children: ReactNode;
}) {
  const inside = useId();
  const marks = [...new Set(options.map(markOf))];
  const whose = [...new Set(options.map((o) => o.provider))].join(', ');
  // (a sign-in waiting for its answer in the browser stays in sight when the page is opened again)
  const waits = options.some(
    (o) => settings.accounts.find((a) => a.id === o.account)?.key.browser?.url
  );
  const [open, setOpen] = useState(waits);
  return (
    <>
      <button
        type="button"
        className="vs-more-btn vs-folded"
        aria-label={`${label}: ${whose}`}
        aria-expanded={open}
        aria-controls={open ? inside : undefined}
        onClick={() => setOpen(!open)}
      >
        <span className="vs-folded-marks" aria-hidden="true">
          {marks.map((mark) => (
            <Mark key={mark} mark={mark} size="sm" />
          ))}
        </span>
        {label}
        <ChevronDown aria-hidden="true" />
      </button>
      <Expand open={open}>
        <div id={inside}>{children}</div>
      </Expand>
    </>
  );
}

// Two lists side by side, each its own column (Listening and Talking; Photos and Videos), cut down the middle by one
// thin line. Each column has its own groups and rows. folds: what needs a key or a sign-in first goes behind this line.
export function Pair({
  left,
  right,
  settings,
  bench,
  folds,
  current,
}: {
  left: Column;
  right: Column;
  settings: Settings;
  bench?: boolean;
  folds?: string;
  current?: boolean; // (these settings are of now, not a view kept from an earlier visit)
}) {
  // A row once in sight stays there for this visit, also when its account is turned off below or another is chosen:
  // nothing moves away under the finger.
  const met = useRef(new Set<string>());
  // Whose recording was pressed and nothing came, until the next one is played or chosen: one for both lists.
  const [silent, setSilent] = useState('');
  const near = (c: Column) => {
    if (!folds) return c.options;
    const seen = c.options.filter((o) => met.current.has(o.id) || inSight(o, c.chosen, settings));
    if (current) seen.forEach((o) => met.current.add(o.id));
    if (!seen.length) return c.options; // (nothing works yet: nothing to put first)
    return [...seen.filter((o) => !o.cannot), ...seen.filter((o) => o.cannot)];
  };
  const keys = { left: useChoiceKeys<HTMLDivElement>(), right: useChoiceKeys<HTMLDivElement>() };
  const groups = (c: Column, options: Option[]) =>
    ORDER.filter((where) => options.some((o) => o.where === where)).map((where) => (
      <div key={where} className="vs-grp">
        <GroupHead where={where} place={settings.where[where]} />
        <div className="vs-pair-cell">
          {options
            .filter((o) => o.where === where)
            .map((option) => (
              <OptionTile
                key={option.id}
                option={option}
                on={option.id === c.chosen}
                bench={bench}
                settings={settings}
                silent={silent}
                onSilent={setSilent}
                onChoose={(voice) => {
                  setSilent('');
                  c.choose(option, voice);
                }}
              />
            ))}
        </div>
      </div>
    ));
  const column = (c: Column, side: 'left' | 'right') => {
    const seen = near(c);
    const rest = c.options.filter((o) => !seen.includes(o));
    return (
      <div
        className="vs-pair-col"
        role="radiogroup"
        aria-label={c.name}
        ref={keys[side].ref}
        onKeyDown={keys[side].onKeyDown}
      >
        <div className="vs-col-head">
          <span className="vs-h3">{c.name}</span>
          <span className="vs-hint">{c.hint}</span>
        </div>
        {groups(c, seen)}
        {folds && rest.length > 0 && (
          <Folded label={folds} options={rest} settings={settings}>
            {groups(c, rest)}
          </Folded>
        )}
      </div>
    );
  };
  return (
    <div className="vs-pair">
      {column(left, 'left')}
      <span className="vs-pair-split" aria-hidden="true" />
      {column(right, 'right')}
    </div>
  );
}
export type Column = {
  name: string;
  hint: string;
  options: Option[];
  chosen: string;
  choose: (option: Option, voice?: string) => void;
};
