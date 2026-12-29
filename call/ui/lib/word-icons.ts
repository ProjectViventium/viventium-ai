import { macKey } from './mac-key.js';
import type { WordList } from './word-list';

const url = (id: string) => '/api/token/settings?suggestions=1&icon=' + encodeURIComponent(id);

type Store = {
  keys: string[];
  get(id: string): Promise<Blob | undefined>;
  put(id: string, blob: Blob): Promise<unknown>;
  remove(id: string): Promise<unknown>;
  close?(): void;
};

// The Mac uses loopback and the paired phone uses HTTPS. Some web views
// still deny Cache Storage. Keep the fallback separate from unsent messages.
async function openStore(name: string): Promise<Store> {
  try {
    const cache = await caches.open(name);
    const keys = await cache.keys();
    return {
      keys: keys.map((key) => new URL(key.url).searchParams.get('icon')!),
      get: async (id) => (await cache.match(url(id)))?.blob(),
      put: (id, blob) => cache.put(url(id), new Response(blob)),
      remove: (id) => cache.delete(url(id)),
    };
  } catch {
    const open = indexedDB.open(name, 1);
    open.onupgradeneeded = () => open.result.createObjectStore('icons');
    const db = await result(open);
    db.onversionchange = () => db.close();
    const store = (mode: IDBTransactionMode = 'readonly') =>
      db.transaction('icons', mode).objectStore('icons');
    try {
      return {
        keys: (await result(store().getAllKeys())) as string[],
        get: (id) => result(store().get(id)),
        put: (id, blob) => result(store('readwrite').put(blob, id)),
        remove: (id) => result(store('readwrite').delete(id)),
        close: () => db.close(),
      };
    } catch (error) {
      db.close();
      throw error;
    }
  }
}

function result<T>(request: IDBRequest<T>) {
  return new Promise<T>((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

async function clearStores(name: string) {
  try {
    indexedDB.deleteDatabase(name);
  } catch {
    // Private browsing can deny access to either store independently.
  }
  try {
    await caches.delete(name);
  } catch {
    // No Cache Storage on this page.
  }
}

export function appIcons(list: WordList) {
  const name = macKey('viv.app-icons');
  let images = new Map<string, string>();
  const listeners = new Set<() => void>();
  let pending: AbortController | undefined;
  let fetching: Set<string> | undefined;
  let ready = Promise.resolve();

  function publish(next: Map<string, string>) {
    for (const [id, src] of images) if (!next.has(id)) URL.revokeObjectURL(src);
    images = next;
    for (const listener of listeners) listener();
  }

  async function load(ids: Set<string>, online: boolean, signal: AbortSignal) {
    const store = name ? await openStore(name).catch(() => undefined) : undefined;
    try {
      if (signal.aborted) return;
      const saved = store?.keys ?? [];
      if (store && online) {
        await Promise.all(saved.filter((id) => !ids.has(id)).map((id) => store.remove(id)));
      }
      const missing = [...ids].filter((id) => !images.has(id));
      const hits = await Promise.all(
        missing.map((id) =>
          saved.includes(id) ? store?.get(id).catch(() => undefined) : undefined
        )
      );
      if (signal.aborted) return;
      const next = new Map(images);
      hits.forEach((blob, i) => {
        if (blob?.type === 'image/png') next.set(missing[i], URL.createObjectURL(blob));
      });
      if (next.size !== images.size) publish(next);
      if (!online) return;

      // Requests issued together share the Mac's single batch of Finder icons.
      const fresh = new Map(next);
      await Promise.all(
        missing
          .filter((id) => !next.has(id))
          .map(async (id) => {
            try {
              const reply = await fetch(url(id), { priority: 'low', signal });
              if (signal.aborted) return;
              if (reply.status === 401 || reply.status === 403) return list.unpaired();
              if (!reply.ok) return;
              const blob = await reply.blob();
              if (signal.aborted || blob.type !== 'image/png' || !blob.size) return;
              fresh.set(id, URL.createObjectURL(blob));
              await store?.put(id, blob);
            } catch {
              // A missing picture or full store never holds up the words.
            }
          })
      );
      if (signal.aborted) {
        for (const [id, src] of fresh) if (!next.has(id)) URL.revokeObjectURL(src);
      } else if (fresh.size !== next.size) publish(fresh);
    } finally {
      if (fetching === ids) fetching = undefined;
      store?.close?.();
    }
  }

  list.subscribe((result) => {
    if (result === 'offline' && images.size) return;
    if (result === 'clear') {
      pending?.abort();
      fetching = undefined;
      publish(new Map());
      if (name) ready = clearStores(name);
      return;
    }
    const ids = new Set(
      list
        .places()
        .filter((row) => row.kind === 'app' && row.icon)
        .map((row) => row.id)
    );
    // A history scan can finish while the same icons are still on the way.
    if (fetching?.size === ids.size && [...fetching].every((id) => ids.has(id))) return;
    pending?.abort();
    const kept = new Map([...images].filter(([id]) => ids.has(id)));
    if (kept.size !== images.size) publish(kept);
    pending = new AbortController();
    fetching = result === 'fresh' ? ids : undefined;
    ready = load(ids, result === 'fresh', pending.signal).catch(() => {});
  });

  return {
    get ready() {
      return ready;
    },
    current: () => images,
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
  };
}
