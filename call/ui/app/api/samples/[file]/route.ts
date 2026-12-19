import { promises as fs } from 'node:fs';
import path from 'node:path';
import { dataPath } from '../../../../lib/paths';

export async function GET(_request: Request, context: { params: Promise<{ file: string }> }) {
  const { file } = await context.params;
  if (!/^[a-zA-Z0-9_-]+\.wav$/.test(file)) return new Response('Not found', { status: 404 });
  const root = process.env.VX_ROOT ?? path.resolve(process.cwd(), '../..');
  const folders = [
    process.env.VX_HOME && dataPath('speech/tts/samples', root),
    path.join(root, 'call/ui/public/samples'),
  ];
  for (const folder of folders) {
    if (!folder) continue;
    try {
      const bytes = new Uint8Array(await fs.readFile(path.join(folder, file)));
      return new Response(bytes, {
        headers: {
          'Content-Type': 'audio/wav',
          'Content-Length': String(bytes.byteLength),
          'Cache-Control': 'no-store',
        },
      });
    } catch {
      /* try the shipped sample */
    }
  }
  return new Response('Not found', { status: 404 });
}
