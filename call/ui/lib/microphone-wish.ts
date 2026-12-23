// "Tap any or tap to turn off": the person's last microphone choice on this page wins. A start still in flight (LiveKit
// does not order an enable and a disable made close together) can unmute or publish the microphone after an off tap;
// while the last choice is off, that is turned off again. With no choice made on the page, nothing is touched. Typed
// state only; no imports, so it runs as it is in Node too (tests/microphone_wish.mjs).

type Owner<E> = {
  isMicrophoneEnabled: boolean;
  setMicrophoneEnabled: (on: boolean) => Promise<unknown>;
  on: (event: E, listener: () => void) => unknown;
  off: (event: E, listener: () => void) => unknown;
};

const wishes = new WeakMap<object, boolean>();

/** The person (or the menu bar for them) chose the microphone on or off on this page. */
export function wishMicrophone(owner: object, on: boolean): void {
  wishes.set(owner, on);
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

type Inputs = {
  getActiveDevice: (kind: 'audioinput') => string | undefined;
  switchActiveDevice: (kind: 'audioinput', id: string, exact?: boolean) => Promise<unknown>;
  localParticipant: { setMicrophoneEnabled: (on: boolean) => Promise<unknown> };
};

/** The microphone could not be turned on. When the one picked is not there any more (the browser's own word for it),
 * LiveKit's own switch goes back to this computer's default and her voice starts with that; the pick stays saved, so it
 * counts again once it is plugged in. Any other error, or the default one failing too: said. */
export async function defaultInputInstead(
  room: Inputs,
  error: Error,
  say: (why: Error) => void
): Promise<void> {
  const asked = room.getActiveDevice('audioinput');
  if (error.name !== 'OverconstrainedError' || asked === 'default') return say(error);
  try {
    await room.switchActiveDevice('audioinput', 'default', false);
    await room.localParticipant.setMicrophoneEnabled(true);
  } catch (why) {
    say(why as Error);
  }
}
