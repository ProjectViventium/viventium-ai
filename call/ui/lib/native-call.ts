// Their phone's app (ios/): the page's microphone hands the call to the app, which joins this page's own room as its call
// leg (app/api/token `leg`; call/agent.py His), so the call goes on with the phone locked or in another app, where a
// browser's microphone stops. Only in the app, by its typed bridge (window.webkit.messageHandlers.vivCall), never by
// the browser's name. The page keeps the typed chat, files, Stop and sound; while its leg is in, it plays nothing of
// hers (the app does), so her voice is never heard twice on one phone.

declare global {
  interface Window {
    vivCallActive?: boolean;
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
type PairBridge = Bridge<'retry' | 'scan' | 'lost' | 'joined' | 'muteChat' | 'unmuteChat'>;
type Holder = { webkit?: { messageHandlers?: { vivCall?: Bridge; vivPair?: PairBridge } } };

// The app's bridge on this page, or null in a browser.
export function nativeCall(where: unknown = globalThis): Bridge | null {
  const bridge = (where as Holder | undefined)?.webkit?.messageHandlers?.vivCall;
  return bridge && typeof bridge.postMessage === 'function' ? bridge : null;
}

// The app owns the scan and automatic retries. Older versions only have the call bridge.
export function nativePair(where: unknown = globalThis): PairBridge | null {
  const bridge = (where as Holder | undefined)?.webkit?.messageHandlers?.vivPair;
  return nativeCall(where) && bridge && typeof bridge.postMessage === 'function' ? bridge : null;
}

// Pass the token for this page's room from the paired Mac to the app, along with the current call mode
// (Talk, Wing, Listen only). '' when handed over, else why not in one plain sentence (nothing is handed over then).
export async function handOff(
  bridge: Bridge,
  page: { room: string; identity: string },
  mode: string,
  ask: typeof fetch = fetch
): Promise<string> {
  const lost = () => {
    const pairing = nativePair();
    if (!pairing) return 'Could not reach your Mac. Check your connection and try again.';
    if (window.vivDraft) return 'Could not reach your Mac. Your draft is still here.';
    pairing.postMessage('lost');
    return 'Could not reach your Mac. Viventium is reconnecting.';
  };
  let said: { serverUrl?: unknown; participantToken?: unknown } | null = null;
  try {
    const reply = await ask('/api/token', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ leg: { room: page.room, identity: page.identity } }),
      cache: 'no-store',
      ...(nativePair() && { signal: AbortSignal.timeout(8000) }),
    });
    if (reply.status === 502 || reply.status === 504) return lost();
    if (reply.ok) said = await reply.json().catch(() => null);
  } catch {
    return lost();
  }
  if (typeof said?.serverUrl !== 'string' || typeof said?.participantToken !== 'string')
    return 'The call could not start. Try again in a moment.';
  bridge.postMessage({ serverUrl: said.serverUrl, token: said.participantToken, mode });
  return '';
}

// The phone joined this room if a participant's token, signed by the paired Mac, names this page.
export function legIn(
  page: string | undefined,
  others: Iterable<{ attributes?: Readonly<Record<string, string>> }>
): boolean {
  if (!page) return false;
  for (const one of others) if (one.attributes?.[LEG_OF] === page) return true;
  return false;
}
