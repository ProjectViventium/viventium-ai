import { homedir } from 'node:os';
import { reason } from './reason.js';

// The pages of their own on a paired phone (Memory, Scheduling, Subconscious, Prompts, and the live brain): what of each
// leaves this Mac, and which changes a phone may ask for. The same modules answer as for the Mac's page (../../settings/
// pages.ts); each checks every value itself. No path, no address of an account and nothing unused is sent.
type Row = Record<string, unknown>;
const pick = (row: unknown, ...names: string[]): Row =>
  Object.fromEntries(names.filter((n) => n in (row as Row)).map((n) => [n, (row as Row)[n]]));
const each = (rows: unknown, one: (row: Row) => unknown) =>
  Array.isArray(rows) ? rows.map((row) => one(row as Row)) : rows;
// (why something could not be read can name a file of this Mac: never whose Mac it is)
const said = (row: Row) =>
  Object.fromEntries(
    ['why', 'warning', 'unreadable']
      .filter((n) => typeof row[n] === 'string')
      .map((n) => [n, (row[n] as string).replaceAll(homedir(), '~')])
  );
// (a run's place is a program, and after an @ which of your sign-ins: that it was another one is said, not which)
const place = (route: unknown) =>
  typeof route === 'string' ? route.replace(/@.+$/, '@another') : route;

const line = (item: Row) =>
  pick(item, 'id', 'kind', 'change', 'source', 'date', 'text', 'whole', 'fixed', 'mark');
const memory = (m: Row): Row => ({
  ...pick(m, 'life', 'standing', 'conversations'),
  status: pick(
    m.status,
    'life',
    'meaning',
    'meaning_off',
    'model',
    'carried_days',
    'core',
    'core_due',
    'index'
  ),
  changes: each(m.changes, (c) =>
    pick(c, 'id', 'at', 'kind', 'said', 'words', 'title', 'places', 'undone', 'where')
  ),
  ...said(m),
});

// (a moment is written in this Mac's own time: as an instant, a phone in another place shows it in its own)
const instant = (at: unknown) =>
  typeof at === 'string' && !Number.isNaN(+new Date(at)) ? new Date(at).toISOString() : at;
const reasons = (row: Row, ...names: string[]) =>
  Object.fromEntries(names.filter((n) => row[n]).map((n) => [n, reason(String(row[n]))]));
const tidy = (text: unknown) => (typeof text === 'string' ? text.replaceAll(homedir(), '~') : text);
const run = (r: Row) => ({
  ...pick(
    r,
    'what',
    'due_at',
    'how',
    'by',
    'late',
    'night',
    'span',
    'commit',
    'morning',
    'morning_at'
  ),
  due: instant(r.due),
  at: instant(r.at),
  ...reasons(r, 'why', 'unread', 'limited'),
  // (what a night that could not run left behind says why again: only a good one's words are shown)
  ...Object.fromEntries(
    ['said', 'note', ...(r.how === 'work' ? ['result'] : [])]
      .filter((n) => r[n])
      .map((n) => [n, tidy(r[n])])
  ),
  ...('route' in r && { route: place(r.route) }),
  ...(!!r.life && {
    // (how many files, never which)
    life: {
      ...pick(r.life, 'count', 'others'),
      ...reasons(r.life as Row, 'no_commit'),
      wrote: [],
      ...(!!(r.life as Row).outside && { outside: each((r.life as Row).outside, () => '') }),
    },
  }),
});
const scheduling = (s: Row): Row => ({
  ...pick(s, 'clock', 'repeats', 'every'),
  zone: Intl.DateTimeFormat().resolvedOptions().timeZone,
  yours: each(s.yours, (y) => ({
    ...pick(y, 'id', 'what', 'repeat', 'paused', 'zone'),
    when: instant(y.when),
    history: each(y.history, run),
  })),
  earlier: each(s.earlier, run),
  builtin: each(s.builtin, (r) => ({
    ...r,
    next: instant(r.next),
    now: {
      ...pick(r.now, 'state', 'since'),
      ...reasons(r.now as Row, 'why'),
      route: place((r.now as Row).route),
    },
    history: each(r.history, run),
  })),
});

const prompts = (p: Row): Row => ({
  ...pick(p, 'status', 'categories'),
  prompts: each(p.prompts, (t) =>
    pick(
      t,
      'id',
      'title',
      'category',
      'about',
      'text',
      'yours',
      'set_aside',
      'mine',
      'original',
      'editable',
      'revision',
      'edited_on',
      'edited_at',
      'instead'
    )
  ),
});

const brain = (b: Row): Row => ({
  ...pick(b, 'feelingsIssue', 'now', 'revision'),
  traces: each(b.traces, (t) => ({
    ...pick(t, 'id', 'channel', 'start', 'end', 'words', 'by', 'kind', 'reply'),
    steps: each(t.steps, (step) => ({
      ...pick(step, 'region', 'at', 'took', 'detail', 'state', 'band', 'late'),
      what: tidy(step.region === 'hands' ? (step.what as string).replace(/@\S+$/, '') : step.what),
      ...(!!step.full && { full: tidy(step.full) }),
    })),
  })),
});

// (a card's last run: when, how long and what came of it; never on which sign-in, nor why not)
const last = (run: unknown) => (run ? pick(run, 'at', 'state', 'how', 'words', 'picked') : null);
const card = (c: Row): Row => ({ ...c, last: last(c.last) });
const subconscious = (s: Row): Row => ({
  ...s,
  last_round: last(s.last_round),
  coordinator: card(s.coordinator as Row),
  cortices: each(s.cortices, card),
});

const SHOWN: Record<string, (state: Row) => Row> = {
  brain,
  memory,
  scheduling,
  prompts,
  subconscious,
};
const CHANGES: Record<string, string[]> = {
  memory: ['look', 'older', 'still', 'correct', 'forget', 'undo', 'cancelReminder'],
  scheduling: ['add', 'remove', 'pause', 'routine'], // (a held night is let go at the Mac, where its run is seen)
  subconscious: ['coordinator', 'card', 'add', 'remove', 'every_cortex', 'surfacing'],
  prompts: ['keep', 'reset'],
  brain: [],
};
export const LONGEST = 64 * 1024; // (a long line of memory goes twice in its correction)

export const known = (page: string) => Object.hasOwn(SHOWN, page);
export const forPhone = (page: string, state: unknown) => SHOWN[page](state as Row);

// (a line of memory is changed only as it was shown: each place it names comes with the mark it had there. A whole older
// conversation is named by the one reference that stands for all its messages)
const asShown = (value: unknown) => {
  const { passages = [], shown = {} } = (value ?? {}) as { passages?: unknown[]; shown?: Row };
  return (
    Array.isArray(passages) &&
    passages.every(
      (p) => typeof p === 'string' && (p.startsWith('all:') || typeof shown?.[p] === 'string')
    )
  );
};

/** One change, by its name; its value is checked by the page's own module. (Memory: an undo names which.) */
export function mayChange(page: string, change: unknown): change is Row {
  if (!change || typeof change !== 'object' || Array.isArray(change)) return false;
  const [[kind, value] = ['', null], ...more] = Object.entries(change);
  if (more.length || !CHANGES[page].includes(kind)) return false;
  return kind === 'undo' ? !!value : !['correct', 'forget'].includes(kind) || asShown(value);
}

/** What a change answered: whether it was kept, why not, what it found, and the page as it is now. */
export function answered(page: string, answer: unknown): Row {
  const a = answer as Row;
  const receipt = a.receipt as Row | undefined;
  return {
    ...pick(a, 'ok', 'added', 'all'),
    ...said(a),
    ...(!!receipt && {
      receipt: {
        ...pick(receipt, 'id', 'places'),
        ...(!!receipt.still && { still: each(receipt.still, line) }),
        ...(!!receipt.from && { from: each(receipt.from, line) }),
      },
    }),
    ...Object.fromEntries(
      ['found', 'still', 'look'].filter((n) => a[n]).map((n) => [n, each(a[n], line)])
    ),
    ...(!!a.state && !a.found && { state: forPhone(page, a.state) }),
  };
}
