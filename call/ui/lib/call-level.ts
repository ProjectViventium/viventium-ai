import type { LocalAudioTrack, RemoteAudioTrack, Track } from 'livekit-client';

// How loud a call's track is, from the call's own count of its sound (its statistics), for the face, the microphone's bars and
// lib/sound-graph.ts. An analyser needs an AudioContext, and one of those tears her voice on a busy Mac (lib/sound-graph.ts).
// The level the packets could carry does not come through her call server; this count does, for both directions.

const EVERY = 50; // ms between two looks (WebKit counts anew no sooner)
const GONE = 2000; // ms: a look that takes longer never comes back (the Mac slept, another loudspeaker came)
type Curve = readonly (readonly [db: number, shows: number])[];
/** What the analysers that stood here before showed at a loudness, measured beside this count on her voice and on a microphone:
 * the face's, and the microphone bars'. */
export const FACE: Curve = [
  [-45, 0],
  [-32.5, 0.01],
  [-27.5, 0.02],
  [-22.5, 0.032],
  [-17.5, 0.058],
  [-12.5, 0.108],
  [-7.5, 0.138],
  [-2.5, 0.167],
];
export const BARS: Curve = [
  [-60, 0],
  [-55, 0.02],
  [-45, 0.07],
  [-35, 0.25],
  [-25, 0.32],
  [-15, 0.43],
  [-5, 0.48],
];

export function shown(db: number, curve: Curve): number {
  let [low, from] = curve[0];
  if (!(db > low)) return 0;
  for (const [high, to] of curve.slice(1)) {
    if (db <= high) return from + ((to - from) * (db - low)) / (high - low);
    [low, from] = [high, to];
  }
  return from;
}

/** The loudness between two counts in dB; undefined: nothing was counted in between. */
export function between(
  last: { energy: number; seconds: number } | undefined,
  now: { energy: number; seconds: number }
): number | undefined {
  const seconds = last ? now.seconds - last.seconds : 0;
  if (!last || seconds <= 0) return;
  return 10 * Math.log10(Math.max((now.energy - last.energy) / seconds, 1e-10));
}

type Reader = {
  db: number;
  counted: number;
  tells?: boolean; // (whether this WebKit counts it at all, once a look came back)
  users: number;
  stop: () => void;
};
const readers = new WeakMap<Track, Reader>();

function reader(track: Track): Reader {
  let last: { energy: number; seconds: number } | undefined;
  let asked = -Infinity;
  const mine: Reader = {
    db: -Infinity,
    counted: performance.now(),
    users: 0,
    stop: () => clearInterval(timer),
  };
  const look = async () => {
    if (performance.now() - asked < GONE) return;
    asked = performance.now();
    try {
      const end = (track as RemoteAudioTrack).receiver ?? (track as LocalAudioTrack).sender;
      (await end?.getStats())?.forEach((row) => {
        if (row.type !== 'inbound-rtp' && row.type !== 'media-source') return;
        if (row.totalAudioEnergy === undefined) return;
        const now = { energy: row.totalAudioEnergy, seconds: row.totalSamplesDuration };
        const db = between(last, now);
        if (db !== undefined) [mine.db, mine.counted] = [db, performance.now()];
        last = now;
      });
    } catch {
      // The call is closing: nothing sounds.
    }
    mine.tells = !!last;
    if (performance.now() - mine.counted > 4 * EVERY) mine.db = -Infinity;
    asked = -Infinity;
  };
  const timer = setInterval(look, EVERY);
  return mine;
}

/** Reads this track until it is closed; however many ask, it is counted once. `db`: its loudness in the last moment, -100 for
 * silence, -Infinity where nothing was counted. `lost`: it is counted, but there is no reading now. */
export function callLevel(track: Track) {
  let mine = readers.get(track);
  if (!mine) readers.set(track, (mine = reader(track)));
  const one = mine;
  one.users += 1;
  let open = true;
  const db = () => (open && performance.now() - one.counted < GONE ? one.db : -Infinity);
  return {
    db,
    lost: () => one.tells !== false && db() === -Infinity,
    close: () => {
      if (!open) return;
      open = false;
      one.users -= 1;
      if (one.users) return;
      one.stop();
      readers.delete(track);
    },
  };
}
