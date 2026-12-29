import { NextResponse } from 'next/server';
import { constants, promises as fs, readFileSync } from 'node:fs';
import path from 'node:path';
import type { Saved, Settings } from '../../../settings/lib/api';
import { brain } from '../../brain/traces';
import { ROOT, allowed, fromPhone, headers, picture } from '../../settings/carry';
import { ahead, apply, seen } from '../../settings/look';
import { changePage, readPage } from '../../settings/pages';
import { prepare, suggestions } from '../../settings/suggestions';
import { paired, phoneTag } from '../pairing';
import { STATE } from '../private';
import { access, phones, remove } from './access';
import { LONGEST, answered, forPhone, known, mayChange } from './pages';
import { companion, permitted, refused, sample, soul } from './view';

export const dynamic = 'force-dynamic';
const reply = (value: unknown, status = 200, said = {}) =>
  NextResponse.json(value, { status, headers: { ...headers, ...said } });
const refuse = (status = 403) => reply({ ok: false }, status);
function phone(req: Request, writing: boolean) {
  if (req.headers.has('x-viventium-visit') || !fromPhone(req, writing) || !paired(req)) return null;
  return phoneTag(req, 'settings', 'v1');
}
function approved(req: Request, tag: string) {
  return phone(req, req.method === 'POST') === tag && access(tag).status === 'approved';
}

async function preview(req: Request, tag: string, asked: string | null) {
  const name = sample(asked);
  if (!name) return refuse(404);
  if (name.startsWith('phonon-')) {
    const voices = JSON.parse(readFileSync(path.join(ROOT, 'core/phonon_voices.json'), 'utf8'));
    if (!Object.hasOwn(voices, name.slice('phonon-'.length))) return refuse(404);
  }
  const file = path.join(ROOT, 'call/ui/public/samples', `${name}.wav`);
  const bytes = await fs
    .readFile(file, { flag: constants.O_RDONLY | constants.O_NOFOLLOW })
    .catch(() => null);
  if (!bytes) return refuse(404);
  if (!approved(req, tag)) return refuse();

  // WebKit can ask for the first two bytes before it requests the rest.
  const range = /^bytes=(\d+)-(\d*)$/.exec(req.headers.get('range') ?? '');
  const start = Number(range?.[1] ?? 0);
  const end = Math.min(bytes.length - 1, Number(range?.[2] || bytes.length - 1));
  if (start > end)
    return new Response(null, {
      status: 416,
      headers: { ...headers, 'Content-Range': `bytes */${bytes.length}` },
    });
  return new Response(new Uint8Array(bytes.subarray(start, end + 1)), {
    status: range ? 206 : 200,
    headers: {
      ...headers,
      'Content-Type': 'audio/wav',
      'Content-Length': String(end - start + 1),
      'Accept-Ranges': 'bytes',
      ...(range && { 'Content-Range': `bytes ${start}-${end}/${bytes.length}` }),
      'X-Content-Type-Options': 'nosniff',
    },
  });
}

// How she is shown, read as it was saved: a phone's conversation asks each time it opens, and needs nothing else.
function shown() {
  try {
    return soul(JSON.parse(readFileSync(path.join(STATE, 'settings.json'), 'utf8')));
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === 'ENOENT') return soul({}); // (nothing chosen yet)
    throw error;
  }
}
export async function GET(req: Request) {
  try {
    const asked = new URL(req.url).searchParams;
    if (asked.has('suggestions')) {
      const mac = allowed(req, false);
      const tag = mac ? null : phone(req, false);
      if (!mac && (!tag || !approved(req, tag))) return refuse();
      const answer = await suggestions(asked);
      return mac || (tag && approved(req, tag)) ? answer : refuse();
    }
    const status = asked.has('access');
    if (status && allowed(req, false)) return reply({ phones: phones() });
    const tag = phone(req, false);
    if (!tag) return refuse();
    if (status) return reply(access(tag));
    if (!approved(req, tag)) return refuse();
    if (asked.has('presence')) {
      prepare();
      ahead(); // (the conversation opened on the phone: its Settings then open on values already read)
      return reply(shown());
    }
    if (asked.has('art')) return picture(asked.get('art'));
    if (asked.has('sample')) return await preview(req, tag, asked.get('sample'));
    const page = asked.get('page');
    if (page !== null) {
      if (!known(page)) return refuse(404);
      if (page === 'brain') {
        const live = await brain(req, (seen) => forPhone(page, seen));
        return approved(req, tag) ? live : refuse();
      }
      const state = forPhone(page, await readPage(page));
      return approved(req, tag) ? reply(state) : refuse();
    }
    const { body, said } = await seen(asked);
    return approved(req, tag) ? reply(companion(body as unknown as Settings), 200, said) : refuse();
  } catch {
    return refuse(503);
  }
}

export async function POST(req: Request) {
  try {
    const mac = allowed(req, true);
    const tag = mac ? null : phone(req, true);
    if (!mac && !tag) return refuse();
    if (new URL(req.url).searchParams.has('suggestions')) return refuse(405);
    const size = Number(req.headers.get('content-length'));
    if (!Number.isSafeInteger(size) || size < 1 || size > 3_400_000) return refuse(400);
    const body = await req.json().catch(() => null);
    if (!body || typeof body !== 'object' || Object.keys(body).length !== 1) return refuse(400);
    const page = new URL(req.url).searchParams.get('page');
    if (size > (page === null ? 8192 : LONGEST) && (page !== null || !body.change?.art))
      return refuse(400); // (only a picture is longer)
    if (mac) {
      if (typeof body.remove !== 'string' || !body.remove) return refuse(400);
      await remove(body.remove);
      return reply({ phones: phones() });
    }
    if (!tag || phone(req, true) !== tag) return refuse();
    if (!approved(req, tag)) return refuse();
    if (page !== null) {
      if (!known(page) || !mayChange(page, body.change)) return refuse(400);
      const out = answered(page, await changePage(page, body.change));
      return approved(req, tag) ? reply(out) : refuse();
    }
    if (!permitted(body.change)) return refuse(400);
    const out = (await apply(body.change)) as unknown as Saved;
    if (!approved(req, tag)) return refuse();
    if (!out.ok || !out.state) return reply({ ok: false, why: refused(out.why) });
    return reply({ ok: true, state: companion(out.state) });
  } catch {
    return refuse(503);
  }
}
