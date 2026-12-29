import { macKey } from './mac-key.js';

// One list per page. Neither the draft nor the usage counts go to the Mac.
const address = '/api/token/settings?suggestions=1';

type Source = 'chatgpt' | 'claude' | 'grok';
type Command = { id: string; name: string; about: string; from: Source[] };
type Place = {
  id: string;
  name: string;
  kind: 'computer' | 'app' | 'website';
  icon: boolean;
  quiet?: boolean;
};
type Catalog = { commands: Command[]; places: Place[]; stamp: string };
export type Row = Command & {
  kind: 'gif' | 'command' | Place['kind'];
  icon?: boolean;
  quiet?: boolean;
};
const computer: Row = { kind: 'computer', id: 'computer', name: 'Computer', about: '', from: [] };
const gif: Row = { kind: 'gif', id: 'gif', name: 'GIF', about: 'Search for a GIF', from: [] };

function read(key: string | null) {
  if (!key) return null;
  try {
    return JSON.parse(localStorage.getItem(key) ?? 'null');
  } catch {
    return null;
  }
}

function save(key: string | null, value: unknown) {
  if (!key) return;
  try {
    if (value) localStorage.setItem(key, JSON.stringify(value));
    else localStorage.removeItem(key);
  } catch {
    // The open page still has its copy.
  }
}

function valid(data: Catalog | null): data is Catalog {
  return (
    !!data &&
    typeof data.stamp === 'string' &&
    !!data.stamp &&
    Array.isArray(data.places) &&
    data.places.every(
      (item) =>
        item &&
        typeof item.id === 'string' &&
        typeof item.name === 'string' &&
        !!item.name.trim() &&
        ['computer', 'app', 'website'].includes(item.kind) &&
        typeof item.icon === 'boolean' &&
        (item.quiet === undefined || typeof item.quiet === 'boolean')
    ) &&
    Array.isArray(data.commands) &&
    data.commands.every(
      (item) =>
        item &&
        typeof item.id === 'string' &&
        typeof item.name === 'string' &&
        !!item.name.trim() &&
        typeof item.about === 'string' &&
        Array.isArray(item.from) &&
        item.from.every((source) => ['chatgpt', 'claude', 'grok'].includes(source))
    )
  );
}

type Result = 'fresh' | 'offline' | 'clear';

export function wordList() {
  // Older pages kept base64 here, competing with drafts and unsent lines.
  save('viv.words.pictures', null);
  const listeners = new Set<(result: Result) => void>();
  const stored = macKey('viv.words.1');
  const usage = macKey('viv.words.used');
  if (stored !== 'viv.words.1') {
    save('viv.words.1', null);
    save('viv.words.used', null);
  }
  const kept = read(stored);
  const counts: Record<string, number> = { ...read(usage) };
  const key = (row: Row) => row.kind + ':' + row.id;
  const count = (row: Row) => Number(counts[key(row)]) || 0;

  function prepare(catalog: Catalog | null) {
    const commands: Row[] = [];
    for (const item of catalog?.commands ?? []) {
      if (item.name.toLowerCase() !== 'gif') commands.push({ ...item, kind: 'command' });
    }
    const apps: Row[] = [],
      sites: Row[] = [];
    for (const place of catalog?.places ?? []) {
      if (place.kind === 'computer') continue;
      const group = place.kind === 'app' ? apps : sites;
      group.push({ ...place, from: [], about: '' });
    }
    // Stable sort retains the Mac's recent order among equally used items.
    for (const group of [commands, apps, sites]) group.sort((a, b) => count(b) - count(a));
    return { '/': [gif, ...commands], '@': [computer, ...apps, ...sites] };
  }
  let current = valid(kept) ? kept : null;
  let rows = prepare(current);
  // A restored draft can contain a site chosen before the page closed. The existing
  // usage key names that choice. Mark it only in text, never add it to suggestions
  // or read browsing history to redraw the field.
  let labels: Row[] | undefined;
  function places() {
    if (labels || !current) return labels ?? rows['@'];
    labels = [...rows['@']];
    const known = new Set(labels.map(key));
    for (const id of Object.keys(counts)) {
      if (id.startsWith('website:web:') && !known.has(id)) {
        labels.push({
          kind: 'website',
          name: id.slice('website:web:'.length),
          id: id.slice('website:'.length),
          about: '',
          from: [],
        });
      }
    }
    return labels;
  }

  let checked = 0;
  let checking = true;
  let due = false;
  let wanted = false;

  function notify(result: Result) {
    for (const listener of listeners) listener(result);
  }

  function replace(catalog: Catalog | null, sitesPending = false) {
    current = catalog;
    rows = prepare(current);
    labels = undefined;
    // Sites from the browser's history never leave memory. The kept copy is then asked for whole next time.
    const places = catalog?.places.filter((place) => !place.quiet);
    const whole = places?.length === catalog?.places.length;
    save(stored, whole ? catalog : { ...catalog, places, stamp: catalog?.stamp + '~' });
    if (sitesPending) return;
    const ids = new Set([...rows['/'], ...rows['@']].map(key));
    for (const id of Object.keys(counts)) if (!ids.has(id)) delete counts[id];
    save(usage, catalog && Object.keys(counts).length ? counts : null);
  }

  function unpaired() {
    checked = Date.now();
    replace(null);
    notify('clear');
  }

  // The browsers' history is read for an open @ list only, never because the page came up.
  async function refresh(sites = false) {
    let pending = false;
    const previous = current;
    let result: Result = 'offline';
    try {
      const stamp = current ? '&stamp=' + encodeURIComponent(current.stamp) : '';
      const reply = await fetch(address + (sites ? '&sites=1' : '') + stamp, {
        cache: 'no-store',
        priority: 'low',
      });
      if (reply.status === 401 || reply.status === 403) return unpaired();
      const data = reply.ok ? await reply.json() : null;
      // An icon request can report unpairing while this answer is in flight.
      if (current !== previous) return;
      if (sites && reply.status === 304) {
        due = wanted = false;
        return;
      }
      if (reply.status === 304) {
        result = 'fresh';
      } else if (valid(data)) {
        replace(data, !sites && reply.headers.has('X-Sites-Pending'));
        result = 'fresh';
      }
      due = !sites && result === 'fresh' && reply.headers.has('X-Sites-Pending');
      pending = due && wanted;
    } catch {
      // Keep the last usable answer through a restart or lost connection.
    } finally {
      checked = Date.now();
      checking = pending;
    }
    notify(result);
    if (pending) void refresh(true);
    else if (sites) wanted = false;
  }

  globalThis.window?.addEventListener?.('viv:unpaired', unpaired);

  return {
    ready: refresh(),
    opened(places = false) {
      wanted = places;
      const sites = due && wanted;
      if (checking || (!sites && Date.now() - checked <= 60_000)) return;
      checking = true;
      queueMicrotask(() => refresh(sites));
    },
    subscribe(listener: (result: Result) => void) {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    unpaired,
    places,
    rows: (sign: '/' | '@') => rows[sign],
    used(row: Row) {
      if (row.kind === 'gif' || row.kind === 'computer') return;
      // A choice may belong to the snapshot from before a refresh.
      if (!rows[row.kind === 'command' ? '/' : '@'].some((item) => key(item) === key(row))) return;
      counts[key(row)] = count(row) + 1;
      rows = prepare(current);
      labels = undefined;
      save(usage, counts);
    },
  };
}

export type WordList = ReturnType<typeof wordList>;

export const providers = {
  chatgpt: ['ChatGPT', 'openai'],
  claude: ['Claude', 'claude'],
  grok: ['Grok', 'xai'],
} as const;
