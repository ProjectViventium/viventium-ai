import { createHash } from 'node:crypto';
import { type FSWatcher, readFileSync, statSync, watch } from 'node:fs';
import path from 'node:path';
import { dataPath } from '../../../lib/paths';
import { ROOT, headers, settings } from './carry';

// Both pages share the encoded answer. Only this server sees the folders to watch.
type Place = { id: string; name: string; kind: string; icon: boolean };
type Read = {
  body: { stamp: string; places: Place[] };
  watch: Record<string, boolean>;
};
type List = {
  apps: Set<string>;
  body: Read['body'];
  answer?: { json: string; stamp: string };
  at: number;
  ledger: string;
  chat: string;
};
type Cache = {
  list?: List;
  reading?: Promise<List>;
  sites: Place[];
  scanning?: Promise<void>;
  nextScan: number;
  later?: NodeJS.Timeout;
  watchers: FSWatcher[];
  lifetime: number;
  icons: Map<string, Promise<string | undefined>>;
};
const cache: Cache = ((globalThis as { vivSuggestions?: Cache }).vivSuggestions ??= {
  watchers: [],
  sites: [],
  nextScan: 0,
  lifetime: 60_000,
  icons: new Map(),
});
const core = path.join(dataPath('state', ROOT), 'core');

function version(file: string) {
  const st = statSync(path.join(core, file), { bigint: true, throwIfNoEntry: false });
  return st ? st.ino + '.' + st.ctimeNs : '';
}
const ledger = () => version('memory-changes.jsonl');
const chat = () => version('conversation.jsonl');

function changed() {
  clearTimeout(cache.later);
  cache.later = setTimeout(() => {
    if (cache.reading) changed();
    else void read().catch(() => {});
  }, 250).unref();
}

function observe(folders: Read['watch']) {
  for (const old of cache.watchers) old.close();
  cache.watchers = [];
  cache.lifetime = 60_000;
  // When file events are unavailable, refresh more often while someone asks for suggestions.
  const missed = () => {
    cache.lifetime = 1500;
  };
  for (const [folder, recursive] of Object.entries(folders)) {
    try {
      const watcher = watch(folder, { recursive, persistent: false }, changed);
      watcher.on('error', () => {
        watcher.close();
        missed();
      });
      cache.watchers.push(watcher);
    } catch {
      missed();
    }
  }
}

async function load() {
  // Only background refreshes can queue behind a history read.
  if (cache.scanning) await cache.scanning;
  const before = ledger();
  const conversation = chat();
  const { body, watch } = (await settings(['suggestions'])) as Read;
  if (before !== ledger()) throw new Error('Memory changed');
  observe(watch);
  const apps = new Set(body.places.filter((p) => p.icon).map((p) => p.id));
  for (const id of cache.icons.keys()) if (!apps.has(id)) cache.icons.delete(id);
  return (cache.list = {
    apps,
    body,
    at: Date.now(),
    ledger: before,
    chat: conversation,
  });
}

function read() {
  return (cache.reading ??= load().finally(() => {
    cache.reading = undefined;
  }));
}

async function refresh() {
  const list = cache.list;
  if (
    !list ||
    Date.now() - list.at >= cache.lifetime ||
    list.chat !== chat() ||
    list.ledger !== ledger()
  ) {
    await read();
  }
}

function freshen() {
  setImmediate(() => void refresh().catch(() => {}));
}

// The conversation's presence request comes every minute: it has the first list made and never waits for it. After that
// only an opened list, or a folder that changed, starts another reading.
export function prepare() {
  if (!cache.list) freshen();
}

const permissions = 'acquaint/permissions.json';
function browserAllowed() {
  try {
    return (
      !version(permissions) ||
      JSON.parse(readFileSync(path.join(core, permissions), 'utf8')).browser !== false
    );
  } catch {
    return false;
  }
}

function replaceSites(sites: Place[]) {
  cache.sites = sites;
  if (cache.list) cache.list.answer = undefined;
}

// Only an open @ list asks for history. The page itself, presence, file events and icons never do.
async function afterOpen() {
  await refresh();
  if (cache.reading) await cache.reading;
  if (cache.scanning || Date.now() < cache.nextScan || !browserAllowed()) return;
  cache.nextScan = Date.now() + 30 * 60_000;
  cache.scanning = settings(['suggestions', 'sites'])
    .then((sites) => replaceSites(browserAllowed() ? (sites as Place[]) : []))
    .catch(() => replaceSites([]))
    .finally(() => {
      cache.scanning = undefined;
    });
}

function encode(list: List, hideConversation: boolean) {
  if (list.answer && !hideConversation) return list.answer;
  const places = hideConversation
    ? list.body.places.filter((p) => p.kind !== 'website')
    : list.body.places;
  const known = new Set(
    places.filter((p) => p.kind === 'website').map((p) => p.name.replace(/^www\./, ''))
  );
  const sites = cache.sites.filter((p) => !known.has(p.name)).slice(0, 40);
  const stamp = createHash('sha256')
    .update(JSON.stringify([list.body.stamp, hideConversation, sites]))
    .digest('hex')
    .slice(0, 24);
  const json = JSON.stringify({ ...list.body, places: [...places, ...sites], stamp });
  if (!hideConversation) list.answer = { stamp, json };
  return { stamp, json };
}

// Icons requested together share a single Mac read. Only the listed app ids can enter the cache.
const waiting = new Map<string, (data?: string) => void>();
async function draw() {
  const batch = new Map(waiting);
  waiting.clear();
  let images: Record<string, string> = {};
  try {
    images = (await settings(
      ['suggestions', 'icons'],
      JSON.stringify([...batch.keys()])
    )) as Record<string, string>;
  } finally {
    for (const [id, done] of batch) {
      if (!images[id]) cache.icons.delete(id);
      done(images[id]);
    }
  }
}

async function icon(id: string) {
  if (!cache.list?.apps.has(id)) return new Response(null, { status: 404, headers });
  if (!cache.icons.has(id)) {
    cache.icons.set(
      id,
      new Promise((resolve) => {
        waiting.set(id, resolve);
        if (waiting.size === 1) setTimeout(() => void draw().catch(() => {}), 10);
      })
    );
  }
  const png = await cache.icons.get(id);
  if (!png || !cache.list?.apps.has(id)) return new Response(null, { status: 404, headers });
  return new Response(new Uint8Array(Buffer.from(png, 'base64')), {
    headers: { ...headers, 'Content-Type': 'image/png', 'X-Content-Type-Options': 'nosniff' },
  });
}

export async function suggestions(asked: URLSearchParams) {
  const id = asked.get('icon');
  if (id !== null) return icon(id);
  const waiting = asked.has('sites');
  if (waiting) {
    await afterOpen();
    await cache.scanning;
  }
  let list = cache.list;
  // An edit during a scan must hide old mentions immediately, without waiting for history.
  if (!list || (!cache.scanning && list.ledger !== ledger())) list = await read();
  const due = cache.scanning || Date.now() >= cache.nextScan;
  const allowed = (due || cache.sites.length) && browserAllowed();
  if (cache.sites.length && !allowed) replaceSites([]);
  const answer = encode(list, !!cache.scanning && list.ledger !== ledger());
  if (!waiting) freshen();
  const fields = !waiting && due && allowed ? { ...headers, 'X-Sites-Pending': '1' } : headers;
  if (asked.get('stamp') === answer.stamp)
    return new Response(null, { status: 304, headers: fields });
  return new Response(answer.json, { headers: { ...fields, 'Content-Type': 'application/json' } });
}
