'use client';

import { useSyncExternalStore } from 'react';
import { savedArt } from './soul/art-format.js';
import { catalog } from './soul/bodies/catalog.js';

// Whether Soulface is on, which face it is and a picture of the person's own are one choice for the Mac and its phones: the
// Mac keeps them (settings/service.py). Each device holds a copy, so that it draws at once, and follows the Mac's.
export type SoulBody = keyof typeof catalog;
export const SOUL_BODIES = Object.keys(catalog) as SoulBody[]; // (the list of the Mac's pickers and of the phone's)
const KEY = 'viventium.soul.body';
const ART = 'viventium.soul.art';
const NAME = 'viventium.soul.art.name'; // (the Mac's name for that picture; without one it was added before the Mac kept it)
const STANDS = 'viventium.soul.art.stands'; // (that picture is the face: the iPhone app writes the last face it knows into KEY)
const SHOWN = 'viventium.soul.shown';
const PICKED = 'viventium.soul.picked'; // (when a face was last picked by hand on this device, or its save was over)
const SENDING = 'viventium.soul.sending'; // (when a face picked by hand set out for the Mac; gone once that save is over)
const CHANGED = 'viv:soul-body';
type Choice = { body: SoulBody; art?: string; name?: string; dots?: boolean };
const initial: Choice = { body: 'brain' };
let current: Choice | undefined;
let temporary = false;
let wanted: string | undefined; // (the Mac's face, as last told or picked)
let taking = ''; // (the picture on its way here)
let due: string | undefined; // (the picture the Mac last named)
let given = -Infinity; // (when the picture from before was last handed over)
let tries = 0;
let sent = 0; // (the saves of faces picked by hand in this view)

function saved(): Choice {
  try {
    const art = savedArt(window.localStorage.getItem(ART));
    const value = window.localStorage.getItem(STANDS) ? 'art' : window.localStorage.getItem(KEY);
    const body = SOUL_BODIES.find((id) => id === value && (id !== 'art' || art)) ?? initial.body;
    const name = (art && window.localStorage.getItem(NAME)) || undefined;
    return { body, art, name, dots: window.localStorage.getItem(SHOWN) === 'dots' };
  } catch {
    return initial;
  }
}

function refresh() {
  const next = saved();
  if (
    next.body !== current?.body ||
    next.art !== current?.art ||
    next.name !== current?.name ||
    next.dots !== current?.dots
  )
    current = next;
}

function snapshot() {
  return (current ??= saved());
}

function choose(body: SoulBody) {
  const now = snapshot();
  if (!SOUL_BODIES.includes(body) || (body === 'art' && !now.art) || body === now.body) return;
  try {
    window.localStorage.setItem(KEY, body);
    if (body === 'art') window.localStorage.setItem(STANDS, 'yes');
    else window.localStorage.removeItem(STANDS);
    if (!now.art || window.localStorage.getItem(ART) === now.art) temporary = false;
  } catch {
    temporary = true; // Keep the selection for this session if storage is unavailable.
  }
  current = { ...now, body };
  window.dispatchEvent(new Event(CHANGED));
}

// Picked by hand. Until its save has reached the Mac, what the Mac tells is older than this.
function pick(body: SoulBody) {
  try {
    window.localStorage.setItem(PICKED, String(Date.now()));
  } catch {
    // Without storage no other view of this device follows it either.
  }
  wanted = body;
  choose(body);
}
// That save can take as long as the Mac needs: the face picked is held until it is over, and a moment longer, for an answer
// that was asked for before. One that is never over (the page was closed) holds it for a minute.
export function holdFace(save: Promise<unknown>) {
  const mine = ++sent;
  const over = () => {
    if (mine !== sent) return; // (a later one is on its way)
    try {
      window.localStorage.setItem(PICKED, String(Date.now()));
      window.localStorage.removeItem(SENDING);
    } catch {
      // As in pick.
    }
  };
  try {
    window.localStorage.setItem(SENDING, String(Date.now()));
  } catch {
    // As in pick.
  }
  save.then(over, over);
}
function picking() {
  try {
    const since = (key: string) => Math.abs(Date.now() - Number(window.localStorage.getItem(key)));
    return since(PICKED) < 3000 || since(SENDING) < 60000;
  } catch {
    return false;
  }
}

// The picture the Mac keeps, or none: this device's copy, which goes with its name.
function hold(art?: string, name?: string) {
  try {
    if (art && name) {
      window.localStorage.setItem(ART, art);
      window.localStorage.setItem(NAME, name);
    } else {
      window.localStorage.removeItem(ART);
      window.localStorage.removeItem(NAME);
    }
    temporary = false;
  } catch {
    temporary = true;
  }
  current = { ...snapshot(), art, name };
  window.dispatchEvent(new Event(CHANGED));
}

// Taken away here: a copy the Mac never kept goes too, or it would be handed over again.
export function takeAway() {
  if (snapshot().name) return; // (followSoul lets that one go, with the face from before)
  if (snapshot().body === 'art')
    choose(wanted && wanted !== 'art' ? (wanted as SoulBody) : initial.body);
  hold();
}

async function take(name: string, phone: boolean, again = true) {
  if (taking === name) return;
  taking = name;
  try {
    const from = phone ? '/api/token/settings' : '/api/settings';
    const reply = await fetch(from + '?art=' + name, { cache: 'no-store' });
    if (!reply.ok) return;
    let text = '';
    const bytes = new Uint8Array(await reply.arrayBuffer());
    for (let i = 0; i < bytes.length; i += 8192)
      text += String.fromCharCode(...bytes.subarray(i, i + 8192));
    const art = savedArt('data:image/png;base64,' + btoa(text));
    if (!art || taking !== name) return; // (another one, or none, since)
    hold(art, name);
    if (wanted === 'art') choose('art');
  } catch {
    // Away from the Mac, what is here stays. It is asked for once more, and again with the next look.
  } finally {
    if (taking === name) taking = '';
    const missing = () => due === name && snapshot().name !== name;
    if (again && missing()) setTimeout(() => missing() && void take(name, phone, false), 3000);
  }
}

// The Mac's choice, as last read. Answers with what was chosen or added here when the Mac keeps none yet. Only the Mac's own
// window hands that over: a phone that asked first would put its face on the Mac.
export function followSoul(
  told: { shown?: string; face?: string; art?: string },
  phone = false
): { face?: string; art?: string; older?: true } | undefined {
  const { shown, face, art: kept } = told;
  const { body, art, name, dots = false } = snapshot();
  const older = !phone && kept === '' && !name && art; // (added here before the Mac kept it)
  wanted = face;
  if (kept !== undefined) due = kept;
  try {
    if (shown) window.localStorage.setItem(SHOWN, shown);
  } catch {
    // Without storage the choice is followed for this visit.
  }
  if (shown && dots !== (shown === 'dots')) {
    current = { ...snapshot(), dots: !dots };
    window.dispatchEvent(new Event(CHANGED));
  }
  if (kept && kept !== name) void take(kept, phone);
  else if (kept !== undefined) taking = '';
  const since = Date.now() - given;
  const hand = older && tries < 3 && since > 30000; // (one that did not arrive is handed over again)
  if (face && !(older && body === 'art' && (hand || since < 30000))) choose(face as SoulBody);
  if (kept === '' && name) {
    if (snapshot().body === 'art') choose(initial.body);
    hold();
  }
  let own: string | null = null;
  try {
    own = window.localStorage.getItem(KEY);
  } catch {
    // Nothing kept here.
  }
  const mine = face ? undefined : SOUL_BODIES.find((id) => id === own && id !== 'art');
  if (hand) {
    given = Date.now();
    tries++;
    return { art, older: true, ...(body === 'art' ? {} : { face: face || body }) };
  }
  return mine && { face: mine };
}

// Audio levels can cause frequent renders. Consult storage only on first use or a preference change.
export const soulBodyPreference = {
  read: () => snapshot().body,
  shown: () => (snapshot().dots ? ('dots' as const) : ('soulface' as const)),
  picking,
  subscribe(notify: () => void) {
    if (!temporary) refresh();
    const changed = (event: StorageEvent) => {
      if (event.key !== null && ![KEY, ART, NAME, STANDS, SHOWN].includes(event.key)) return;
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
