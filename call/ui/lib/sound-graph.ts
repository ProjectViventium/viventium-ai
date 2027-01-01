import { LocalAudioTrack, type Room, type Track } from 'livekit-client';
import { callLevel } from './call-level';
import { macWindow } from './start-call';

// While one AudioContext lives in this page, WebKit has the Mac's sound card work in steps of 128 frames (2.7 ms) instead of
// 1024. On a busy Mac many of those come too late, and each is a hole in her voice (175: of ten sentences six were torn with
// one, one without). Suspending it changes nothing, only closing does; and to open or close one in the middle of a word is a
// hole itself, in hers and in what the microphone hears. So in the Mac app's window this file alone opens and closes them, and
// only while she is not to be heard. Other browsers and the phone's page do as before.

const HEARD = -50; // dB: from here on something of her voice sounds
const THEIRS = -45; // dB: from here on somebody may be speaking at the microphone
const REST = 200; // ms without it: nothing is to be heard (longer than between two words)
const ROOM = 8000; // ms: the lowest a microphone was in them is its room, and who waited so long for quiet waits no more

let heard = -Infinity; // (when she was last to be heard here)
let her: ReturnType<typeof callLevel> | undefined;
let look: ReturnType<typeof setInterval> | undefined;
const leaving = new Set<AudioContext>();
const microphones = new WeakSet<AudioContext>();

const silent = () => performance.now() - heard > REST;
const shut = (context: AudioContext) => void context.close().catch(() => undefined);

/** Her voice in this window, while there is one: what everything here waits for. */
export function followHer(track: Track | undefined): () => void {
  if (!track || !macWindow()) return () => undefined;
  const mine = (her = callLevel(track));
  clearInterval(look);
  look = setInterval(() => {
    if (mine.db() > HEARD) heard = performance.now();
    else if (leaving.size && silent() && !mine.lost()) {
      leaving.forEach(shut);
      leaving.clear();
    }
  }, 25);
  return () => {
    mine.close();
    if (her !== mine) return;
    her = undefined;
    clearInterval(look);
    leaving.forEach(shut); // (her track is gone: nothing of it sounds)
    leaving.clear();
  };
}

/** Whether a sound graph may be opened now. Without a reading for 2 s whoever waits is let go; to close one waits for a real one. */
export const mayOpen = () => !macWindow() || silent();

/** A sound graph, or none while she is to be heard: then its user does without. */
export function openGraph(talk = false): AudioContext | undefined {
  if (!mayOpen()) return;
  // Talk disconnects its microphone before giving the context back. Never resume a note player with it.
  if (talk) {
    for (const context of leaving) {
      if (!microphones.has(context)) continue;
      leaving.delete(context);
      void context.resume().catch(() => undefined);
      return context;
    }
  }
  const context = new AudioContext();
  if (talk) microphones.add(context);
  return context;
}

/** For who got none: runs it once one may be opened. What it returns takes the wish back. */
export function whenQuiet(run: () => void): () => void {
  const wait = setInterval(() => {
    if (!mayOpen()) return;
    clearInterval(wait);
    run();
  }, 50);
  return () => clearInterval(wait);
}

/** Gives it back: silent now, and closed now or as soon as she is not to be heard. */
export function closeGraph(context: AudioContext | undefined): void {
  if (!context || context.state === 'closed') return;
  if (!macWindow() || !her || (silent() && !her.lost())) shut(context);
  else {
    void context.suspend().catch(() => undefined); // (that alone changes nothing for the sound card)
    leaving.add(context);
  }
}

/** Whether it is quiet on a microphone, by the call's own count: little louder than its room ever is. That is known after 8 s,
 * for in the middle of a sentence there is nothing but the voice; where nothing is counted nobody knows. `waited`: ms somebody
 * has waited for quiet by now. `anew`: it is another microphone. */
export function quietOn(track: Track) {
  const level = callLevel(track);
  let last: { at: number; db: number }[] = [];
  let from = performance.now();
  let sounded = performance.now();
  return {
    now: (waited = 0): boolean => {
      const at = performance.now();
      const db = level.db();
      if (db > -Infinity && at > from) last.push({ at, db });
      last = last.filter((one) => at - one.at < ROOM);
      const room = at - from > ROOM ? Math.min(...last.map((one) => one.db)) : -Infinity;
      if (waited < ROOM && !(db > -Infinity && db <= Math.max(THEIRS, room + 6))) sounded = at;
      return at - sounded > REST;
    },
    anew: () => {
      last = [];
      from = performance.now() + REST; // (the count tells of the microphone before for a moment longer)
    },
    db: level.db,
    close: level.close,
  };
}

/** Told of each piece of a microphone's sound how loud and how long it is: whether nothing comes from it any more. Exact silence
 * alone does not say that, for some cut out whatever is no voice. One that let its room be heard for 8 s, without a gap, does
 * not: silent for 3 s it is muted or off. -Infinity: nobody knows. */
export function soundless() {
  let room = 0;
  let none = 0;
  return (db: number, ms: number): boolean => {
    if (db === -Infinity) none = 0;
    else if (db > -100) [none, room] = [0, (none ? 0 : room) + (db < THEIRS ? ms : 0)];
    else [none, room] = [none + ms, room < ROOM ? 0 : room];
    return none > 3000 && room >= ROOM;
  };
}

/** The call library opens one for every room and keeps it, and one more for 200 ms at each start of the microphone, to say
 * that it is silent (nothing here asks for that). In the Mac's window it plays her without either. */
export function noGraphOfItsOwn(room: Room): void {
  if (!macWindow()) return;
  (room as unknown as { acquireAudioContext: () => Promise<void> }).acquireAudioContext =
    async () => undefined;
  LocalAudioTrack.prototype.checkForSilence = async () => false;
}
