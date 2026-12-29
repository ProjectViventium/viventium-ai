import { statSync } from 'node:fs';
import { settings } from './carry';

// The last look, kept by this server in its memory only (never on disk: it names her accounts). A GET answers from it at
// once while none of the files that look read has changed since (settings/runtime.py watched()). One that has: the
// Settings page's own ask (?now=1, lib/api.ts look) gets that look at once all the same, told so (X-Settings-Changed),
// and asks afresh at once (Settings opens at once right after something changed), while a new look runs behind;
// any other reader (one-shot, it would not ask again) waits for the new look, as before. No look yet, or a page asking
// afresh (?fresh=1: while something is under way, or on its first answer), waits for a new look.
// What no file tells (the Keychain, a sign-in, an added account) is looked at again behind the answer once the look is a
// minute old, and sooner by the page whenever it asks afresh. Only one look runs at a time; a look that began before a
// change was saved never replaces what that change answered with.
// This Mac's own page and a paired phone's read the same look, so neither ever waits for what the other just read.
type Look = { body: Record<string, unknown>; watch: Record<string, string>; at: number };
const AGE = 60_000; // ms
type Held = { last: Look | null; asking: Promise<Look> | null; saves: number };
// (one for this whole server: each route is built by itself, and could hold one of its own)
const held = ((globalThis as { vivLook?: Held }).vivLook ??= {
  last: null,
  asking: null,
  saves: 0,
});

function kept(out: unknown): Look {
  const { watch, ...body } = (out ?? {}) as Record<string, unknown>;
  return { body, watch: (watch as Record<string, string>) ?? {}, at: Date.now() };
}

function changed(look: Look): boolean {
  for (const [file, was] of Object.entries(look.watch)) {
    let now = '-1';
    try {
      const seen = statSync(file, { bigint: true });
      now = was === 'dir' && seen.isDirectory() ? 'dir' : String(seen.mtimeNs); // (a folder only asked to be there)
    } catch {
      /* (not there) */
    }
    if (now !== was) return true;
  }
  return false;
}

function look(): Promise<Look> {
  if (held.asking) return held.asking;
  const since = held.saves;
  const run = settings(['show'])
    .then((out) => {
      const fresh = kept(out);
      if (held.saves !== since && held.last) return held.last; // (a change was saved meanwhile: its answer stands)
      held.last = fresh;
      return fresh;
    })
    .finally(() => {
      if (held.asking === run) held.asking = null;
    });
  held.asking = run;
  return run;
}

// What a reader is given, and what it is told of it (its age; changed since, a newer look is under way).
export async function seen(asked: URLSearchParams) {
  const afresh = asked.has('fresh');
  let now = held.last;
  const moved = !!now && changed(now);
  const stale = !afresh && moved && asked.has('now');
  if (afresh || !now || (moved && !stale)) {
    const before = held.asking;
    now = await look();
    if (before && changed(now)) now = await look(); // (one already under way can have read a file before it changed)
  } else if (stale || Date.now() - now.at > AGE) look().catch(() => undefined);
  return {
    body: now.body,
    said: {
      'X-Settings-Age': String(Date.now() - now.at),
      ...(stale ? { 'X-Settings-Changed': '1' } : {}),
    } as Record<string, string>,
  };
}

// Looked at before anybody asks: a conversation opened, its Settings may be next.
export function ahead() {
  if (!held.last) look().catch(() => undefined);
}

// One change, and what it answered with is the last look; one that answered without a look is looked at afresh next.
export async function apply(change: unknown): Promise<Record<string, unknown>> {
  try {
    const { watch, partial, ...answer } = (await settings(
      ['apply'],
      JSON.stringify(change)
    )) as Record<string, unknown>;
    held.saves += 1;
    if (partial) {
      // A local choice leaves the age and watches of the last full look intact.
      const last = held.last ?? (await look());
      const state = answer.state as { system?: object; channels?: { telegram: object } };
      const body = { ...last.body, ...state };
      if (state.system) body.system = { ...(last.body.system as object), ...state.system };
      if (state.channels) {
        const channels = last.body.channels as { telegram: object };
        body.channels = {
          ...channels,
          telegram: { ...channels.telegram, ...state.channels.telegram },
        };
      }
      held.last = { ...last, body };
      return { ...answer, state: body };
    }
    held.last = answer.state ? kept({ ...(answer.state as object), watch }) : null;
    return answer;
  } catch (error) {
    held.last = null;
    throw error;
  }
}
