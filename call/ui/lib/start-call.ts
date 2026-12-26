// Starting a call or a typed chat, in an order that leaves nothing open when a step fails (a granted
// permission is not a working microphone, and a failed start had left the room or the microphone
// open). A call first takes the microphone for a moment to know it works, then claims the call; then the room opens
// with the microphone off, and only then is the microphone turned on. Whatever fails closes everything it opened and
// gives one plain sentence; the page shows it with Try again. No step here knows the page: each is given (app.tsx), so
// the order is tested on its own (tests/call_page_test.py).

export const SAY = {
  noBrowser: 'This browser cannot use a microphone. Open Viventium AI in Chrome or Safari.',
  blocked:
    'Viventium AI cannot hear you: the microphone is blocked for this page. Allow it (the icon at the left of the address bar), then try again.',
  missing: 'No microphone was found. Connect one, then try again.',
  busy: 'Another app is using the microphone. Close it, then try again.',
  waiting: 'You can type already.',
  starting: 'Viventium AI is still getting ready.',
  unpaired: 'Pair again. Copy your draft and remove attachments before clearing it to continue.',
  // (the app keeps what was sent and what stands in the box, for the same Mac; of a file only its name)
  unpairedKept: 'Pair this iPhone again in Settings. What you wrote is kept.',
  refused: 'This device could not join yet.',
  full: 'Viventium AI has as many conversations open as this Mac takes at once. Close one you no longer use; this one opens by itself.',
  failed: 'Viventium AI could not be reached yet. Trying again.',
  again: 'Viventium AI could not join. Trying again…',
  lost: 'Viventium AI could not answer. Try now, or open Settings.',
  away: 'Your Mac is not answering. What you write is kept and goes to it by itself.',
  // (an iPhone app that does not keep the words itself: they wait in the open page alone)
  awayOpen: 'Your Mac is not answering. What you write goes to it by itself while this stays open.',
  updating: 'Viventium AI is updating and comes back by itself.',
};

/** What is said in place of `problem` while an update moves in: the Mac's app knows it (window.vivUpdates), and nobody
 * has to do anything. What needs somebody stays as it is. */
export function saidNow(problem: string): string {
  const { vivUpdates } = globalThis as typeof globalThis & { vivUpdates?: boolean };
  const away = [SAY.starting, SAY.failed, SAY.again].includes(problem);
  return vivUpdates && away ? SAY.updating : problem;
}

// WebKit exposes the same appearance bridge in both Mac windows. They have no browser toolbar.
export function macWindow() {
  const host = globalThis as typeof globalThis & {
    webkit?: { messageHandlers?: { appearance?: { postMessage?: unknown } } };
  };
  return typeof host.webkit?.messageHandlers?.appearance?.postMessage === 'function';
}

const macMicrophone =
  'Allow Viventium AI in System Settings → Privacy & Security → Microphone, then try again. You can still type.';

// What a refused microphone means, in the user's words (the browser's own error names); anything else: the call failed.
export function microphoneSentence(error: unknown): string {
  if (error instanceof StartProblem) return error.message; // (a step's own plain sentence: lib/native-call.ts)
  const name =
    error && typeof error === 'object' && 'name' in error ? String((error as Error).name) : '';
  if (name === 'NotAllowedError' || name === 'SecurityError' || name === 'PermissionDeniedError')
    return macWindow() ? macMicrophone : SAY.blocked;
  if (
    name === 'NotFoundError' ||
    name === 'OverconstrainedError' ||
    name === 'DevicesNotFoundError'
  )
    return SAY.missing;
  if (name === 'NotReadableError' || name === 'AbortError' || name === 'TrackStartError')
    return SAY.busy;
  return SAY.failed;
}

export class StartProblem extends Error {}

type Media = { getUserMedia?: (constraints: MediaStreamConstraints) => Promise<MediaStream> };

// The microphone taken for a moment and let go: it works now (a permission granted earlier says nothing about a
// microphone unplugged or held by another app since).
export async function microphone(media: Media | undefined): Promise<void> {
  if (!media?.getUserMedia)
    throw new StartProblem(
      macWindow()
        ? 'Voice is unavailable in this window. Reopen Viventium AI or keep typing.'
        : SAY.noBrowser
    );
  let stream: MediaStream;
  try {
    stream = await media.getUserMedia({ audio: true });
  } catch (error) {
    throw new StartProblem(microphoneSentence(error));
  }
  stream.getTracks().forEach((track) => track.stop()); // (the call opens its own)
  if (!stream.getAudioTracks().length) throw new StartProblem(SAY.missing);
}

// Only the route's explicit claim permits a room. A service still starting (503)
// is distinct from a refused request or a missing response.
export function claimResult(status: number) {
  if (status === 204) return true;
  if (status === 503) return false;
  if (status === 403) return 'refused';
  return 'failed';
}

export type Before = {
  microphone: () => Promise<void>; // microphone() above, for a call
  // the call claimed (app/api/token PUT): Viventium can answer; 'full': every conversation she takes at once is open
  claim: () => Promise<ReturnType<typeof claimResult> | 'full'>;
};

// Before the room opens: '' when it may open, else the sentence to show.
export async function ready(typed: boolean, steps: Before): Promise<string> {
  try {
    if (!typed) await steps.microphone();
  } catch (error) {
    return error instanceof StartProblem ? error.message : SAY.failed;
  }
  const claimed = await steps.claim().catch(() => 'failed' as const);
  if (claimed === 'full') return SAY.full;
  if (claimed === 'refused') return SAY.refused;
  if (claimed === 'failed') return SAY.failed;
  return claimed ? '' : SAY.starting;
}

export type Open = {
  connect: () => Promise<void>; // the session started with the microphone off
  microphoneOn: () => Promise<void>; // then the call's microphone on (LiveKit's own, with its pre-connect buffer)
  close: () => Promise<void>; // the session ended and every track it opened stopped
};

// The room, then (a call) the microphone: '' when both are open, else everything closed and the sentence to show.
export async function open(typed: boolean, steps: Open): Promise<string> {
  try {
    await steps.connect();
  } catch {
    await steps.close().catch(() => undefined);
    return SAY.failed;
  }
  if (typed) return '';
  try {
    await steps.microphoneOn();
    return '';
  } catch (error) {
    await steps.close().catch(() => undefined);
    return microphoneSentence(error);
  }
}
