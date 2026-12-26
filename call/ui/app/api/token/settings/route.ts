import { NextResponse } from 'next/server';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import type { Saved, Settings } from '../../../settings/lib/api';
import { brain } from '../../brain/traces';
import { allowed, fromPhone, headers, picture } from '../../settings/carry';
import { ahead, apply, seen } from '../../settings/look';
import { changePage, readPage } from '../../settings/pages';
import { paired, phoneTag } from '../pairing';
import { STATE } from '../private';
import { access, phones, remove } from './access';
import { LONGEST, answered, forPhone, known, mayChange } from './pages';
import { companion, permitted, refused, soul } from './view';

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
    const status = asked.has('access');
    if (status && allowed(req, false)) return reply({ phones: phones() });
    const tag = phone(req, false);
    if (!tag) return refuse();
    if (status) return reply(access(tag));
    if (!approved(req, tag)) return refuse();
    if (asked.has('presence')) {
      ahead(); // (the conversation opened on the phone: its Settings then open on values already read)
      return reply(shown());
    }
    if (asked.has('art')) return picture(asked.get('art'));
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
