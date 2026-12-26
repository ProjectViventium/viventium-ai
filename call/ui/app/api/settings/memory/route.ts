import { NextResponse } from 'next/server';
import { allowed, headers } from '../carry';
import { changePage, readPage } from '../pages';

// The Memory page: what Viventium keeps about you (GET) and one look or one change (POST), both answered by its own
// module of the settings package (settings/memory.py); this route only carries JSON.
export const dynamic = 'force-dynamic';

export async function GET(req: Request) {
  if (!allowed(req, false)) return new NextResponse('Not from here.', { status: 403 });
  try {
    return NextResponse.json(await readPage('memory'), { headers });
  } catch {
    return new NextResponse('It could not be read.', { status: 500 });
  }
}

export async function POST(req: Request) {
  if (!allowed(req, true)) return new NextResponse('Not from here.', { status: 403 });
  try {
    return NextResponse.json(await changePage('memory', await req.json()), { headers });
  } catch {
    return NextResponse.json({ ok: false, why: 'That could not be changed.' }, { headers });
  }
}
