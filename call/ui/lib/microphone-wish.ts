// "Tap any or tap to turn off": the person's last microphone choice on this page wins. A start still in flight (LiveKit
// does not order an enable and a disable made close together) can unmute or publish the microphone after an off tap;
// while the last choice is off, that is turned off again. With no choice made on the page, nothing is touched. Typed
// state only; nothing but types is imported, so it runs as it is in Node too (tests/microphone_wish.mjs).
import type {
  LocalParticipant,
  LocalTrackPublication,
  Track,
  TrackPublication,
} from 'livekit-client';

type Owner<E> = {
  isMicrophoneEnabled: boolean;
  setMicrophoneEnabled: (on: boolean) => Promise<unknown>;
  on: (event: E, listener: () => void) => unknown;
  off: (event: E, listener: () => void) => unknown;
};

const wishes = new WeakMap<object, boolean>();
const itself = new WeakMap<object, number>(); // (when it went on without a press)
const presses = new WeakMap<object, number>(); // (when the press under way on its controls began)

/** The person (or the menu bar for them) chose the microphone on or off on this page. */
export function wishMicrophone(owner: object, on: boolean): void {
  if (on && typeof window !== 'undefined') window.dispatchEvent(new Event('viv:pause-note'));
  wishes.set(owner, on);
  itself.delete(owner);
  // (the Mac's app keeps it as it is chosen, so it is on again however the app ends: tools/menubar/main.swift keepsTalking)
  const { webkit } = globalThis as typeof globalThis & {
    webkit?: { messageHandlers?: { appearance?: { postMessage?: (said: string) => void } } };
  };
  webkit?.messageHandlers?.appearance?.postMessage?.(on ? 'talks' : 'talks no more');
}

/** Whether it was last chosen on, whatever has become of it since. */
export function wishedOn(owner: object): boolean {
  return wishes.get(owner) === true;
}

/** Talk goes on by itself, for the answer to her first hello (components/app/live.ts): told as it is turned on, and `again`
 * once it is on, unless they chose meanwhile. */
export function cameOnByItself(owner: object, at = Date.now(), again = false): void {
  if (!again || itself.has(owner)) itself.set(owner, at);
}

/** A press on its controls begins, by the pointer or a key; without a time it has had its click. */
export function pressing(owner: object, at?: number): void {
  if (at === undefined) presses.delete(owner);
  else presses.set(owner, at);
}

/** Whether this press that would turn it off began before it lit: they reached for Talk while it was off, so it stays on, once.
 * Any other turns it off at once. */
export function meantOn(owner: object, now = Date.now()): boolean {
  const lit = itself.get(owner);
  const began = presses.get(owner);
  itself.delete(owner);
  return lit !== undefined && began !== undefined && began < lit && now - began < 2000; // (dragged away, a press has no click)
}

/** Whether the microphone was chosen on this page at all, on or off. */
export function choseMicrophone(owner: object): boolean {
  return wishes.has(owner);
}

/** Holds the last choice against a late start (on LiveKit's TrackUnmuted and LocalTrackPublished); returns its cleanup. */
export function holdMicrophoneWish<E>(owner: Owner<E>, events: readonly E[]): () => void {
  const hold = () => {
    if (wishes.get(owner) === false && owner.isMicrophoneEnabled) {
      void owner.setMicrophoneEnabled(false).catch(() => undefined);
    }
  };
  events.forEach((event) => owner.on(event, hold));
  return () => events.forEach((event) => owner.off(event, hold));
}

/** On again is a new microphone, whoever turns it on: what is said in that same moment is kept for her then, as at the first
 * Talk (lib/first-words.ts EARLY). Only un-muted, as LiveKit does it, those words fell before her ears were open. Until
 * then the muted one stays in the room: off is no hang-up (call/agent.py in_the_call). */
export function opensAnew(owner: LocalParticipant): () => void {
  const turn = owner.setMicrophoneEnabled;
  owner.setMicrophoneEnabled = (on, ...more) => {
    const off = on && owner.getTrackPublication('microphone' as Track.Source);
    // (gone from the room's list at once; what LiveKit still does about it is not waited for)
    if (off && off.isMuted && off.track)
      void owner.unpublishTrack(off.track, true).catch(() => undefined);
    return turn.call(owner, on, ...more);
  };
  return () => {
    owner.setMicrophoneEnabled = turn;
  };
}

/** The microphone went away while they talk (unplugged, headphones gone). LiveKit goes on with this computer's own one;
 * where there is no other it turns the microphone off without a word, so that is said. An off of theirs never is. */
export function sayMicrophoneGone(owner: LocalParticipant, say: () => void): () => void {
  let gone: MediaStreamTrack | undefined;
  const published = ({ audioTrack: mic }: LocalTrackPublication) => {
    mic?.on('ended', () => {
      gone = mic.mediaStreamTrack;
    });
  };
  const muted = ({ audioTrack: mic }: TrackPublication) => {
    if (gone && mic?.mediaStreamTrack === gone) {
      wishMicrophone(owner, false); // (it ended dark: not kept as on)
      say(); // (one that took its place would be on it by now)
    }
    gone = undefined;
  };
  owner.on('localTrackPublished', published);
  owner.on('trackMuted', muted);
  return () => {
    owner.off('localTrackPublished', published);
    owner.off('trackMuted', muted);
  };
}

type Inputs = {
  options?: { audioCaptureDefaults?: { deviceId?: ConstrainDOMString } };
  getActiveDevice: (kind: 'audioinput') => string | undefined;
  switchActiveDevice: (kind: 'audioinput', id: string, exact?: boolean) => Promise<unknown>;
  localParticipant: { setMicrophoneEnabled: (on: boolean) => Promise<unknown> };
};

/** The microphone could not be turned on. When the one picked is not there any more (the browser's own word for it),
 * LiveKit's own switch goes back to this computer's default and her voice starts with that; the pick stays saved, so it
 * counts again once it is plugged in. The default one may run already while the room still asks for the picked one
 * (lib/first-words.ts): that is the same case. Any other error, or the default one failing too: said. */
export async function defaultInputInstead(
  room: Inputs,
  error: Error,
  say: (why: Error) => void
): Promise<void> {
  const over = (why: Error) => {
    wishMicrophone(room.localParticipant, false); // (it ended dark, the default one too: not kept as on)
    say(why);
  };
  const wants = room.options?.audioCaptureDefaults?.deviceId;
  const picked = typeof wants === 'object' && 'exact' in wants && wants.exact !== 'default';
  const onDefault = room.getActiveDevice('audioinput') === 'default';
  if (error.name !== 'OverconstrainedError' || (onDefault && !picked)) return over(error);
  try {
    await room.switchActiveDevice('audioinput', 'default', false);
    await room.localParticipant.setMicrophoneEnabled(true);
  } catch (why) {
    over(why as Error);
  }
}
