// Whether her voice can be heard on this page, found by trying it (core/page_sound.py says why). A browser keeps a page
// silent until the person clicks or types on it; her page opens by itself after setup, so her first greeting waits
// for this answer and the page shows one control that turns sound on (components/app/sound-on.tsx).

export type Playable = { play: () => Promise<void> | undefined | void };

// Only this refusal means "the browser keeps this page silent"; any other failure (a source changed under it) is not.
function refused(error: unknown): boolean {
  return Boolean(
    error &&
      typeof error === 'object' &&
      'name' in error &&
      (error as Error).name === 'NotAllowedError'
  );
}

// One real try on each element that carries her voice, or, before her track is on the page, on a silent sample of the
// same kind (an unmuted sound): false as soon as any is refused; true when all played, or when none was refused within
// `wait` ms (a live stream's play() waits for its first sound before it resolves, but a refusal comes at once).
export function canHear(
  elements: Playable[],
  sample: () => Playable,
  wait = 700
): Promise<boolean> {
  const tries = (elements.length ? elements : [sample()]).map((element) => {
    try {
      return Promise.resolve(element.play()).then(
        () => true,
        (error) => !refused(error)
      );
    } catch (error) {
      return Promise.resolve(!refused(error));
    }
  });
  return new Promise<boolean>((resolve) => {
    let left = tries.length;
    for (const tried of tries)
      void tried.then((ok) => {
        if (!ok) resolve(false);
        else if (--left === 0) resolve(true);
      });
    setTimeout(() => resolve(true), wait);
  });
}

// A tenth of a second of silence as a WAV file: unmuted, so the browser's rule for sound applies to it, and nothing heard.
export function silentWav(seconds = 0.1, rate = 8000): Uint8Array {
  const samples = Math.round(seconds * rate);
  const bytes = new Uint8Array(44 + samples * 2);
  const view = new DataView(bytes.buffer);
  const text = (at: number, word: string) => {
    for (let i = 0; i < word.length; i++) view.setUint8(at + i, word.charCodeAt(i));
  };
  text(0, 'RIFF');
  view.setUint32(4, 36 + samples * 2, true);
  text(8, 'WAVE');
  text(12, 'fmt ');
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true); // (PCM)
  view.setUint16(22, 1, true); // (one channel)
  view.setUint32(24, rate, true);
  view.setUint32(28, rate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  text(36, 'data');
  view.setUint32(40, samples * 2, true);
  return bytes;
}

// Her voice after the page fell behind its player. The browser on a Mac plays her through a ring that holds under three
// seconds. When a microphone's start holds the Mac's sound process longer while her player starts anew, or the page
// itself stands still longer (a busy Mac, a Mac asleep), the player reads behind the ring's end for good: only silence,
// no error, and the page still says 'playing'. A shorter standstill leaves her that much late for the rest of the talk.
// Her player taken out of the page and put in again, as the bar's speaker does, makes a new ring, read from the right place.
// So the page looks at its own clock for as long as it holds her room, with a microphone on or none (her first hello is
// spoken before any): a look that came `still` ms late means the page stood still. Her player is renewed then two looks
// later (the page first writes what it missed in one burst), in her quiet, or at once also while she speaks where it
// stood `lost` ms or more (the ring is lost then); once more in her next quiet stretch. With no microphone on, a
// standstill must reach `lost` ms and gives only one round: her player out with no microphone stops the Mac's voice unit, and
// the next Talk starts cold. And after each start of a microphone (published, restarted, or found on), told by
// `started`: once the seconds of its real sound gone out have grown by `enough` since then, her player is renewed in her
// quiet; at once, also while she speaks, where that growth came `late` ms or more after the start (silence is likelier
// then than lateness); once more in her next quiet stretch. When the Mac window reports the microphone released, one
// round in her quiet replaces any still owed. A new start cancels that release. Her quiet is `quiet` ms in which she has neither
// spoken nor been without a player (her first word may come with it), counted from a microphone's start at the earliest
// (her hello is said 1 to 2 s behind Talk, with no 'thinking' before it). The clock is the page's own, which stops while
// the Mac sleeps (her sound process sleeps too, so no ring is lost). At once only while the page is in sight or a microphone is
// on: a page out of sight with neither may have its looks slowed by the browser, which is no standstill. A question about
// the microphone's sound that gets no answer within a few looks counts as unknown, so the clock never waits for it.
type Reason = 'microphone' | 'late' | 'stood still' | 'off';
export type Replayable = Playable & { paused: boolean; readyState?: number };
export type Renewal = {
  sent: () => Promise<number | undefined>; // (seconds of the started microphone's sound gone out, or undefined while not known)
  microphone: () => boolean; // (the microphone last started is still the same one, on, and the room joined)
  elements: () => Replayable[]; // (every player of a sound from the room, read anew)
  renew: () => Promise<void>; // (her player out of the page and in again; resolves once it is in)
  speaking: () => boolean; // (or about to: a round in her quiet waits while she thinks, too)
  seen?: () => boolean; // (the page is in sight)
  refused: () => void; // (the browser keeps the page silent: its control for sound shows)
  played?: () => void; // (every player plays again)
  renewed?: (round: number, why: Reason) => void;
};
export type Pace = {
  every?: number;
  enough?: number;
  quiet?: number;
  late?: number;
  still?: number;
  lost?: number;
  unknown?: number;
  now?: () => number;
};
export type Watch = { started: () => void; released: () => void; stop: () => void };
export function renewHerPlayer(renewal: Renewal, pace: Pace = {}): Watch {
  const {
    every = 250,
    enough = 1,
    quiet = 3000,
    late = 5000,
    still = 1750,
    lost = 3500,
    unknown = 120,
  } = pace;
  const now = pace.now ?? (() => performance.now());
  const within = <T>(asked: Promise<T>) =>
    new Promise<T | undefined>((resolve) => {
      const late = setTimeout(() => resolve(undefined), every * 4);
      asked.then(
        (value) => {
          clearTimeout(late);
          resolve(value);
        },
        () => {
          clearTimeout(late);
          resolve(undefined);
        }
      );
    });
  let stopped = false;
  let watching = false; // (a microphone's start whose sound has not yet grown by `enough`)
  let began = now();
  let base: number | undefined;
  let blind = 0;
  let spoke = began;
  let last = began;
  let planned = began;
  let owed: Reason | undefined;
  let atOnce = false;
  let hold = 0; // (looks still to wait behind a standstill)
  let second = false; // (one more round is owed behind this one)
  let round = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const again = () => {
    planned = now();
    timer = setTimeout(() => void look(), every);
  };
  const play = (element: Replayable) => {
    try {
      return Promise.resolve(element.play()).then(
        () => 'played',
        (error) => (refused(error) ? 'refused' : 'failed')
      );
    } catch (error) {
      return Promise.resolve(refused(error) ? 'refused' : 'failed');
    }
  };
  const renew = () =>
    void renewal.renew().then(async () => {
      if (stopped) return;
      const tries = await Promise.all(
        renewal
          .elements()
          .filter((element) => element.paused)
          .map(play)
      );
      if (stopped) return;
      if (tries.includes('refused')) renewal.refused();
      else if (!renewal.elements().some((element) => element.paused)) renewal.played?.();
    });
  const look = async () => {
    timer = undefined;
    if (stopped) return;
    const hearing = renewal.microphone();
    // (a page that stood still: its look came late. What she did meanwhile is not seen, so her quiet counts from here)
    const fired = now();
    const stood = fired - planned;
    if (stood > still && (hearing || stood >= lost)) {
      spoke = Math.max(spoke, fired);
      hold = 2;
      if (owed !== 'off') {
        if (stood >= lost && (hearing || (renewal.seen?.() ?? true))) atOnce = true;
        owed = 'stood still'; // (it takes the place of a round still owed)
        second = hearing; // (and has its own once more where a microphone is on)
      }
    }
    if (watching && hearing && blind < unknown) {
      const start = began;
      let seconds: number | undefined;
      try {
        seconds = await within(renewal.sent());
      } catch {
        seconds = undefined;
      }
      if (stopped) return;
      if (!watching || start !== began) return again(); // (Off or a new Talk during the read)
      if (seconds === undefined) blind += 1;
      else {
        base ??= seconds;
        if (seconds - base >= enough) {
          watching = false;
          const slow = now() - began >= late;
          owed = slow ? 'late' : 'microphone';
          atOnce ||= slow;
          second = true;
        }
      }
    }
    const speaks = renewal.speaking();
    const at = now();
    const plays = renewal
      .elements()
      .some((element) => !element.paused && (element.readyState ?? 4) >= 3);
    if (speaks || !plays) spoke = at;
    if (!plays) atOnce = false;
    if (owed && plays && hold === 0 && (atOnce || at - Math.max(spoke, last) >= quiet)) {
      round += 1;
      last = at;
      renewal.renewed?.(round, owed);
      owed = second ? (owed === 'late' ? 'microphone' : owed) : undefined;
      second = false;
      atOnce = false;
      renew();
    }
    if (hold > 0) hold -= 1;
    again();
  };
  again();
  return {
    started: () => {
      if (owed === 'off') owed = undefined;
      watching = true;
      began = now();
      spoke = Math.max(spoke, began);
      base = undefined;
      blind = 0;
    },
    released: () => {
      watching = false;
      owed = 'off';
      second = false;
      atOnce = false;
    },
    stop: () => {
      stopped = true;
      if (timer !== undefined) clearTimeout(timer);
    },
  };
}
