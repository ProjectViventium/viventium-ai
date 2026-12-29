import { statSync } from 'node:fs';
import { dataPath } from '@/lib/paths';
import { allowed, headers, settings } from '../settings/carry';

export const runtime = 'nodejs';

// The page looks after every turn. Only a changed file is worth starting a program for.
let seen: { at: number; cards: unknown } | undefined;

const response = (body: unknown, status = 200) => Response.json(body, { headers, status });

async function answer(data: unknown) {
  try {
    return response(await settings(['help'], JSON.stringify(data)));
  } catch {
    return response({ error: 'I couldn’t check your report. Please try again.' }, 503);
  }
}

export async function GET(req: Request) {
  if (!allowed(req, false)) return response({}, 403);
  const at = statSync(dataPath('state/core/help.json'), { throwIfNoEntry: false })?.mtimeMs;
  if (!at) return response({ cards: [] });
  if (seen?.at !== at) {
    const now = await answer({ action: 'list' });
    const cards = await now.json();
    if (cards.error) return response(cards, now.status);
    seen = { at, cards };
  }
  return response(seen.cards);
}

export async function POST(req: Request) {
  if (!allowed(req, true)) return response({}, 403);
  try {
    const text = await req.text();
    // The local Send request wraps the 8 KiB report with the action, card ID and revision.
    if (text.length > 8192 + 256) return response({}, 413);
    const data = JSON.parse(text);
    if (typeof data?.action !== 'string') return response({}, 400);
    return answer(data);
  } catch {
    return response({}, 400);
  }
}
