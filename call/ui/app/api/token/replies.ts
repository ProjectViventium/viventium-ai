import { createConnection } from 'node:net';
import path from 'node:path';
import { phoneTag } from './pairing';
import { STATE } from './private';

// Only a paired POST from the held page reaches this function. The local audio
// process owns the current, forget-aware view. No history or captions on disk.
export async function currentReplies(req: Request, input: unknown): Promise<string | null> {
  const { notice, leg, sid, generation } = (input ?? {}) as Record<string, unknown>;
  if (
    typeof notice !== 'string' ||
    !/^[0-9a-f]{32}$/.test(notice) ||
    typeof leg !== 'string' ||
    !leg ||
    leg.length > 128 ||
    typeof sid !== 'string' ||
    !sid ||
    sid.length > 128 ||
    typeof generation !== 'string' ||
    generation.length !== 36
  )
    return null;
  const tag = phoneTag(req, 'replies', leg);
  if (!tag || req.signal.aborted) return null;
  // A relative name for the very same socket also fits a long checkout path.
  const absolute = path.join(STATE, 'core', '.reply-' + notice.slice(0, 24));
  const address =
    Buffer.byteLength(absolute) <= 103 ? absolute : path.relative(process.cwd(), absolute);
  if (Buffer.byteLength(address) > 103) return null;
  return new Promise((resolve) => {
    const client = createConnection(address);
    const finish = (value: string | null = null) => {
      clearTimeout(limit);
      req.signal.removeEventListener('abort', cancel);
      client.destroy();
      resolve(value);
    };
    const cancel = () => finish();
    const limit = setTimeout(cancel, 1500);
    req.signal.addEventListener('abort', cancel, { once: true });
    let body = '';
    client.setEncoding('utf8');
    client.on('error', cancel);
    client.once('connect', () => {
      client.write(JSON.stringify({ notice, leg, sid, generation, tag }) + '\n');
    });
    client.on('data', (part) => {
      body += part;
      if (body.length > 32768) cancel();
    });
    client.once('end', () => finish(body.endsWith('\n') ? body : null));
  });
}
