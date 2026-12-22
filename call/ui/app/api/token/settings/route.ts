import { NextResponse } from 'next/server';
import type { Saved, Settings } from '../../../settings/lib/api';
import { allowed, fromPhone, headers, settings } from '../../settings/carry';
import { paired, phoneTag } from '../pairing';
import { access, ask, decide, requests } from './access';
import { companion, permitted } from './view';

export const dynamic = 'force-dynamic';
const reply = (value: unknown, status = 200) => NextResponse.json(value, { status, headers });
const refuse = (status = 403) => reply({ ok: false }, status);
function phone(req: Request, writing: boolean) {
  if (req.headers.has('x-viventium-visit') || !fromPhone(req, writing) || !paired(req)) return null;
  return phoneTag(req, 'settings', 'v1');
}
function approved(req: Request, tag: string) {
  return phone(req, req.method === 'POST') === tag && access(tag).status === 'approved';
}
export async function GET(req: Request) {
  try {
    const status = new URL(req.url).searchParams.has('access');
    if (status && allowed(req, false)) return reply({ requests: requests() });
    const tag = phone(req, false);
    if (!tag) return refuse();
    if (status) return reply(access(tag));
    if (!approved(req, tag)) return refuse();
    const out = (await settings(['show'])) as Settings;
    return approved(req, tag) ? reply(companion(out)) : refuse();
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
    if (!Number.isSafeInteger(size) || size < 1 || size > 8192) return refuse(400);
    const body = await req.json().catch(() => null);
    if (!body || typeof body !== 'object' || Object.keys(body).length !== 1) return refuse(400);
    if (mac) {
      const code = body.approve ?? body.revoke;
      if (typeof code !== 'string' || !code) return refuse(400);
      await decide(code, body.approve === code);
      return reply({ requests: requests() });
    }
    if (!tag || phone(req, true) !== tag) return refuse();
    if (body.request === true) {
      await ask(tag);
      return reply(access(tag));
    }
    if (!approved(req, tag)) return refuse();
    if (!permitted(body.change)) return refuse(400);
    const out = (await settings(['apply'], JSON.stringify(body.change))) as Saved;
    if (!approved(req, tag)) return refuse();
    if (!out.ok || !out.state)
      return reply({
        ok: false,
        why: 'Couldn’t save this choice. Check availability on your Mac.',
      });
    return reply({ ok: true, state: companion(out.state) });
  } catch {
    return refuse(503);
  }
}
