import { NextResponse } from 'next/server';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import type { Saved, Settings } from '../../../settings/lib/api';
import { allowed, fromPhone, headers, picture, settings } from '../../settings/carry';
import { paired, phoneTag } from '../pairing';
import { STATE } from '../private';
import { access, phones, remove } from './access';
import { companion, permitted, soul } from './view';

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
    if (asked.has('presence')) return reply(shown());
    if (asked.has('art')) return picture(asked.get('art'));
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
    if (!Number.isSafeInteger(size) || size < 1 || size > 3_400_000) return refuse(400);
    const body = await req.json().catch(() => null);
    if (!body || typeof body !== 'object' || Object.keys(body).length !== 1) return refuse(400);
    if (size > 8192 && !body.change?.art) return refuse(400); // (only a picture is longer)
    if (mac) {
      if (typeof body.remove !== 'string' || !body.remove) return refuse(400);
      await remove(body.remove);
      return reply({ phones: phones() });
    }
    if (!tag || phone(req, true) !== tag) return refuse();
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
