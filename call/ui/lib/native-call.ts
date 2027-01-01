// Their phone's app (ios/): the page's microphone hands the call to the app, which joins this page's own room as its call
// leg (app/api/token `leg`; call/agent.py His), so the call goes on with the phone locked or in another app, where a
// browser's microphone stops. Only in the app, by its typed bridge (window.webkit.messageHandlers.vivCall), never by
// the browser's name. The page keeps the typed chat, files, Stop and sound; while its leg is in, it plays nothing of
// hers (the app does), so her voice is never heard twice on one phone.
import type { ReconnectContext, ReconnectPolicy, Room } from 'livekit-client';
import type { Unsent } from './outbox';
import type { ThreadPosition } from './phone-thread';

declare global {
  interface Window {
    vivCallActive?: boolean;
    vivInlineVoice?: boolean;
    vivNoteCamera?: boolean; // A second, camera-only request is allowed during this note.
    vivFeedback?: (kind: 'selection' | 'snap') => void;
    vivTapped?: { mode: string; left?: number };
    vivDraft?: boolean;
    vivHolds?: boolean; // of that draft, what a page made anew would not have
    vivSavesInput?: boolean; // this page keeps its own draft as they type
    vivWake?: () => void;
    vivChatMuted?: boolean;
    vivSetChatMuted?: (muted: boolean) => void;
    vivSheet?: boolean;
    vivLast?: Said[]; // the last lines of the conversation, from the app (components/app/earlier.ts)
    vivMac?: string; // The same root fingerprint at both addresses of the paired Mac.
    vivUnsent?: Left[]; // what they sent and she does not have yet (lib/outbox.ts)
    vivKeeps?: boolean; // the app gives what waits, and the words in the box, to the page that comes next
    vivStarts?: boolean; // the app opened this window as it began to start her: she comes to this page by herself
    vivHello?: boolean; // a first setup's window: her very first hello is still to come, and Talk goes on by itself behind it (lib/first-hello.ts)
    vivAsLeft?: boolean; // the app shows the window as it was last seen, with the larger thread: the page opens so
    vivTalks?: string; // the mode that was on in this window as the app ended (its id): it goes on again by itself
    vivBeside?: boolean; // another copy of the Mac's app ran as this window was made (lib/kept-pass.ts)
    vivUpdates?: boolean; // an update moves in at this moment, said by the app at each of its looks (lib/start-call.ts)
    vivStays?: boolean; // the app keeps this page while the Mac is away: it says so itself and goes on trying
    vivPhoneSettings?: () => void;
  }
}

// (files: what the record keeps of a file the user sent, never its path or what was read from it)
export type Said = {
  t: number;
  sentAt?: number; // Display only. The record and edit window still use t.
  role: 'user' | 'assistant';
  turn?: string;
  text: string;
  edit?: string | null; // null keeps the Edited label after the revision leaves the edit window
  editSince?: number; // oldest time in the full record when only the newest lines were sent
  note?: {
    id: string;
    kind: 'voice' | 'video' | 'gif';
    at?: number; // Time of the person's original note, before a retry.
    type: string;
    retime?: true;
    credit?: string;
    title?: string;
  };
  preparing?: 'voice' | 'video';
  noteError?: string;
  gone?: (Pick<Said, 't' | 'role' | 'turn'> & { text?: string })[]; // on the first: what was forgotten (core/last_lines.py told)
  elsewhere?: boolean; // (said in another window or on Telegram, not in this page's room: core/last_lines.py told)
  interrupted?: boolean;
  spoken?: boolean; // (theirs, said aloud: lib/one-bubble.ts)
  said?: string; // (theirs, said aloud with files beside: the turn that the page's own line of those files names)
  files?: { name: string; type: string; bytes: number; gif?: string; photo?: string }[];
};

// Audio routing hint for the local paired page. Never an authority to join a room.
export const NATIVE_AUDIO = 'viv.native-audio.v1';
export const LEG_OF = 'viv.leg_of'; // (call/agent.py LEG_OF; app/api/token/route.ts)

type Bridge<Message = unknown> = { postMessage: (message: Message) => void | Promise<boolean> };
type CallBridge = Bridge<{ serverUrl: string; token: string; mode: string; inline?: true }>;
type PairBridge = Bridge<
  | 'retry'
  | 'scan'
  | 'lost'
  | 'unpaired'
  | 'joined'
  | 'apart'
  | 'noteRecording'
  | 'noteEnded'
  | 'muteChat'
  | 'unmuteChat'
  | `tap:${string}`
  | ThreadPosition
  | { glass: string }
  | { box: number[] }
  | { voices: number[][] }
  | { soulMenu: string; center: number; diameter: number }
  | { said: string }
  | { unsent: string }
>;
type Holder = { webkit?: { messageHandlers?: { vivCall?: Bridge; vivPair?: PairBridge } } };

// The app's bridge on this page, or null in a browser.
export function nativeCall(where: unknown = globalThis): CallBridge | null {
  const bridge = (where as Holder | undefined)?.webkit?.messageHandlers?.vivCall;
  return bridge && typeof bridge.postMessage === 'function' ? bridge : null;
}

// The app owns the scan and automatic retries. Older versions only have the call bridge.
export function nativePair(where: unknown = globalThis): PairBridge | null {
  const bridge = (where as Holder | undefined)?.webkit?.messageHandlers?.vivPair;
  return nativeCall(where) && bridge && typeof bridge.postMessage === 'function' ? bridge : null;
}

// An app that can keeps the words that wait to be sent, so they still stand there, and still go, after it was closed: the
// phone's in its protected storage, the Mac's in its window's own until they are hers. A file waits in the open page only: of a
// line with one its words are kept and what it was called, and they go back into the box (left), never to her alone.
const UNSENT = 'viventium.unsent';
// (the bridge both windows of the Mac's app carry, as in lib/start-call.ts; said here again, for this file runs as it is in Node too)
function appearance() {
  const host = globalThis as { webkit?: { messageHandlers?: { appearance?: Partial<Bridge> } } };
  return host.webkit?.messageHandlers?.appearance;
}
export const macWindow = () => typeof appearance()?.postMessage === 'function';
export const noteStorage = (state: 'writing' | 'refused' | 'secure') => {
  if (!macWindow()) return false;
  appearance()?.postMessage?.('note ' + state);
  // A confirmed refusal can survive a restart as one bit. A slow write is
  // inconclusive, so never infer loss from elapsed time or an empty list.
  const key = 'viv.note-refused';
  try {
    const lost = window.localStorage.getItem(key) === '1';
    if (state === 'refused') window.localStorage.setItem(key, '1');
    if (state === 'secure' && lost) window.localStorage.removeItem(key);
    return lost;
  } catch {
    return false;
  }
};
const inWindow = () => {
  try {
    return JSON.parse(window.localStorage.getItem(UNSENT) ?? '[]');
  } catch {
    return [];
  }
};
export type Left = Pick<Unsent, 'key' | 'text' | 'at' | 'later' | 'note' | 'failed'> & {
  origin?: string; // Only the phone mirror needs to distinguish a stale local entry.
  names?: string[];
  edit?: {
    turn: string;
    revision: string;
    was?: number;
    conflict?: string | null;
    replacement: string;
  };
};
const kept = (): Left[] => {
  const lines = nativePair() ? window.vivUnsent : macWindow() && inWindow();
  return Array.isArray(lines) ? lines : [];
};
export const unsentBefore = (): Unsent[] =>
  kept()
    .filter((line) => !line.names && !line.note)
    .map((line) => ({ ...line, files: [], saved: true }));
export const notesBefore = () =>
  kept()
    .filter((line) => line.note)
    .map((line) => (nativePair() ? line : { ...line, origin: window.location.origin }));
export const leftBefore = () => kept().filter((line) => line.names);
export async function keepUnsent(lines: Unsent[], left: Left[] = [], mirror: Left[] = []) {
  const phone = nativePair();
  const unsent = JSON.stringify([
    ...left,
    ...mirror,
    ...lines
      .filter((line) =>
        line.note
          ? line.saved && !line.otherMac && (phone || line.failed)
          : !line.files.length || !line.working
      )
      .map(({ key, text, at, later, files, note, failed }) => ({
        key,
        text,
        at,
        ...(later ? { later } : {}),
        ...(note
          ? { note, failed, origin: globalThis.window?.location?.origin }
          : files.length
            ? { names: files.map((file) => file.name) }
            : {}),
      })),
  ]);
  try {
    // Older apps post without a reply.
    if (phone) return (await phone.postMessage({ unsent })) !== false;
    if (macWindow()) window.localStorage.setItem(UNSENT, unsent);
    return true;
  } catch {
    return false;
  }
}

// LiveKit asks for a retry delay when it detects a loss. WebKit may suspend
// even a zero-delay retry before LiveKit reports a reconnecting room. Keep
// that first observation on the room's own policy, with a monotonic clock.
export class PairedReconnectPolicy implements ReconnectPolicy {
  private readonly policy: ReconnectPolicy;
  firstLoss?: number;

  constructor(policy: ReconnectPolicy) {
    this.policy = policy;
  }

  nextRetryDelayInMs(context: ReconnectContext) {
    const delay = this.policy.nextRetryDelayInMs(context);
    if (delay === null) this.firstLoss = undefined;
    else this.firstLoss ??= performance.now();
    return delay;
  }
}

// A sleeping page can keep retrying an expired room, even without a call.
// Only retire a room still reconnecting after one grace period. The same
// page rejoins via its normal disconnected handler with text and files intact.
const SEAT_MS = 25_000;
export function watchCallReturn(
  room: Pick<Room, 'state' | 'disconnect' | 'options'> & Partial<Pick<Room, 'localParticipant'>>,
  pending: () => boolean
) {
  let timer: number | undefined;
  let armed = false;
  let recovering = false;
  let retiring = false;
  let wasHidden = document.hidden;
  // Stopped by iOS longer than LiveKit keeps a page's seat (about 20 s): its line cannot be resumed, whatever it still
  // says of itself. It is opened again at once, and her room is still there (app/api/token KEPT).
  let ran = Date.now();
  let slept = false;
  const runs = () => {
    const now = Date.now();
    if (now - ran > SEAT_MS) slept = true;
    ran = now;
  };
  const pulse = window.setInterval(runs, 1000);
  const policy = room.options?.reconnectPolicy;
  const clock: { firstLoss?: number } = policy instanceof PairedReconnectPolicy ? policy : {};
  const grace = 5000;
  const wakeGrace = 250;
  const stale = () => room.state === 'reconnecting' || room.state === 'signalReconnecting';
  const clear = () => {
    window.clearTimeout(timer);
    timer = undefined;
    recovering = false;
  };
  const cancel = () => {
    clear();
    armed = window.vivCallActive === true;
  };
  const leave = () => {
    clear();
    slept = false;
    retiring = true;
    void room.disconnect().catch(() => {}); // Leave further recovery to the SDK.
  };
  // A line lost for longer than its seat: LiveKit joins the room again by itself, then always waits two seconds more
  // (RTCEngine minReconnectWait), and its agent hook holds her for gone until a fresh join. That fresh join is made as
  // soon as the server has answered (its answer gives this page a new sid; the list of who is there is no sign).
  let sid = room.localParticipant?.sid;
  const answered = window.setInterval(() => {
    if (room.state !== 'reconnecting') sid = room.localParticipant?.sid;
    if (room.localParticipant?.sid === sid || retiring) return;
    if (!document.hidden && !window.vivCallActive && !pending()) leave();
  }, 50);
  const check = () => {
    if (window.vivCallActive) armed = true;
    if (stale()) clock.firstLoss ??= performance.now();
    if (document.hidden || window.vivCallActive) return clear();
    runs();
    if (slept && !retiring && room.state !== 'disconnected' && !pending()) return leave();
    if (!armed || timer !== undefined || retiring) return;
    // WebKit may deliver the connection event just after the visibility event.
    // Fresh disconnects still get the full SDK recovery interval.
    if (!stale()) {
      timer = window.setTimeout(cancel, grace);
      return;
    }
    // Give queued WebKit state changes a chance to arrive even after a long loss.
    const elapsed = clock.firstLoss === undefined ? 0 : performance.now() - clock.firstLoss;
    const delay = elapsed < wakeGrace ? grace : Math.max(wakeGrace, grace - elapsed);
    recovering = true;
    timer = window.setTimeout(() => {
      cancel();
      if (document.hidden || window.vivCallActive || pending()) return;
      if (stale()) leave();
    }, delay);
  };
  // Swift can resume the scene without a WebKit visibility transition.
  // Duplicate notifications share the existing timer.
  const foreground = (event: Event) => {
    if (event.type === 'viv:wake' || wasHidden) armed = true;
    wasHidden = document.hidden;
    check();
  };
  check();
  window.addEventListener('vivCallActive', check);
  window.addEventListener('viv:wake', foreground);
  document.addEventListener('visibilitychange', foreground);
  return {
    stateChanged() {
      if (!stale()) {
        // Only a real state change resolves the loss. A wake may still see
        // "connected" while the first SDK retry is waiting to run.
        clock.firstLoss = undefined;
        retiring = false;
        return cancel();
      }
      if (recovering) return;
      clear();
      check();
    },
    dispose() {
      clock.firstLoss = undefined;
      window.clearInterval(pulse);
      window.clearInterval(answered);
      cancel();
      window.removeEventListener('vivCallActive', check);
      window.removeEventListener('viv:wake', foreground);
      document.removeEventListener('visibilitychange', foreground);
    },
  };
}

// Hand the call over: a leg token for this page's own room, from the paired Mac, to the app with the current call mode
// (Talk, Quiet, Listen). '' when handed over, else why not in one plain sentence (nothing is handed over then).
export async function handOff(
  bridge: CallBridge,
  page: { room: string; identity: string },
  mode: string,
  ask: typeof fetch = fetch,
  cancel?: AbortSignal,
  inline = false
): Promise<string> {
  const lost = () => {
    if (cancel?.aborted) return '';
    const pairing = nativePair();
    if (!pairing) return 'Could not reach your Mac. Check your connection and try again.';
    if (window.vivHolds ?? window.vivDraft)
      return 'Could not reach your Mac. Your draft is still here.';
    if (!window.vivStays) pairing.postMessage('lost');
    return 'Could not reach your Mac. Viventium AI is reconnecting.';
  };
  let said: { serverUrl?: unknown; participantToken?: unknown } | null = null;
  try {
    const timeout = nativePair() ? AbortSignal.timeout(8000) : undefined;
    const reply = await ask('/api/token', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        leg: { room: page.room, identity: page.identity, ...(inline ? { mode } : {}) },
      }),
      cache: 'no-store',
      signal:
        cancel && timeout ? (AbortSignal.any?.([cancel, timeout]) ?? timeout) : (cancel ?? timeout), // (not there before iOS 17.4)
    });
    if (reply.status === 502 || reply.status === 504) return lost();
    if (reply.ok) said = await reply.json().catch(() => null);
  } catch {
    return lost();
  }
  if (cancel?.aborted) return '';
  if (typeof said?.serverUrl !== 'string' || typeof said?.participantToken !== 'string')
    return TOO_LATE;
  bridge.postMessage({ serverUrl: said.serverUrl, token: said.participantToken, mode });
  return '';
}

export type InlineMode = 'talk' | 'wing' | 'listen';
export type InlineDial = { mode: InlineMode; posted: boolean };

// Nothing the person does waits for the page's own plumbing. A tap on Talk, Quiet or Listen while the page is still
// joining her (just opened, back from another app, after a restart) counts at once, here and in a browser: it is kept,
// shown on its button, and starts by itself the moment she is here. Never later than this: a microphone opening long
// after the tap is not what was asked for. No microphone opens before a tap.
export const KEPT_MS = 20_000; // (from the finger, by the clock on the wall: a Mac that slept meanwhile starts nothing)
// While her ears on this Mac are still on their way, the tap and what is said meanwhile wait longer: as long as she waits
// for one sentence herself (call/ears.py GIVEN). So they do while this page keeps what is said (its microphone is open since
// the tap): a small Mac may need half a minute to start her. Past that nothing is kept, and the page says when talking works.
export const EARS_MS = 90_000;
// Her page opened before a start of hers is through (window.vivStarts): she comes to it by herself, so the tap stands as long as
// that start may take and no longer, whatever the app says of it. What is said meanwhile is kept as long behind that start as
// behind a tap, for her hearing may come after it.
export const START_MS = 360_000;
export function stands(until: number, tapped: number, now: number, keeps: boolean, comes: boolean) {
  if (keeps) until = Math.max(until, tapped + EARS_MS);
  if (comes)
    until = Math.max(until, Math.min(now + (keeps ? EARS_MS : KEPT_MS), tapped + START_MS));
  return until;
}
export const YOU_CAN_TALK = 'You can talk now.';
export const TOO_LATE = 'The call could not start. Try again in a moment.';

// (a Mac without a voice is known as one only once this page is in its room: a tap made before then ends there, unsaid)
export const noVoice = (room: Partial<Pick<Room, 'localParticipant'>>) =>
  room.localParticipant?.permissions?.canPublish === false;

/** Waits until she is here, for a tap already made: false when it was taken back or it took too long. */
export async function whenHere(
  here: () => boolean,
  stop: AbortSignal,
  until: () => number
): Promise<boolean> {
  while (!stop.aborted) {
    if (Date.now() >= until()) return false;
    if (here()) return true;
    await new Promise((resolve) => setTimeout(resolve, 40));
  }
  return false;
}

// A tap can replace a pending leg request. Once posted, only the native
// accept/reject event can release it. It is too late to cancel in the page.
// A tap while the page still joins, or joins again, is kept until the page is in its room (whenHere); a room lost while the
// leg is asked for is asked again in the room that comes back.
export function inlineCalls(
  bridge: CallBridge,
  room: Pick<Room, 'state' | 'name' | 'localParticipant'>,
  show: (dial: InlineDial | null) => void,
  ask: typeof fetch = fetch
) {
  let current: (InlineDial & { controller: AbortController }) | undefined;
  const here = () => room.state === 'connected';
  const reset = () => {
    if (!current) return;
    if (!current.posted) nativePair()?.postMessage('tap:');
    current.controller.abort();
    current = undefined;
    show(null);
  };
  return {
    reset,
    cancel() {
      if (!current?.posted) reset();
    },
    async select(mode: InlineMode, left: number = KEPT_MS) {
      if (current?.posted || window.vivCallActive) return '';
      const same = current?.mode === mode;
      reset();
      if (same || document.hidden) return '';
      const dial: NonNullable<typeof current> = {
        mode,
        posted: false,
        controller: new AbortController(),
      };
      current = dial;
      show({ mode, posted: false });
      // (the app keeps it too, in case this page is lost before the call: ios/Light/Sources/Paired.swift held)
      nativePair()?.postMessage(`tap:${mode}:${Math.round(left)}`);
      const until = Date.now() + left;
      let why;
      for (;;) {
        if (!here() && !(await whenHere(here, dial.controller.signal, () => until))) {
          if (current !== dial) return '';
          reset();
          return TOO_LATE;
        }
        if (current !== dial) return '';
        if (noVoice(room)) {
          reset();
          return '';
        }
        const page = { room: room.name, identity: room.localParticipant.identity };
        const target: CallBridge = {
          postMessage(message) {
            if (
              current !== dial ||
              Date.now() >= until ||
              document.hidden ||
              window.vivCallActive ||
              room.state !== 'connected' ||
              room.name !== page.room ||
              room.localParticipant.identity !== page.identity
            )
              return;
            dial.posted = true;
            show({ mode, posted: true });
            bridge.postMessage({ ...message, inline: true });
          },
        };
        try {
          why = await handOff(target, page, mode, ask, dial.controller.signal, true);
        } catch {
          if (current !== dial) return '';
          reset();
          return TOO_LATE;
        }
        if (current !== dial || dial.posted) return '';
        if (Date.now() >= until) {
          reset();
          return TOO_LATE;
        }
        // (a room lost meanwhile: asked again in the one that comes back)
        const still = room.name === page.room && room.localParticipant.identity === page.identity;
        if (here() && still) break;
      }
      reset();
      return why;
    },
  };
}

// Whether this page's own call leg is in the room: a participant whose token, signed by the paired Mac, names this page.
export function legIn(
  page: string | undefined,
  others: Iterable<{ attributes?: Readonly<Record<string, string>> }>
): boolean {
  if (!page) return false;
  for (const one of others) if (one.attributes?.[LEG_OF] === page) return true;
  return false;
}
