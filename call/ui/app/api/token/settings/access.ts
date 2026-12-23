import { randomBytes } from 'node:crypto';
import { promises as fs, readFileSync } from 'node:fs';
import path from 'node:path';
import { round } from '../pairing';
import { STATE, writePrivate } from '../private';

// The code this Mac shows is the person's yes for that phone: the one scan that pairs it opens Settings on it too, and
// nothing else does. A phone removed here scans again. Both the pairing and this grant are checked on every read and save.
const file = path.join(STATE, 'core', 'phone', 'settings-access.json');
// (expires: a yes has none; a request an earlier version kept had one, and is no yes)
type Entry = { tag: string; code: string; expires: number | null };
type Access = { turn: string | null; entries: Entry[] };
function current(): Access {
  const turn = round();
  try {
    const saved: Access = JSON.parse(readFileSync(file, 'utf8'));
    if (turn && saved.turn === turn) {
      return {
        turn,
        entries: saved.entries.filter((e) => e.expires === null),
      };
    }
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code !== 'ENOENT') throw error;
  }
  return { turn, entries: [] };
}

export function access(tag: string) {
  return { status: current().entries.some((e) => e.tag === tag) ? 'approved' : 'pair' } as const;
}

export function phones() {
  return current().entries.map(({ code }) => ({ code }));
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

// Only from the pairing route, after a code of this Mac was redeemed. The same phone's earlier pairing goes, so
// this Mac lists a phone once.
export function scanned(tag: string, before: string | null) {
  return update((entries) => {
    const was = entries.findIndex((e) => e.tag === before);
    if (was !== -1) entries.splice(was, 1);
    let code: string;
    do {
      code = randomBytes(4).toString('hex').toUpperCase();
    } while (entries.some((e) => e.code === code));
    entries.push({ tag, code, expires: null });
  });
}

export function remove(code: string) {
  return update((entries) => {
    const index = entries.findIndex((e) => e.code === code);
    if (index !== -1) entries.splice(index, 1);
  });
}
