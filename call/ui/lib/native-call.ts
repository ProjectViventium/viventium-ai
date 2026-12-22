// Their phone's app (ios/): the page's microphone hands the call to the app, which joins this page's own room as its call
// leg (app/api/token `leg`; call/agent.py His), so the call goes on with the phone locked or in another app, where a
// browser's microphone stops. Only in the app, by its typed bridge (window.webkit.messageHandlers.vivCall), never by
// the browser's name. The page keeps the typed chat, files, Stop and sound; while its leg is in, it plays nothing of
// hers (the app does), so her voice is never heard twice on one phone.
import type { ReconnectContext, ReconnectPolicy, Room } from 'livekit-client';
import type { ThreadPosition } from './phone-thread';

declare global {
  interface Window {
    vivCallActive?: boolean;
    vivInlineVoice?: boolean;
    vivDraft?: boolean;
    vivWake?: () => void;
    vivChatMuted?: boolean;
    vivSheet?: boolean;
    vivPhoneSettings?: () => void;
  }
}

// Audio routing hint for the local paired page. Never an authority to join a room.
export const NATIVE_AUDIO = 'viv.native-audio.v1';
export const LEG_OF = 'viv.leg_of'; // (call/agent.py LEG_OF; app/api/token/route.ts)

type Bridge<Message = unknown> = { postMessage: (message: Message) => void };
type CallBridge = Bridge<{ serverUrl: string; token: string; mode: string; inline?: true }>;
type PairBridge = Bridge<
  | 'retry'
  | 'scan'
  | 'lost'
  | 'joined'
  | 'apart'
  | 'muteChat'
  | 'unmuteChat'
  | ThreadPosition
  | { glass: string }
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
export function watchCallReturn(
  room: Pick<Room, 'state' | 'disconnect' | 'options'>,
  pending: () => boolean
) {
  let timer: number | undefined;
  let armed = false;
  let recovering = false;
  let retiring = false;
  let wasHidden = document.hidden;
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
  const check = () => {
    if (window.vivCallActive) armed = true;
    if (stale()) clock.firstLoss ??= performance.now();
    if (document.hidden || window.vivCallActive) return clear();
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
      if (stale()) {
        retiring = true;
        void room.disconnect().catch(() => {}); // Leave further recovery to the SDK.
      }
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
      cancel();
      window.removeEventListener('vivCallActive', check);
      window.removeEventListener('viv:wake', foreground);
      document.removeEventListener('visibilitychange', foreground);
    },
  };
}

// Hand the call over: a leg token for this page's own room, from the paired Mac, to the app with the current call mode
// (Talk, Wing, Listen only). '' when handed over, else why not in one plain sentence (nothing is handed over then).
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
    if (window.vivDraft) return 'Could not reach your Mac. Your draft is still here.';
    pairing.postMessage('lost');
    return 'Could not reach your Mac. Viventium is reconnecting.';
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
      signal: cancel && timeout ? AbortSignal.any([cancel, timeout]) : (cancel ?? timeout),
    });
    if (reply.status === 502 || reply.status === 504) return lost();
    if (reply.ok) said = await reply.json().catch(() => null);
  } catch {
    return lost();
  }
  if (cancel?.aborted) return '';
  if (typeof said?.serverUrl !== 'string' || typeof said?.participantToken !== 'string')
    return 'The call could not start. Try again in a moment.';
  bridge.postMessage({ serverUrl: said.serverUrl, token: said.participantToken, mode });
  return '';
}

export type InlineMode = 'talk' | 'wing' | 'listen';
export type InlineDial = { mode: InlineMode; posted: boolean };

// A tap can replace a pending leg request. Once posted, only the native
// accept/reject event can release it. It is too late to cancel in the page.
export function inlineCalls(
  bridge: CallBridge,
  room: Pick<Room, 'state' | 'name' | 'localParticipant'>,
  show: (dial: InlineDial | null) => void,
  ask: typeof fetch = fetch
) {
  let current: (InlineDial & { controller: AbortController }) | undefined;
  const reset = () => {
    if (!current) return;
    current.controller.abort();
    current = undefined;
    show(null);
  };
  return {
    reset,
    cancel() {
      if (!current?.posted) reset();
    },
    async select(mode: InlineMode) {
      if (current?.posted || window.vivCallActive) return '';
      const same = current?.mode === mode;
      reset();
      if (same || document.hidden || room.state !== 'connected') return '';
      const page = { room: room.name, identity: room.localParticipant.identity };
      const dial = { mode, posted: false, controller: new AbortController() };
      current = dial;
      show({ mode, posted: false });
      const target: CallBridge = {
        postMessage(message) {
          if (
            current !== dial ||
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
      let why;
      try {
        why = await handOff(target, page, mode, ask, dial.controller.signal, true);
      } catch {
        if (current !== dial) return '';
        reset();
        return 'The call could not start. Try again in a moment.';
      }
      if (current !== dial || dial.posted) return '';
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
