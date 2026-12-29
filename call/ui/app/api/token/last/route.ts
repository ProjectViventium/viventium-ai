import { NextResponse } from 'next/server';
import { execFile } from 'node:child_process';
import { promises as fs } from 'node:fs';
import path from 'node:path';
import { dataPath } from '../../../../lib/paths';
import { ROOT, allowed, headers } from '../../settings/carry';

// The last of the conversation, from her record on this Mac, for its own page that opens before she is there
// (components/app/earlier.ts, core/last_lines.py). A paired phone's app keeps its own lines: it is refused here. Nothing is
// written down: the answer stays in this server's memory while nothing it hangs on has changed: the record, the list of what
// was forgotten or corrected, her summaries and their index (core/memory.py withheld_rows). So an erased line is gone at the
// very next look. `null`: they cannot be read whole, so none is shown.
export const dynamic = 'force-dynamic';

const CORE = path.join(dataPath('state', ROOT), 'core');
let last: { at: string; said: Promise<string> } | null = null;

async function stamp(file: string) {
  try {
    const at = await fs.stat(file, { bigint: true });
    return [at.ino, at.mode, at.size, at.mtimeNs, at.ctimeNs].join('.');
  } catch (error) {
    return (error as NodeJS.ErrnoException).code; // (not there, or closed to us: her reader says what that means)
  }
}

async function stamps() {
  const folders = [path.join(CORE, 'summary-index')];
  if (process.env.LIFE) folders.push(path.join(process.env.LIFE, 'Memory', 'Conversations'));
  const inside = folders.map((folder) =>
    fs.readdir(folder, { recursive: true }).then(
      (names) => names.map((name) => path.join(folder, name)),
      () => []
    )
  );
  const files = ['conversation.jsonl', 'memory-changes.jsonl', 'notes-ready.jsonl'].map((name) =>
    path.join(CORE, name)
  );
  const all = [...files, ...folders, ...(await Promise.all(inside)).flat().sort()];
  return (await Promise.all(all.map(async (file) => `${file} ${await stamp(file)}`))).join('\n');
}

function read(): Promise<string> {
  return new Promise((resolve, reject) => {
    execFile(
      path.join(ROOT, '.venv', 'bin', 'python'),
      ['-m', 'core.last_lines'],
      { cwd: ROOT, timeout: 10_000, maxBuffer: 32_000_000 },
      (error, said) => (error ? reject(error) : resolve(said))
    );
  });
}

async function said(): Promise<string> {
  for (let looks = 0; looks < 5; looks++) {
    const at = await stamps();
    const asked = last?.at === at ? last : (last = { at, said: read() }); // (looks at once share one reading)
    const lines = await asked.said.catch((error) => {
      if (last === asked) last = null;
      throw error;
    });
    if (lines.trim() === 'null') {
      if (last === asked) last = null; // (what keeps them from being read may show in none of these)
      return lines;
    }
    if ((await stamps()) === at) return lines; // (else something was said or forgotten meanwhile: read again)
  }
  throw new Error('her record changed at every look');
}

export async function GET(req: Request) {
  if (!allowed(req, false)) return new NextResponse('Not from here.', { status: 403 });
  try {
    return new NextResponse(await said(), {
      headers: { ...headers, 'Content-Type': 'application/json' },
    });
  } catch (error) {
    console.error('the last lines:', (error as Error).message.split('\n')[0]);
    return new NextResponse('Not now.', { status: 503, headers }); // (the page asks again)
  }
}
