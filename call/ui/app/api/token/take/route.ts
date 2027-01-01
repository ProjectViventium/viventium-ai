import { constants, promises as fs } from 'node:fs';
import path from 'node:path';
import { takeLine } from '../../../../lib/note-fact';
import { dataPath } from '../../../../lib/paths';
import { ROOT, allowed, fromPhone } from '../../settings/carry';
import { paired } from '../pairing';

// Same callers as a private call. A temporary visitor cannot write here.
export async function POST(req: Request) {
  if (
    req.headers.has('x-viventium-visit') ||
    !(allowed(req, true) || (fromPhone(req, true) && paired(req)))
  )
    return new Response(null, { status: 403 });
  const size = Number(req.headers.get('content-length'));
  if (!Number.isSafeInteger(size) || size < 1 || size > 256)
    return new Response(null, { status: 400 });
  const line = takeLine(await req.json().catch(() => null));
  if (!line) return new Response(null, { status: 400 });
  const log = path.join(dataPath('logs', ROOT), 'facts.log');
  try {
    const file = await fs.open(
      log,
      constants.O_APPEND | constants.O_WRONLY | constants.O_CREAT | constants.O_NOFOLLOW,
      0o600
    );
    try {
      await file.write(`${(Date.now() / 1000).toFixed(1)} ${line}\n`);
      if ((await file.stat()).size > 262144) await fs.rename(log, log + '.1'); // core/facts.py
    } finally {
      await file.close();
    }
    return new Response(null, { status: 204 });
  } catch {
    return new Response(null, { status: 503 });
  }
}
