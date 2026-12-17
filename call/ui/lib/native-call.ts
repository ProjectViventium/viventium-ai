// Their phone's app (ios/): the page's microphone hands the call to the app, which joins this page's own room as its call
// leg (app/api/token `leg`; call/agent.py His), so the call goes on with the phone locked or in another app, where a
// browser's microphone stops. Only in the app, by its typed bridge (window.webkit.messageHandlers.vivCall), never by
// the browser's name. The page keeps the typed chat, files, Stop and sound; while its leg is in, it plays nothing of
// hers (the app does), so her voice is never heard twice on one phone.

export const LEG_OF = 'viv.leg_of'; // (call/agent.py LEG_OF; app/api/token/route.ts)

type Bridge = { postMessage: (message: unknown) => void };
type Holder = { webkit?: { messageHandlers?: { vivCall?: Bridge } } };

// The app's bridge on this page, or null in a browser.
export function nativeCall(where: unknown = globalThis): Bridge | null {
  const bridge = (where as Holder | undefined)?.webkit?.messageHandlers?.vivCall;
  return bridge && typeof bridge.postMessage === 'function' ? bridge : null;
}

// Hand the call over: a leg token for this page's own room, from their Mac, to the app with how she is on the call now
// (Talk, Wing, Listen only). '' when handed over, else why not in one plain sentence (nothing is handed over then).
export async function handOff(
  bridge: Bridge,
  page: { room: string; identity: string },
  mode: string,
  ask: typeof fetch = fetch
): Promise<string> {
  let said: { serverUrl?: unknown; participantToken?: unknown } | null = null;
  try {
    const reply = await ask('/api/token', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ leg: { room: page.room, identity: page.identity } }),
      cache: 'no-store',
    });
    if (reply.ok) said = await reply.json();
  } catch {
    return 'Viventium could not be reached. Is your Mac on the same Wi-Fi?';
  }
  if (typeof said?.serverUrl !== 'string' || typeof said?.participantToken !== 'string')
    return 'The call could not start. Try again in a moment.';
  bridge.postMessage({ serverUrl: said.serverUrl, token: said.participantToken, mode });
  return '';
}

// Whether this page's own call leg is in the room: a participant whose token, signed by their Mac, names this page.
export function legIn(
  page: string | undefined,
  others: Iterable<{ attributes?: Readonly<Record<string, string>> }>
): boolean {
  if (!page) return false;
  for (const one of others) if (one.attributes?.[LEG_OF] === page) return true;
  return false;
}
