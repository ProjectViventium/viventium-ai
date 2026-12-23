import { NextResponse } from 'next/server';
import { statSync } from 'node:fs';
import { soulView } from '@/lib/soul-signals';
import { endPhones } from '../token/pairing';
import { allowed, headers, picture, settings } from './carry';

// Her settings: what she runs on now (GET) and saving one change (POST). Both are answered by the
// settings package (settings/service.py), the one owner of what a choice means; this route only carries JSON.
export const dynamic = 'force-dynamic';

// The last look, kept by this server in its memory only (never on disk: it names her accounts). A GET answers from it at
// once while none of the files that look read has changed since (settings/runtime.py watched()). One that has: the
// Settings page's own ask (?now=1, lib/api.ts look) gets that look at once all the same, told so (X-Settings-Changed),
// and asks afresh at once (Settings opens at once right after something changed), while a new look runs behind;
// any other reader (one-shot, it would not ask again) waits for the new look, as before. No look yet, or a page asking
// afresh (?fresh=1: while something is under way, or on its first answer), waits for a new look.
// What no file tells (the Keychain, a sign-in, an added account) is looked at again behind the answer once the look is a
// minute old, and sooner by the page whenever it asks afresh. Only one look runs at a time; a look that began before a
// change was saved never replaces what that change answered with.
type Look = { body: Record<string, unknown>; watch: Record<string, string>; at: number };
const AGE = 60_000; // ms
let last: Look | null = null;
let asking: Promise<Look> | null = null;
let saves = 0;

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
  if (asking) return asking;
  const since = saves;
  const run = settings(['show'])
    .then((out) => {
      const fresh = kept(out);
      if (saves !== since && last) return last; // (a change was saved meanwhile: its answer stands)
      last = fresh;
      return fresh;
    })
    .finally(() => {
      if (asking === run) asking = null;
    });
  asking = run;
  return run;
}

export async function GET(req: Request) {
  if (!allowed(req, false)) return new NextResponse('Not from here.', { status: 403 });
  try {
    const asked = new URL(req.url).searchParams;
    if (asked.has('art')) return picture(asked.get('art'));
    const afresh = asked.has('fresh');
    let now = last;
    const moved = !!now && changed(now);
    const stale = !afresh && moved && asked.has('now');
    if (afresh || !now || (moved && !stale)) now = await look();
    else if (stale || Date.now() - now.at > AGE) look().catch(() => undefined);
    // One cached read for the animation switch, enabled levels and the starter's pending flag.
    const payload = new URL(req.url).searchParams.has('presence') ? soulView(now.body) : now.body;
    return NextResponse.json(payload, {
      headers: {
        ...headers,
        'X-Settings-Age': String(Date.now() - now.at),
        ...(stale ? { 'X-Settings-Changed': '1' } : {}),
      },
    });
  } catch {
    return new NextResponse('Her settings could not be read.', { status: 500 });
  }
}

export async function POST(req: Request) {
  if (!allowed(req, true)) return new NextResponse('Not from here.', { status: 403 });
  try {
    const want = await req.json();
    const { watch, ...answer } = (await settings(['apply'], JSON.stringify(want))) as Record<
      string,
      unknown
    >;
    saves += 1;
    if (want.forget_phones && answer.ok && !(await endPhones())) {
      answer.ok = false;
      answer.why = 'No phone is paired now, but one may still be in a chat or a call. Try again.';
    }
    // (what the change answered with is the last look; a change that answered without one is looked at afresh next)
    last = answer.state ? kept({ ...(answer.state as object), watch }) : null;
    return NextResponse.json(answer, { headers });
  } catch {
    last = null;
    return NextResponse.json({ ok: false, why: 'That could not be saved.' }, { headers });
  }
}
