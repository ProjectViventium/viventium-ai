'use client';

import { useSyncExternalStore } from 'react';
import { savedArt } from './soul/art-format.js';
import { catalog } from './soul/bodies/catalog.js';

// A local appearance preference. The existing presence setting alone decides whether Soulface is on.
export type SoulBody = keyof typeof catalog;
export const SOUL_BODIES = Object.keys(catalog) as SoulBody[];
// The phone offers every face this Mac has. Art stays on the device it was added on.
export const PHONE_BODIES = SOUL_BODIES.filter((id) => id !== 'art');
const KEY = 'viventium.soul.body';
const ART = 'viventium.soul.art';
const CHANGED = 'viv:soul-body';
type Choice = { body: SoulBody; art?: string };
const initial: Choice = { body: 'field' };
let current: Choice | undefined;
let temporary = false;

function saved(): Choice {
  try {
    const value = window.localStorage.getItem(KEY);
    const art = savedArt(window.localStorage.getItem(ART));
    const body = SOUL_BODIES.find((id) => id === value && (id !== 'art' || art)) ?? 'field';
    return { body, art };
  } catch {
    return initial;
  }
}

function refresh() {
  const next = saved();
  if (next.body !== current?.body || next.art !== current?.art) current = next;
}

function snapshot() {
  return (current ??= saved());
}

function choose(body: SoulBody) {
  const { art } = snapshot();
  if (!SOUL_BODIES.includes(body) || (body === 'art' && !art) || body === current?.body) return;
  try {
    window.localStorage.setItem(KEY, body);
    temporary = false;
  } catch {
    temporary = true; // Keep the selection for this session if storage is unavailable.
  }
  current = { body, art };
  window.dispatchEvent(new Event(CHANGED));
}

// A failed replacement must leave the last good picture and selection intact.
export function saveArt(art?: string) {
  const body = art ? 'art' : 'field';
  try {
    if (art) window.localStorage.setItem(ART, art);
    else window.localStorage.removeItem(ART);
  } catch {
    throw new Error('Cannot save art on this device. Check available storage.');
  }
  current = { body: snapshot().body, art };
  if (current.body !== body) choose(body);
  else window.dispatchEvent(new Event(CHANGED));
}

// Audio levels can cause frequent renders. Consult storage only on first use or a preference change.
export const soulBodyPreference = {
  read: () => snapshot().body,
  subscribe(notify: () => void) {
    if (!temporary) refresh();
    const changed = (event: StorageEvent) => {
      if (event.key !== KEY && event.key !== ART && event.key !== null) return;
      refresh();
      temporary = false;
      notify();
    };
    window.addEventListener('storage', changed);
    window.addEventListener(CHANGED, notify);
    return () => {
      window.removeEventListener('storage', changed);
      window.removeEventListener(CHANGED, notify);
    };
  },
  choose,
};

export function useSoulBody(): [SoulBody, (next: SoulBody) => void, string | undefined] {
  const { body, art } = useSyncExternalStore(soulBodyPreference.subscribe, snapshot, () => initial);
  return [body, choose, art];
}
