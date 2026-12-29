import { execFile } from 'node:child_process';
import { promises as fs } from 'node:fs';
import path from 'node:path';
import { dataPath } from '../../../../lib/paths';
import { ROOT, allowed } from '../../settings/carry';

// One recording of each voice, to hear it before it is chosen. One of Grok's others (grok-line-<voice>.wav) is made the first time
// this Mac's own Settings plays it, said by that voice itself (core/grok_voices.py), and kept. macOS's voice is whichever
// this Mac is set to, so it says the line anew at each play, into a file and without a sound.
const making = new Map<string, Promise<unknown>>();
const LINE = 'The library closes at six. Shall I put these books aside?'; // (settings/catalog.py SAMPLE_LINES.mac)
function macSays(folder: string): Promise<unknown> {
  const run =
    making.get('') ??
    (async () => {
      const part = path.join(folder, 'mac-part.wav');
      await fs.mkdir(folder, { recursive: true });
      await new Promise<void>((done, no) =>
        execFile(
          '/usr/bin/say',
          ['-o', part, '--data-format=LEI16@24000', LINE],
          { timeout: 12_000 },
          (failed) => (failed ? no(failed) : done())
        )
      );
      await fs.rename(part, path.join(folder, 'mac.wav'));
    })()
      .catch(() => undefined) // (the one it said before is played, or the button says that nothing came)
      .finally(() => making.delete(''));
  making.set('', run);
  return run;
}
function made(voice: string, by: string): Promise<unknown> {
  const run =
    making.get(voice) ??
    new Promise((done) =>
      execFile(
        path.join(ROOT, '.venv', 'bin', 'python'),
        ['-m', 'core.grok_voices', 'record', voice, by],
        { cwd: ROOT, timeout: 45_000 },
        done
      )
    ).finally(() => making.delete(voice));
  making.set(voice, run);
  return run;
}

export async function GET(request: Request, context: { params: Promise<{ file: string }> }) {
  // Only this Mac can hear its private or generated samples. Phones use /api/token/settings.
  if (!allowed(request, false)) return new Response(null, { status: 403 });
  const { file } = await context.params;
  if (!/^[a-zA-Z0-9_-]+\.wav$/.test(file)) return new Response('Not found', { status: 404 });
  const root = process.env.VX_ROOT ?? path.resolve(process.cwd(), '../..');
  const folders = [
    process.env.VX_HOME && dataPath('speech/tts/samples', root),
    path.join(root, 'call/ui/public/samples'),
    dataPath('state/voices', root),
  ];
  const found = async () => {
    for (const folder of folders) {
      if (!folder) continue;
      try {
        return new Uint8Array(await fs.readFile(path.join(folder, file)));
      } catch {
        /* try the shipped sample */
      }
    }
  };
  if (file === 'mac.wav') await macSays(dataPath('state/voices', root));
  let bytes = await found();
  const voice = /^grok-line-(.+)\.wav$/.exec(file)?.[1];
  const by = new URL(request.url).searchParams.get('by') ?? '';
  if (!bytes && voice && /^[a-z-]+$/.test(by)) {
    await made(voice, by);
    bytes = await found();
  }
  if (!bytes) return new Response('Not found', { status: 404 });
  return new Response(bytes, {
    headers: {
      'Content-Type': 'audio/wav',
      'Content-Length': String(bytes.byteLength),
      'Cache-Control': 'no-store',
    },
  });
}
