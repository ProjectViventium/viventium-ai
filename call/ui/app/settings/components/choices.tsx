'use client';

import { useId, useState } from 'react';
import { Clapperboard, Image as ImageIcon } from 'lucide-react';
import type { Account, Change, Option, Settings, Where } from '../lib/api';
import { refusedKey } from '../lib/needed';
import { AddCredit, Connect, outOfCredit } from './connect';
import { Check, Disc, GroupHead, Play, Segmented, useChoiceKeys } from './glass';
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
export function restsAt(el: HTMLElement) {
  let top = 0;
  for (let at: HTMLElement | null = el; at; at = at.offsetParent as HTMLElement | null)
    top += at.offsetTop;
  const bar = document.querySelector('.vx-toolbar')?.getBoundingClientRect().height ?? 0;
  if (el.id !== 'soulface') return Math.max(0, top - bar - 12);
  // Centre the whole picker. Leave room to scroll on, even in a tall window.
  const middle = (window.innerHeight - el.offsetHeight) / 2;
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

// account: its company's, where the row may say that what it needs is there and only turned off, or that you are signed
// in there for chat and this asks for one more.
export function Missing({
  option,
  refused,
  account,
}: {
  option: Option;
  refused?: boolean;
  account?: Account;
}) {
  if (!option.needs && !refused) return null;
  if (option.companion) return <span className="vs-hint">Set up on Mac</span>;
  if (option.needs === 'model') return <Install item={option.install} />; // one click gets it
  const need = option.needs.slice(option.needs.indexOf(':') + 1);
  const line = [account?.mind, account?.plan].find((l) => l?.id === need);
  const off = option.needs.startsWith('key')
    ? !!account?.key.on && !account.key.use
    : !!line?.on && !line.use && !(line === account?.plan && account?.plan?.removed);
  const more = line === account?.plan && !line?.on && account?.mind?.on;
  return (
    <button
      type="button"
      className="vs-missing"
      data-link="true"
      data-long={(more && !off) || undefined}
      onClick={(e) => {
        e.stopPropagation();
        goToAccount(option.account, option.where === 'key' ? 'key' : need, false, off);
      }}
    >
      {refused
        ? 'Review key'
        : off
          ? 'Off in Accounts'
          : option.needs.startsWith('key')
            ? 'Needs your key'
            : more
              ? `One more ${account!.product || account!.name} sign-in`
              : 'Needs your login'}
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

// One option where only one may be chosen (ears, voice, photos, videos): what it is, in a few plain words; hear
// it; tick it. The whole tile is the control.
export function OptionTile({
  option,
  on,
  bench,
  settings,
  onChoose,
}: {
  option: Option;
  on: boolean;
  bench?: boolean;
  settings: Settings;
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
      <Mark mark={option.mark} />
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
          {option.title && <span className="vs-sub">{option.detail}</span>}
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
      </span>
      <span className="vs-opt-side">
        {option.sample && (
          <Play
            key={voice?.id}
            sample={voice?.sample ?? option.sample}
            by={voice && option.id}
            name={voice?.name ?? option.title ?? option.model}
          />
        )}
        {refused &&
          (account?.key.browser ? (
            <Connect account={account} row={option.id} />
          ) : (
            <Missing option={option} refused />
          ))}
        {on && outOfCredit(account) && <AddCredit />}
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
      {opens && <Voices option={option} on={on} few={few} id={others} onPick={onChoose} />}
    </div>
  );
}

// Two lists side by side, each its own column (Listening and Talking; Photos and Videos), cut down the middle by one
// thin line. Each column has its own groups and rows.
export function Pair({
  left,
  right,
  settings,
  bench,
}: {
  left: Column;
  right: Column;
  settings: Settings;
  bench?: boolean;
}) {
  const shown = new Set(left.options.map((o) => o.where)); // (a group's facts are said once: in the left column)
  const keys = { left: useChoiceKeys<HTMLDivElement>(), right: useChoiceKeys<HTMLDivElement>() };
  const column = (c: Column, side: 'left' | 'right') => (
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
      {ORDER.filter((where) => c.options.some((o) => o.where === where)).map((where) => (
        <div key={where} className="vs-grp">
          <GroupHead
            where={where}
            place={settings.where[where]}
            said={side === 'right' && shown.has(where)}
          />
          <div className="vs-pair-cell">
            {c.options
              .filter((o) => o.where === where)
              .map((option) => (
                <OptionTile
                  key={option.id}
                  option={option}
                  on={option.id === c.chosen}
                  bench={bench}
                  settings={settings}
                  onChoose={(voice) => c.choose(option, voice)}
                />
              ))}
          </div>
        </div>
      ))}
    </div>
  );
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
