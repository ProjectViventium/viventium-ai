import { NextResponse } from 'next/server';
import { allowed } from '../settings/carry';
import { brain } from './traces';

// What her brain did, for the page on this computer (the Live view of the Subconscious page).
export const dynamic = 'force-dynamic';

export async function GET(req: Request) {
  return allowed(req, false) ? brain(req) : new NextResponse('Not from here.', { status: 403 });
}
