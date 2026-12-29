import { NextResponse } from 'next/server';
import { soulView } from '@/lib/soul-signals';
import { endPhones } from '../token/pairing';
import { allowed, headers, picture } from './carry';
import { apply, seen } from './look';
import { prepare } from './suggestions';

// Her settings: what she runs on now (GET) and saving one change (POST). Both are answered by the
// settings package (settings/service.py), the one owner of what a choice means; this route only carries JSON.
export const dynamic = 'force-dynamic';

export async function GET(req: Request) {
  if (!allowed(req, false)) return new NextResponse('Not from here.', { status: 403 });
  try {
    const asked = new URL(req.url).searchParams;
    if (asked.has('art')) return picture(asked.get('art'));
    if (asked.has('presence')) prepare();
    const { body, said } = await seen(asked);
    // One cached read for the animation switch, enabled levels and the starter's pending flag.
    const payload = asked.has('presence') ? soulView(body) : body;
    return NextResponse.json(payload, { headers: { ...headers, ...said } });
  } catch {
    return new NextResponse('Her settings could not be read.', { status: 500 });
  }
}

export async function POST(req: Request) {
  if (!allowed(req, true)) return new NextResponse('Not from here.', { status: 403 });
  try {
    const want = await req.json();
    const answer = await apply(want);
    if (want.forget_phones && answer.ok && !(await endPhones())) {
      answer.ok = false;
      answer.why = 'No phone is paired now, but one may still be in a chat or a call. Try again.';
    }
    return NextResponse.json(answer, { headers });
  } catch {
    return NextResponse.json({ ok: false, why: 'That could not be saved.' }, { headers });
  }
}
