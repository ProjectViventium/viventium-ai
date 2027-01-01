'use client';

import { useId, useState } from 'react';
import {
  BookOpen,
  BrainCircuit,
  Brain as BrainIcon,
  ChevronRight,
  Clock,
  FileText,
  Gauge,
  Star,
} from 'lucide-react';
import { Tip } from '@/components/ui/tooltip';
import { type Many, type Option, type Settings, type Where, program } from '../lib/api';
import {
  type Role,
  asking,
  chosenIds,
  chosenOptions,
  needed,
  ready,
  refusedKey,
} from '../lib/needed';
import './brain.css';
import { Bench, Missing, type Save, askFor, goToAccount, toItsAccount, turnedOff } from './choices';
import {
  Check,
  Disc,
  Expand,
  GroupHead,
  Pane,
  Segmented,
  Switch,
  Words,
  useChoiceKeys,
} from './glass';
import { To } from './on-phone';

// Show the current model for Chat, Worker manager and Workers. Each row opens in
// place, one at a time, to the AIs ready to use, one per model (your plan first, then pay per use, then this Mac), with
// its thinking under them; everything else (an earlier model, another place for the same model, one that still needs a
// key, a sign-in or a download) is under More choices. The three offer the same models of each plan (settings/models.py).

const ROLES: Role[] = ['mind', 'manager', 'hands'];
const STEPS: Where[] = ['plan', 'key', 'mac']; // your plan first, then pay per use, then this Mac
// (the conscious mind is named as Accounts names its use: Chat, components/system.tsx)
const NAME: Partial<Record<Role, string>> = { mind: 'Chat' };
const HINT: Partial<Record<Role, string>> = { mind: 'Talks with you' };

const lineName = (role: Role, settings: Settings) => NAME[role] ?? settings.parts[role].name;
const lineHint = (role: Role, settings: Settings) =>
  HINT[role] ?? settings.parts[role].hint.replace(/\.$/, '');

// Where an AI runs, in the words Accounts uses for it.
function place(option: Option, settings: Settings) {
  if (option.where === 'key') return 'Pay per use';
  if (option.where === 'mac') return 'On this Mac';
  const product = settings.accounts.find((a) => a.id === option.account)?.product;
  return product ? `${product} plan` : settings.where.plan.name;
}
// (one per model by its name: GPT-6.1 Sol is the ChatGPT plan's and OpenAI's key's)
const sameModel = (a: Option, b: Option) => a.model === b.model;
// (a model your plan has too is never offered first at a price per use, also where the plan's own is under More choices)
const onPlan = (role: Role, option: Option, settings: Settings) =>
  option.where === 'key' &&
  settings.parts[role].options.some(
    (o) => o.where === 'plan' && !o.unlisted && sameModel(o, option) && ready(o, settings)
  );

// The AIs a line opens to: one per model, those ready to use, and what is chosen whether ready or not, in its place.
function readyList(role: Role, settings: Settings): Option[] {
  const ids = chosenIds(role, settings);
  const out: Option[] = [];
  for (const option of STEPS.flatMap((where) =>
    settings.parts[role].options.filter((o) => o.where === where)
  )) {
    const at = out.findIndex((o) => sameModel(o, option));
    if (ids.includes(option.id)) {
      if (at >= 0 && !ids.includes(out[at].id)) out[at] = option;
      else out.push(option);
    } else if (at < 0 && !option.more && ready(option, settings) && !onPlan(role, option, settings))
      out.push(option);
  }
  return out;
}

function words(list: string[]) {
  return list.length < 2 ? (list[0] ?? '') : `${list.slice(0, -1).join(', ')} and ${list.at(-1)}`;
}

// Thinking, under the AI it is for.
function Thinking({
  option,
  value,
  settings,
  size,
  onChange,
}: {
  option: Option;
  value: string;
  settings: Settings;
  size?: 'sm';
  onChange: (level: string) => void;
}) {
  if (!option.efforts?.length) return null;
  return (
    <span className="vs-thinking">
      <span className="vs-thinking-name">Thinking</span>
      <Segmented
        label={`Thinking effort for ${option.model}`}
        size={size}
        value={value}
        options={option.efforts.map((id) => ({ id, name: settings.effort_names[id] ?? id }))}
        onChange={onChange}
      />
    </span>
  );
}

// Faster replies, beside the thinking of the AI that has them: a switch for that AI alone.
function Fast({ role, option, save }: { role: 'mind' | 'hands'; option: Option; save: Save }) {
  if (!option.fast) return null;
  const { name, on, price } = option.fast;
  const set = (next: boolean) =>
    save({ fast: { part: role, id: option.id, on: next } }, (s) => ({
      ...s,
      parts: {
        ...s.parts,
        [role]: {
          ...s.parts[role],
          options: s.parts[role].options.map((o) =>
            o.fast && o.id === option.id ? { ...o, fast: { ...o.fast, on: next } } : o
          ),
        },
      },
    }));
  return (
    <span className="vs-thinking">
      <span className="vs-thinking-name">{name}</span>
      <Switch label={`${name} replies for ${option.model}`} on={on} onChange={set} />
      {price && <span className="vs-hint">{price}</span>}
    </span>
  );
}

const isOff = (option: Option, settings: Settings) =>
  turnedOff(
    option,
    settings.accounts.find((a) => a.id === option.account)
  );

const Said = ({ option }: { option?: Option }) =>
  option?.said ? <p className="vs-hint vs-ai-said">{option.said}</p> : null;

// One AI in a line's list: its mark, its name, where it runs, and its tick (round where one is chosen, square where
// several may be). The whole row chooses it; one that cannot run yet leads to its company in Accounts, and the first of
// that company's says what it needs (asks).
function Choice({
  role,
  option,
  asks,
  settings,
  save,
  bench,
}: {
  role: Role;
  option: Option;
  asks: boolean;
  settings: Settings;
  save: Save;
  bench: boolean;
}) {
  const { mind, manager, hands } = settings.choices;
  const ok = ready(option, settings);
  const refused = refusedKey(option, settings);
  const off = isOff(option, settings);
  const lead = ok ? undefined : toItsAccount(option, refused, off);
  // (the same model in two places of one part, e.g. Grok on a key and on your subscription: its place is in its name)
  const twin = settings.parts[role].options.some((o) => o.id !== option.id && sameModel(o, option));
  const label = `${option.provider} ${option.model} as ${lineName(role, settings)}${
    twin ? ` (${settings.where[option.where].name})` : ''
  }`;
  const waits = `${label}: not ready${lead ? `, ${askFor(option, refused, off).toLowerCase()}` : ''}`;
  const what = (
    <span className="vs-pick-what">
      <b className="vs-name">{option.model}</b>
      <span className="vs-pick-where">{place(option, settings)}</span>
      {bench && <Bench option={option} settings={settings} />}
    </span>
  );

  if (role === 'hands') {
    const on = hands.use.includes(option.id);
    const many = hands.use.length > 1;
    const first = hands.use[0] === option.id;
    const effort = hands.effort[option.id] ?? option.effort ?? '';
    const set = (next: Many) => {
      return save({ hands: next, had: hands.use }, (s) => ({
        ...s,
        choices: { ...s.choices, hands: next },
      }));
    };
    // Any of them together: the Worker on this Mac beside online ones too (each job runs where its Worker lives).
    const toggle = () => {
      if (on) {
        if (many) set({ ...hands, use: hands.use.filter((id) => id !== option.id) }); // (never the last one)
      } else {
        // (another model of a program that is on takes that one's place and its level: a program runs one model at a time)
        const same = hands.use.find((id) => program(settings, id) === program(settings, option.id));
        const level = (same && hands.effort[same]) || effort;
        set({
          use: same
            ? hands.use.map((id) => (id === same ? option.id : id))
            : [...hands.use, option.id],
          effort: level ? { ...hands.effort, [option.id]: level } : hands.effort,
        });
      }
    };
    return (
      <div className="vs-pick-one" data-on={on}>
        <div
          className="vs-pick"
          data-on={on}
          data-ready={ok}
          data-leads={!!lead || undefined}
          onClick={ok ? toggle : lead}
        >
          <Disc mark={option.mark} />
          {what}
          <span className="vs-pick-end">
            {on && many && (
              <Tip text={first ? 'Preferred' : 'Make this one preferred'}>
                <button
                  type="button"
                  className="vs-star"
                  aria-pressed={first}
                  aria-label={`${option.provider} ${option.model} preferred`}
                  onClick={(e) => {
                    e.stopPropagation();
                    if (!first)
                      set({
                        ...hands,
                        use: [option.id, ...hands.use.filter((id) => id !== option.id)],
                      });
                  }}
                >
                  <Star fill={first ? 'currentColor' : 'none'} />
                  {first && <span>Preferred</span>}
                </button>
              </Tip>
            )}
            {asks && <Missing option={option} refused={refused} off={off} />}
            <Check
              on={on}
              disabled={!ok && !on}
              label={ok || (on && many) ? label : waits}
              onChange={(on && many) || !lead ? toggle : lead} // (one of several is taken out, ready or not)
            />
          </span>
        </div>
        <Expand open={on && !!(option.efforts?.length || option.fast || option.said)}>
          <div className="vs-pick-thinking">
            <Thinking
              option={option}
              value={effort}
              settings={settings}
              size="sm"
              onChange={(level) =>
                set({ ...hands, effort: { ...hands.effort, [option.id]: level } })
              }
            />
            <Fast role="hands" option={option} save={save} />
            <Said option={option} />
          </div>
        </Expand>
      </div>
    );
  }

  const chosen = role === 'mind' ? mind : manager;
  const on = chosen.id === option.id;
  const choose = () => {
    if (on || !ok) return;
    const next = { id: option.id, effort: option.effort };
    if (role === 'mind')
      save({ mind: next }, (s) => ({ ...s, choices: { ...s.choices, mind: next } }));
    else if (chosenOptions('manager', settings)[0]?.where !== option.where)
      save({ manager: next }); // The service explains which Workers to choose first.
    else save({ manager: next }, (s) => ({ ...s, choices: { ...s.choices, manager: next } }));
  };
  return (
    <div
      className="vs-pick"
      data-on={on}
      data-ready={ok}
      data-leads={!!lead || undefined}
      onClick={ok ? choose : lead}
    >
      <Disc mark={option.mark} />
      {what}
      <span className="vs-pick-end">
        {asks && <Missing option={option} refused={refused} off={off} />}
        <Check
          role="radio"
          on={on}
          disabled={!ok && !on}
          label={ok ? label : waits}
          onChange={lead ?? choose}
        />
      </span>
    </div>
  );
}

// One of the three lines: what it is, what it uses now, and, opened, the AIs to choose from.
function Line({
  role,
  open,
  onOpen,
  more,
  onMore,
  settings,
  save,
  bench,
  children,
}: {
  role: Role;
  open: boolean;
  onOpen: (open: boolean) => void;
  more: boolean; // its More choices shown (closed with the line, whatever closes it)
  onMore: (more: boolean) => void;
  settings: Settings;
  save: Save;
  bench: boolean;
  children?: React.ReactNode;
}) {
  const id = useId();
  const keys = useChoiceKeys<HTMLDivElement>();
  const restKeys = useChoiceKeys<HTMLDivElement>();
  const part = settings.parts[role];
  const name = lineName(role, settings);
  const chosen = chosenOptions(role, settings);
  const lead = chosen[0];
  const models = words(chosen.map((o) => o.model));
  const places = [...new Set(chosen.map((o) => place(o, settings)))].join(', ');
  const needy = needed(role, settings);
  const list = readyList(role, settings);
  // (what a group means stands above already, where some of it is ready. More of a plan of yours needs no name of its own
  // there, and a plan that still needs your login does not stand under yours)
  const rest = STEPS.flatMap((where) => {
    const place = settings.where[where];
    const above = list.some((o) => o.where === where);
    const options = part.options.filter(
      (o) => o.where === where && !o.unlisted && !list.includes(o)
    );
    const yours = where === 'plan' ? options.filter((o) => ready(o, settings)) : [];
    const known = above || yours.length > 0;
    const name = where !== 'plan' ? place.name : known ? 'Add another plan' : 'Add a plan';
    return [
      { where, options: yours, place: above ? undefined : place, why: undefined },
      {
        where,
        options: options.filter((o) => !yours.includes(o)),
        place: { ...place, name, ...(known && { facts: [] }) },
        why: part.absent?.[where],
      },
    ];
  }).filter((g) => g.options.length || g.why);
  const asks = asking([...list, ...rest.flatMap((g) => g.options)], settings);
  const one = role !== 'hands';
  const effortOf = one ? settings.choices[role as 'mind' | 'manager'] : undefined;
  const choice = (option: Option) => (
    <Choice
      key={option.id}
      role={role}
      option={option}
      asks={asks.includes(option)}
      settings={settings}
      save={save}
      bench={bench}
    />
  );
  return (
    <div className="vs-ai" id={`brain-${role}`}>
      <div className="vs-ai-head">
        <button
          type="button"
          className="vs-ai-open"
          aria-expanded={open}
          aria-controls={open ? `${id}-more` : undefined}
          aria-label={`${name}: ${models || 'nothing chosen'}${places ? `, ${places}` : ''}`}
          onClick={() => onOpen(!open)}
        >
          <span className="vs-ai-what">
            <span className="vs-ai-name">{name}</span>
            <span className="vs-hint">{lineHint(role, settings)}</span>
          </span>
          <span className="vs-ai-now">
            {lead && <Disc mark={lead.mark} />}
            <span className="vs-kv">
              <b className="vs-ai-model">{models}</b>
              <span className="vs-ai-where">{places}</span>
            </span>
          </span>
          <ChevronRight className="vs-ai-arrow" aria-hidden="true" />
        </button>
        {!open && needy && (
          <span className="vs-ai-go">
            <Missing
              option={needy}
              refused={refusedKey(needy, settings)}
              off={isOff(needy, settings)}
            />
          </span>
        )}
      </div>
      <Expand open={open}>
        <div className="vs-ai-more" id={`${id}-more`}>
          <div
            className="vs-ai-list"
            role={one ? 'radiogroup' : 'group'}
            aria-label={name}
            ref={one ? keys.ref : undefined}
            onKeyDown={one ? keys.onKeyDown : undefined}
          >
            {STEPS.filter((where) => list.some((o) => o.where === where)).map((where) => (
              <div key={where} className="vs-ai-grp">
                <GroupHead where={where} place={settings.where[where]} />
                {list.filter((o) => o.where === where).map(choice)}
              </div>
            ))}
          </div>
          {(one && (lead?.efforts?.length || lead?.fast)) || rest.length ? (
            <div className="vs-ai-foot">
              {one && lead && effortOf && (
                <Thinking
                  option={lead}
                  value={effortOf.effort ?? lead.effort ?? ''}
                  settings={settings}
                  onChange={(level) => {
                    const next = { id: lead.id, effort: level };
                    if (role === 'mind')
                      save({ mind: next }, (s) => ({
                        ...s,
                        choices: { ...s.choices, mind: next },
                      }));
                    else
                      save({ manager: next }, (s) => ({
                        ...s,
                        choices: { ...s.choices, manager: next },
                      }));
                  }}
                />
              )}
              {role === 'mind' && lead && <Fast role="mind" option={lead} save={save} />}
              {rest.length > 0 && (
                <button
                  type="button"
                  className="vs-co-link vs-ai-more-btn"
                  aria-expanded={more}
                  aria-controls={more ? `${id}-rest` : undefined}
                  aria-label={`More choices for ${name}`}
                  onClick={() => onMore(!more)}
                >
                  {more ? 'Fewer choices' : 'More choices'}
                </button>
              )}
            </div>
          ) : null}
          {one && <Said option={lead} />}
          <Expand
            open={more}
            onOpened={() => {
              // A later press may already have taken focus to Accounts while the list opened.
              if (document.activeElement?.closest('#accounts')) return;
              const rows = document
                .getElementById(`${id}-rest`)
                ?.querySelectorAll('.vs-pick, .vs-ai-absent');
              (rows?.[1] ?? rows?.[0])?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
            }}
          >
            <div
              className="vs-ai-rest"
              id={`${id}-rest`}
              role={one ? 'radiogroup' : 'group'}
              aria-label={`More choices for ${name}`}
              ref={one ? restKeys.ref : undefined}
              onKeyDown={one ? restKeys.onKeyDown : undefined}
            >
              {rest.map((g) => (
                <div key={g.options[0]?.id ?? g.where} className="vs-ai-grp">
                  {g.place && <GroupHead where={g.where} place={g.place} />}
                  {g.options.length ? (
                    g.options.map(choice)
                  ) : (
                    <p className="vs-hint vs-ai-absent">{g.why}</p>
                  )}
                </div>
              ))}
            </div>
          </Expand>
          {role === 'hands' && (
            <Expand open={settings.choices.hands.use.length > 1}>
              <div className="vs-ask">
                <label className="vs-h3" htmlFor="vs-ask">
                  {settings.ask}
                </label>
                <Words
                  label={settings.ask}
                  value={settings.workers_note}
                  placeholder="Codex for code. Claude for everything else."
                  onSave={(text) => save({ workers_note: text })}
                />
              </div>
            </Expand>
          )}
        </div>
      </Expand>
      {children}
    </div>
  );
}

// Why the one you talk to is not answering, as its key was last found (core/accounts).
const AWAY: Record<string, string> = {
  key: 'needs your key (Accounts).',
  limited: 'has reached its limit.',
  sign_in: 'needs its key again (Accounts).',
  refused: 'is refused for this key: see what the key may do at its provider (Accounts).',
  down: 'is not answering.',
};
// The same for a mind on your subscription (Viventium's own sign-in: no key)
const AWAY_PLAN: Record<string, string> = {
  ...AWAY,
  sign_in: 'needs you to sign in (Accounts).',
  refused: 'refused this account.',
  down: 'did not answer.',
};

// What gave the last reply, by the name a person reads (Grok 4.7, never grok-4.7), and only when it is another than the
// one chosen: that one's name stands right above.
const bare = (name = '') => name.toLowerCase().replace(/[^a-z0-9]/g, '');
function lastReply(settings: Settings) {
  const { provider, model } = settings.last_mind ?? {};
  if (!provider) return '';
  const name = settings.parts.mind.options
    .map((o) => o.model)
    .filter((m) => bare(m) && bare(model).includes(bare(m)))
    .sort((a, b) => b.length - a.length)[0]; // (the longest: Grok 4 is in grok-4.7 too)
  return name === chosenOptions('mind', settings)[0]?.model ? '' : (name ?? provider);
}

export function Brain({ settings, save }: { settings: Settings; save: Save }) {
  const [bench, setBench] = useState(false);
  const [open, setOpen] = useState<Role>();
  const [more, setMore] = useState<Role>();
  const seen = settings.last_mind?.seen ?? 0;
  const [initial] = useState({ id: settings.choices.mind.id, seen });
  const last =
    initial.id === settings.choices.mind.id || seen > initial.seen ? lastReply(settings) : '';
  const selected = chosenOptions('mind', settings)[0];
  const mind = selected?.model ?? 'The one you talk to';
  const fallback = settings.backup_answers || settings.backup;
  const plan =
    selected?.where === 'plan' && settings.accounts.find((a) => a.id === selected.account)?.product;
  const answer = last && seen >= (settings.backup_seen ?? 0) && settings.last_mind?.provider;
  const next = settings.parts.mind.options.find(
    (o) => o.where === 'plan' && o.model === settings.backup_answers
  );
  const other = settings.accounts.find((a) => a.id === next?.account)?.product;
  const model = last && last !== answer ? ` (${last})` : '';
  const why = AWAY_PLAN[settings.backup_now] ?? AWAY_PLAN.down;
  const because = `${plan} ${why.slice(0, -1)}, so`; // (the same words, going on)
  // The mind's declared backup stays in one short line, under Chat, open or closed.
  const backup = settings.paused ? (
    // (their choice holds: the mind is off, or not signed in, and nothing else is declared to answer)
    <p className="vs-hint vs-backup" role="status" data-now="true">
      Replies pause until you turn a mind on: sign in or turn it on in Accounts, or choose another
      mind.
    </p>
  ) : settings.backup ? (
    settings.backup_now && settings.backup_of === settings.choices.mind.id ? (
      // (its online mind set aside, as LiveKit's fallback recorded it: the backup answers now, with a quick check; said
      // only of the choice the finding is about, never of one just chosen and not yet asked)
      <p className="vs-hint vs-backup" role="status" data-now="true">
        {plan && answer && answer !== plan
          ? `${because} ${answer}${model} answered instead.`
          : plan && other && plan !== other
            ? `${because} Viventium AI will try ${other} next.`
            : selected?.where === 'plan'
              ? `${mind} ${why} Backup: ${fallback}.`
              : `Backup selected: ${fallback}. ${mind} ${AWAY[settings.backup_now] ?? AWAY.down}`}
        {settings.backup_seen
          ? ` (last found at ${new Date(settings.backup_seen * 1000).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })})`
          : ''}{' '}
        <button type="button" className="vs-act" onClick={() => goToAccount(selected?.account)}>
          Accounts
        </button>
      </p>
    ) : (
      <p className="vs-hint vs-backup">Backup: {settings.backup}.</p>
    )
  ) : null;
  const lastMind = !settings.backup_now && last && (
    <p className="vs-hint vs-backup" role="status">
      Last reply: {last}.
    </p>
  );
  return (
    <Pane
      id="brain"
      title="Brain"
      aside={
        // (her live brain, the Subconscious page's own button, here too: easy to find where the brain is set)
        <span className="vsx-aside vs-brain-aside">
          <To page="subconscious/live" className="vsx-live">
            <BrainCircuit />
            View live
          </To>
          <button
            type="button"
            className="vs-bench"
            aria-pressed={bench}
            onClick={() => {
              if (!bench && !open) setOpen('mind');
              setBench(!bench);
            }}
          >
            <Gauge />
            Speed and smarts
          </button>
        </span>
      }
    >
      {/* One step further in, each a page of its own: what it thinks about unasked, what it does at a set time, what
          it remembers, and every text it is given */}
      <div className="vsx-doors">
        <To page="subconscious" className="vsx-door">
          <span className="vsx-sign" aria-hidden="true">
            <BrainIcon strokeWidth={1.7} />
          </span>
          <span>
            <span className="vs-h3">Subconscious</span>
            <span className="vs-hint">What it thinks about on its own.</span>
          </span>
          <ChevronRight />
        </To>
        <To page="scheduling" className="vsx-door">
          <span className="vsx-sign" aria-hidden="true">
            <Clock strokeWidth={1.7} />
          </span>
          <span>
            <span className="vs-h3">Scheduling</span>
            <span className="vs-hint">Reminders, continuous awareness, sleep, dreaming.</span>
          </span>
          <ChevronRight />
        </To>
        <To page="memory" className="vsx-door">
          <span className="vsx-sign" aria-hidden="true">
            <BookOpen strokeWidth={1.7} />
          </span>
          <span>
            <span className="vs-h3">Memory</span>
            <span className="vs-hint">See what it remembers, and correct it.</span>
          </span>
          <ChevronRight />
        </To>
        <To page="prompts" className="vsx-door">
          <span className="vsx-sign" aria-hidden="true">
            <FileText strokeWidth={1.7} />
          </span>
          <span>
            <span className="vs-h3">Prompts</span>
            <span className="vs-hint">See its instructions, and change them.</span>
          </span>
          <ChevronRight />
        </To>
      </div>
      <div className="vs-ais">
        {ROLES.map((role) => (
          <Line
            key={role}
            role={role}
            open={open === role}
            onOpen={(on) => {
              setOpen(on ? role : undefined);
              setMore(undefined);
            }}
            more={more === role}
            onMore={(on) => setMore(on ? role : undefined)}
            settings={settings}
            save={save}
            bench={bench}
          >
            {role === 'mind' && (backup || lastMind) && (
              <div className="vs-ai-note">
                {backup}
                {lastMind}
              </div>
            )}
          </Line>
        ))}
      </div>
    </Pane>
  );
}
