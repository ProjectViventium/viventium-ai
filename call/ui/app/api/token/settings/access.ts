import { randomBytes } from 'node:crypto';
import { promises as fs, readFileSync } from 'node:fs';
import path from 'node:path';
import { round } from '../pairing';
import { STATE, writePrivate } from '../private';

// The code this Mac shows is the person's yes for that phone: the one scan that pairs it opens Settings on it too.
// Every other phone (paired before that, or removed here since) can ask, never grant: only the local Mac can match the
// displayed reference to a request. Both the pairing and this grant are checked on every read and save.
const file = path.join(STATE, 'core', 'phone', 'settings-access.json');
type Entry = { tag: string; code: string; expires: number | null };
type Access = { turn: string | null; entries: Entry[] };
function current(): Access {
  const turn = round();
  try {
    const saved: Access = JSON.parse(readFileSync(file, 'utf8'));
    if (turn && saved.turn === turn) {
      return {
        turn,
        entries: saved.entries.filter((e) => e.expires === null || e.expires > Date.now()),
      };
    }
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code !== 'ENOENT') throw error;
  }
  return { turn, entries: [] };
}

export function access(tag: string) {
  const entry = current().entries.find((e) => e.tag === tag);
  if (!entry) return { status: 'new' } as const;
  return { status: entry.expires === null ? 'approved' : 'pending', code: entry.code } as const;
}

export function requests() {
  return current().entries.map(({ code, expires }) => ({ code, approved: expires === null }));
}

// One writer in the local page server. Atomic replacement keeps readers on the
// previous complete decision until the next one is durable.
let writing = Promise.resolve();
function update(change: (entries: Entry[]) => void) {
  const run = writing.then(async () => {
    const state = current();
    if (!state.turn) throw new Error('No pairing');
    change(state.entries);
    const tmp = file + '.' + randomBytes(12).toString('hex');
    await writePrivate(tmp, JSON.stringify(state), { exclusive: true });
    try {
      if (round() !== state.turn) throw new Error('Pairing changed');
      await fs.rename(tmp, file);
    } finally {
      await fs.rm(tmp, { force: true });
    }
  });
  writing = run.catch(() => undefined);
  return run;
}

function add(entries: Entry[], tag: string, expires: Entry['expires']) {
  let code: string;
  do {
    code = randomBytes(4).toString('hex').toUpperCase();
  } while (entries.some((e) => e.code === code));
  entries.push({ tag, code, expires });
}

export function ask(tag: string) {
  return update((entries) => {
    if (!entries.some((e) => e.tag === tag)) add(entries, tag, Date.now() + 5 * 60_000);
  });
}

// Only from the pairing route, after a code of this Mac was redeemed. The same phone's earlier pairing goes, so
// this Mac lists a phone once.
export function scanned(tag: string, before: string | null) {
  return update((entries) => {
    const was = entries.findIndex((e) => e.tag === before);
    if (was !== -1) entries.splice(was, 1);
    add(entries, tag, null);
  });
}

export function decide(code: string, allow: boolean) {
  return update((entries) => {
    const index = entries.findIndex((e) => e.code === code);
    if (index === -1) throw new Error('Expired');
    if (allow) entries[index].expires = null;
    else entries.splice(index, 1);
  });
}
