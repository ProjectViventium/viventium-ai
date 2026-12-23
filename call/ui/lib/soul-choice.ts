'use client';

import { useSyncExternalStore } from 'react';
import { savedArt } from './soul/art-format.js';
import { catalog } from './soul/bodies/catalog.js';

// Whether Soulface is on, and which face it is, is one choice for the Mac and its phones: the Mac keeps it (settings/service.py).
// Each device holds a copy, so that it draws at once, and follows the Mac's.
export type SoulBody = keyof typeof catalog;
export const SOUL_BODIES = Object.keys(catalog) as SoulBody[];
// The phone offers every face this Mac has. Art stays on the device it was added on.
export const PHONE_BODIES = SOUL_BODIES.filter((id) => id !== 'art');
const KEY = 'viventium.soul.body';
const ART = 'viventium.soul.art';
const SHOWN = 'viventium.soul.shown';
const BESIDE = 'viventium.soul.beside'; // (the Mac's choice while this device shows a picture of its own instead)
const PICKED = 'viventium.soul.picked'; // (when a face was last picked by hand on this device)
const CHANGED = 'viv:soul-body';
type Choice = { body: SoulBody; art?: string; dots?: boolean };
const initial: Choice = { body: 'field' };
const known = (name?: string | null) => SOUL_BODIES.find((id) => id === name && id !== 'art');
let current: Choice | undefined;
let temporary = false;

function saved(): Choice {
  try {
    const value = window.localStorage.getItem(KEY);
    const art = savedArt(window.localStorage.getItem(ART));
    const body = SOUL_BODIES.find((id) => id === value && (id !== 'art' || art)) ?? 'field';
    return { body, art, dots: window.localStorage.getItem(SHOWN) === 'dots' };
  } catch {
    return initial;
  }
}

function refresh() {
  const next = saved();
  if (next.body !== current?.body || next.art !== current?.art || next.dots !== current?.dots)
    current = next;
}

function snapshot() {
  return (current ??= saved());
}

function choose(body: SoulBody) {
  const { art, body: before, dots } = snapshot();
  if (!SOUL_BODIES.includes(body) || (body === 'art' && !art) || body === before) return;
  try {
    window.localStorage.setItem(KEY, body);
    if (body === 'art') window.localStorage.setItem(BESIDE, before);
    temporary = false;
  } catch {
    temporary = true; // Keep the selection for this session if storage is unavailable.
  }
  current = { body, art, dots };
  window.dispatchEvent(new Event(CHANGED));
}

// Picked by hand. Until its save has reached the Mac, what the Mac tells is older than this.
function pick(body: SoulBody) {
  try {
    window.localStorage.setItem(PICKED, String(Date.now()));
  } catch {
    // Without storage no other view of this device follows it either.
  }
  choose(body);
}
function picking() {
  try {
    return Math.abs(Date.now() - Number(window.localStorage.getItem(PICKED))) < 3000;
  } catch {
    return false;
  }
}

// The Mac's choice, as last read. A picture of this device's own stays until another face is chosen, here or anywhere.
// Answers with the face chosen here when the Mac keeps none yet. Only the Mac's own window hands it over: a phone that asked
// first would put its face on the Mac.
export function followSoul({ shown, face }: { shown?: string; face?: string }): string | undefined {
  const { body, art, dots = false } = snapshot();
  const next = known(face);
  let own: string | null = null;
  try {
    if (shown) window.localStorage.setItem(SHOWN, shown);
    if (body === 'art' && next) {
      own = window.localStorage.getItem(BESIDE) ?? next;
      window.localStorage.setItem(BESIDE, own);
    }
    if (!face && body !== 'art') own = window.localStorage.getItem(KEY);
  } catch {
    // Without storage the choice is followed for this visit.
  }
  if (shown && dots !== (shown === 'dots')) {
    current = { body, art, dots: !dots };
    window.dispatchEvent(new Event(CHANGED));
  }
  if (next && next !== own) choose(next);
  return face ? undefined : known(own);
}

// A failed replacement must leave the last good picture and selection intact.
export function saveArt(art?: string) {
  let body: SoulBody = art ? 'art' : 'field';
  try {
    if (!art) body = known(window.localStorage.getItem(BESIDE)) ?? body;
    if (art) window.localStorage.setItem(ART, art);
    else window.localStorage.removeItem(ART);
  } catch {
    throw new Error('Cannot save art on this device. Check available storage.');
  }
  current = { ...snapshot(), art };
  if (current.body !== body) choose(body);
  else window.dispatchEvent(new Event(CHANGED));
}

// Audio levels can cause frequent renders. Consult storage only on first use or a preference change.
export const soulBodyPreference = {
  read: () => snapshot().body,
  shown: () => (snapshot().dots ? ('dots' as const) : ('soulface' as const)),
  picking,
  subscribe(notify: () => void) {
    if (!temporary) refresh();
    const changed = (event: StorageEvent) => {
      if (event.key !== null && ![KEY, ART, SHOWN].includes(event.key)) return;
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
  return [body, pick, art];
}
