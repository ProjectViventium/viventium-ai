// GifSnap public read endpoints. Only the picker supplies the search text.
export type GifHit = {
  id: string;
  title: string;
  still: string;
  gif: string;
  source?: string;
  aspect?: number;
};
const PAGE = 12;
export const onlineGifs = process.env.NEXT_PUBLIC_GIFSNAP !== 'off';

// A literal command in history, an abandoned search or a pasted draft stays local.
// Only a fresh command (including a complete IME commit) or the open picker can search.
export function gifCommand(value: string, open: boolean, type: string, inserted: string | null) {
  if (!onlineGifs) return;
  if (value !== '/gif' && (!value.startsWith('/gif ') || value.includes('\n'))) return;
  if (open || (type === 'insertText' && (value === '/gif' || inserted === value))) return value;
}

const unavailable = 'Could not load GIFs. Try again.';
const invalid = 'This GIF is unavailable. Choose another.';
const tooLarge = 'This GIF is too large. Choose another.';

// Skip third-party animated_preview URLs. A poster sometimes points to the original animation.
const asset = /^https:\/\/media\.gifsnap\.com\/(gifs|thumbnails)\/([\w-]+)\.(gif|webp|png|jpe?g)$/;
export const isThumbnail = (url: string) => asset.exec(url)?.[1] === 'thumbnails';
function media(url: unknown, preview = false) {
  if (typeof url !== 'string') return;
  const match = asset.exec(url);
  if (!match || match[2].startsWith('ugc_')) return;
  const [, folder, , ext] = match;
  if (!preview && (folder !== 'gifs' || (ext !== 'gif' && ext !== 'webp'))) return;
  return 'image/' + (ext === 'jpg' ? 'jpeg' : ext);
}

// Limit bytes as they arrive. A size header can be absent or describe the compressed body.
async function read(
  url: string,
  type: string,
  limit: () => number,
  cancel: AbortSignal,
  early = false
) {
  if (!onlineGifs) throw new Error(unavailable);
  cancel.throwIfAborted();
  const ends = new AbortController(); // (AbortSignal.any is not there before iOS 17.4)
  const { signal } = ends;
  for (const one of [cancel, AbortSignal.timeout(15_000)])
    one.addEventListener('abort', () => ends.abort(), { signal });
  const failed = () => {
    cancel.throwIfAborted();
    if (globalThis.navigator?.onLine === false)
      throw new Error('You’re offline. Choose a GIF from files or reconnect.');
    throw new Error(signal.aborted ? 'GIFs took too long to load. Try again.' : unavailable);
  };
  const response = await fetch(url, {
    signal,
    credentials: 'omit',
    referrerPolicy: 'no-referrer',
    redirect: 'error',
    cache: 'no-store',
    ...(early && { priority: 'low' }),
  }).catch(failed);
  const reader = response.body?.getReader();
  const catalog = type === 'application/json';
  try {
    if (signal.aborted) failed();
    if (response.status === 429) throw new Error('GIF search limit reached. Try again later.');
    if (response.status !== 200 || !reader) throw new Error(unavailable);
    if (response.headers.get('content-type')?.split(';')[0].trim().toLowerCase() !== type) {
      throw new Error(catalog ? unavailable : invalid);
    }
    const chunks: BlobPart[] = [];
    let size = 0;
    if (Number(response.headers.get('content-length')) > limit())
      throw new Error(catalog ? unavailable : tooLarge);
    for (;;) {
      const { value, done } = await reader.read().catch(failed);
      if (signal.aborted) failed();
      if (done) break;
      size += value.byteLength;
      if (size > limit()) throw new Error(catalog ? unavailable : tooLarge);
      chunks.push(value);
    }
    return new Blob(chunks, { type });
  } finally {
    void reader?.cancel().catch(() => {});
    ends.abort(); // (the listeners go with it)
  }
}

export async function searchGifs(
  query: string,
  offset: number,
  signal: AbortSignal,
  seen = new Set<string>()
): Promise<{ items: GifHit[]; next: number | null }> {
  const q = query.trim();
  const page = 1 + Math.floor(offset / PAGE);
  const url = new URL('https://gifsnap.com/api/v1/gifs/' + (q ? 'search' : 'trending'));
  if (q) url.searchParams.set('q', q);
  url.searchParams.set('page', String(page));
  url.searchParams.set('limit', String(PAGE));
  const body = await read(url.href, 'application/json', () => 128_000, signal);
  const result = await new Response(body).json().catch(() => null);
  signal.throwIfAborted();
  if (!Array.isArray(result?.data)) throw new Error(unavailable);
  const items: GifHit[] = [];
  let playable = false;
  let excluded = 0;
  for (const row of result.data) {
    const { id, title, url: gif, preview_url, source, content_id } = row ?? {};
    if (typeof id !== 'string' || !/^[\w-]{1,72}$/.test(id)) continue;
    if (id.startsWith('ugc_') || (typeof source === 'string' && source.startsWith('ugc:'))) {
      excluded++;
      continue;
    }
    if (!media(gif)) continue;
    playable = true;
    // Rankings change while scrolling. Keep only the first playable copy, even across batches.
    const keys = ['id:' + id, gif];
    if (typeof content_id === 'string' && content_id.trim()) keys.push('clip:' + content_id);
    if (keys.some((key) => seen.has(key))) continue;
    for (const key of keys) seen.add(key);
    const still = media(preview_url, true) ? preview_url : gif;
    const name = typeof title === 'string' && title.trim();
    const { width, height } = row;
    const item: GifHit = { id, title: name || 'GIF', gif, still };
    if (typeof source === 'string' && /^[\w.-]{1,32}$/.test(source)) item.source = source;
    // Reserve the shape before posters decode. Keep tall or panoramic outliers tappable.
    if (Number.isFinite(width) && width > 0 && Number.isFinite(height) && height > 0)
      item.aspect = Math.max(0.75, Math.min(2, width / height));
    items.push(item);
    if (items.length === PAGE) break;
  }
  // A filtered batch is a valid continuation. A malformed response is not.
  if (!playable && excluded !== result.data.length) throw new Error(unavailable);
  const { has_next, next_page } = result.pagination ?? {};
  const next =
    result.data.length && has_next === true && next_page === page + 1 ? page * PAGE : null;
  return { items, next };
}

// Many clips have no content_id. Compare only already drawn posters. Allow small compression
// differences, but keep changed lettering even if it covers very little of the picture.
function alike(a: Uint8ClampedArray, b: Uint8ClampedArray) {
  let difference = 0,
    detail = false;
  for (let i = 0; i < a.length; i++) {
    const delta = Math.abs(a[i] - b[i]);
    if (delta > 40) return false;
    difference += delta;
    if (Math.abs(a[i] - a[i % 4]) > 40) detail = true;
  }
  return detail && difference <= 4 * a.length;
}

// Preserve catalog order even if a later poster arrives first. A blank frame proves nothing.
export function uniquePosters(items: GifHit[]) {
  const page = new Map<GifHit, Uint8ClampedArray | undefined>(items.map((hit) => [hit, undefined]));
  return (hit: GifHit, sample: Uint8ClampedArray) => {
    if (!page.has(hit)) return;
    page.set(hit, sample);
    const before = page.size;
    let found = false;
    for (const [other, pixels] of page) {
      if (other !== hit && (!pixels || !alike(sample, pixels))) continue;
      if (found) page.delete(other);
      found = true;
    }
    if (page.size < before) return [...page.keys()];
  };
}

export async function fetchGif(
  url: string,
  signal: AbortSignal,
  purpose?: 'preview' | 'ahead' | (() => boolean)
): Promise<Blob> {
  const type = media(url, typeof purpose === 'string');
  if (!type) throw new Error(invalid);
  // A person can choose an original while its preview is still arriving.
  // Never apply the larger allowance to a thumbnail.
  const limit = () =>
    purpose && (typeof purpose === 'string' || !purpose()) ? 2_000_000 : 12_000_000;
  const blob = await read(url, type, limit, signal, purpose === 'ahead');
  const head = String.fromCharCode(...new Uint8Array(await blob.slice(0, 16).arrayBuffer()));
  signal.throwIfAborted();
  const valid = {
    'image/gif': /^GIF8[79]a/.test(head),
    'image/png': head.startsWith('\x89PNG\r\n\x1a\n'),
    'image/jpeg': head.startsWith('\xff\xd8\xff'),
    'image/webp': head.startsWith('RIFF') && head.slice(8, 15) === 'WEBPVP8',
  }[type];
  if (head.length < 16 || !valid) throw new Error(invalid);
  return blob;
}

/** Keep the catalogue credit on export without sharing a personal filename. */
export function gifCredit(filename = '') {
  return filename.match(/(?:^| · )(GifSnap (?:[\w.-]{1,32} )?[\w-]{1,72}\.(?:webp|gif))$/)?.[1];
}
