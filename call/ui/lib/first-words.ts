// "Your first words after the tap are kept": what somebody says while she is still on her way. Their tap opens the
// microphone, never anything before it, and LiveKit's own pre-connect buffer keeps the sound in this page's memory, never
// in a file. Once she is here it goes to her once, ahead of anything said later (its agents' room input plays it first).
import {
  LocalAudioTrack,
  type LocalParticipant,
  ParticipantKind,
  type RemoteParticipant,
  type Room,
  RoomEvent,
} from 'livekit-client';

export type FirstWords = {
  send: (stop: AbortSignal) => Promise<void>; // she is here: the microphone goes to her with what waited
  open: () => boolean; // the microphone is open, and what is said is being kept
  drop: () => void; // taken back, Quiet, or no start: thrown away, the microphone closed
};

// (the one form of it her agent reads; a browser without it starts the microphone once she is here, and keeps nothing before)
export const KEEPS =
  typeof MediaRecorder !== 'undefined' && MediaRecorder.isTypeSupported('audio/webm;codecs=opus');

// What the page's room opens every microphone with: one channel (two would be played to her at half speed), and the
// same buffer for the moment between its opening and her hearing it.
export const ONE_CHANNEL = { channelCount: 1 };
export const EARLY = KEEPS ? { preConnectBuffer: true } : {};

// What waited goes to her whole, in the Mac app's own window too. That is WebKit: it cannot walk through a stream as LiveKit
// does, so there the parcel was opened, never filled and never closed, nothing said early reached her, and she sat out her
// whole wait for it. And LiveKit ends the stream before the piece that comes with the stop is in it, which in WebKit is up
// to a second of speech. So the buffer is handed on from here: each piece in its turn, that last one too, then the end.
const opens = LocalAudioTrack.prototype.startPreConnectBuffer;
// (the last stretch of a buffer waits by itself: it goes with the rest, or it goes nowhere)
const last = new WeakMap<object, { waits: () => void; goes: () => void }>();
LocalAudioTrack.prototype.startPreConnectBuffer = function (
  this: LocalAudioTrack,
  ...asked: Parameters<typeof opens>
) {
  type Kept = MediaRecorder & { byteStream: AsyncIterable<Uint8Array> };
  const mine = this as unknown as { localTrackRecorder?: Kept };
  const had = mine.localTrackRecorder;
  opens.apply(this, asked);
  const recorder = mine.localTrackRecorder;
  if (!recorder || recorder === had) return; // (asked again while it runs: what waits already stays)
  const pieces: Blob[] = [];
  let over = false;
  let more = () => {};
  let apart: Blob[] | undefined;
  let cut = false;
  recorder.addEventListener('dataavailable', (piece) => {
    (apart ?? pieces).push(piece.data);
    if (cut) apart ??= [];
    more();
  });
  last.set(recorder, {
    waits() {
      cut = true;
      if (recorder.state === 'recording') recorder.requestData(); // (what was said up to here is no part of it)
    },
    goes() {
      pieces.push(...(apart ?? []));
      apart = undefined;
      cut = false;
    },
  });
  for (const end of ['stop', 'error']) {
    recorder.addEventListener(end, () => {
      over = true;
      more();
    });
  }
  recorder.byteStream = {
    async *[Symbol.asyncIterator]() {
      for (;;) {
        const piece = pieces.shift();
        if (piece) yield new Uint8Array(await piece.arrayBuffer());
        else if (over) return;
        else await new Promise<void>((go) => (more = go));
      }
    },
  };
};

// The buffer ends once the microphone's own sound flows. LiveKit ends it as she takes the microphone, and she takes it from
// what the page has told the server: the way for the sound is still being opened then, for up to seconds on a busy Mac, and
// what is said meanwhile would be in neither. So its end waits for the first packet of sound, and for her word that her end
// of the way is made (viv.line, call/ears.py): a busy program of hers makes it later than the sound flows. What is said
// between the two goes to her once she says so. Should her word never come it is left out: she had it on the line then.
// One that does not say beforehand that it will tell (the same name, on her in the room) is not waited for.
// (Its last moment may come twice, a few hundredths of a second; a gap would be a word.)
const ends = LocalAudioTrack.prototype.stopPreConnectBuffer;
const FLOWS = 7000; // ms: the longest wait for both. She gives up on the buffer after 10 s (WORDS_ARRIVE in call/agent.py).
const ending = new WeakSet<object>();
const made = new Set<string>(); // (the microphones whose way is made at her end)
let hall: Pick<Room, 'remoteParticipants'> | undefined; // (the page's room, where she is)
const tells = () =>
  Array.from(hall?.remoteParticipants.values() ?? []).some(
    (one) => one.kind === ParticipantKind.AGENT && one.attributes['viv.line'] === '1'
  );
async function flows(sender: RTCRtpSender): Promise<boolean> {
  for (const [, one] of await sender.getStats())
    if (one.type === 'outbound-rtp' && one.packetsSent > 0) return true;
  return false;
}
LocalAudioTrack.prototype.stopPreConnectBuffer = function (this: LocalAudioTrack) {
  const mine = this as unknown as { localTrackRecorder?: object };
  const { sender } = this;
  const recorder = mine.localTrackRecorder;
  if (!recorder || !sender) return ends.call(this); // (never given to her: nothing to wait for)
  if (ending.has(recorder)) return; // (asked by LiveKit and by the page in the same moment)
  ending.add(recorder);
  const most = performance.now() + FLOWS;
  let flowed = false;
  const look = async () => {
    // (a way that cannot be asked counts as one that flows)
    const flowing = flowed || (await flows(sender).catch(() => true));
    if (mine.localTrackRecorder !== recorder) return;
    const hers = made.has(this.sid ?? '');
    if (flowing && hers) last.get(recorder)?.goes();
    if (performance.now() > most || (flowing && (hers || !tells()))) return ends.call(this);
    if (flowing && !flowed) {
      flowed = true;
      last.get(recorder)?.waits();
    }
    setTimeout(look, 20);
  };
  void look();
};

// She takes it: LiveKit listens for that only once it has published, and on a slow Mac she can be quicker; the buffer
// would then go on, and she would give up on it, first words and all. So the page's room listens from its start; this
// comes after LiveKit's own step in the same moment, which still has to pick the buffer up.
export function endsAsSheListens(
  room: Pick<Room, 'on' | 'off' | 'remoteParticipants'>
): () => void {
  hall = room;
  const end = (taken: { track?: unknown }) => {
    setTimeout(() => (taken.track as LocalAudioTrack | undefined)?.stopPreConnectBuffer?.(), 0);
  };
  const told = (data: Uint8Array, from?: RemoteParticipant, _kind?: unknown, topic?: string) => {
    if (topic === 'viv.line' && from?.kind === ParticipantKind.AGENT)
      made.add(new TextDecoder().decode(data));
  };
  room.on(RoomEvent.LocalTrackSubscribed, end);
  room.on(RoomEvent.DataReceived, told);
  return () => {
    if (hall === room) hall = undefined;
    room.off(RoomEvent.LocalTrackSubscribed, end);
    room.off(RoomEvent.DataReceived, told);
  };
}

export function firstWords(
  me: Pick<LocalParticipant, 'createTracks' | 'publishTrack' | 'unpublishTrack'>,
  opens?: (track?: LocalAudioTrack) => void // (the microphone this page keeps for her, and nothing once it is thrown away)
): FirstWords {
  let over = !KEEPS;
  let track: LocalAudioTrack | undefined;
  const opened = over
    ? Promise.resolve()
    : me
        .createTracks({ audio: true })
        .catch((error: Error) => {
          // (the one they picked is not there today: this computer's own instead, as defaultInputInstead does it later)
          if (over || error.name !== 'OverconstrainedError') throw error;
          return me.createTracks({ audio: { deviceId: { ideal: 'default' } } });
        })
        .then(([made]) => {
          if (over) return made.stop();
          track = made as LocalAudioTrack;
          track.startPreConnectBuffer();
          // (LiveKit ends it after 10 s, which cuts a longer start in two; the end of the kept tap ends this one)
          clearTimeout(
            (track as unknown as { autoStopPreConnectBuffer?: number }).autoStopPreConnectBuffer
          );
          opens?.(track);
        })
        .catch(() => undefined); // (blocked or gone: the microphone's own start, once she is here, says why)
  const drop = () => {
    over = true;
    if (track) ends.call(track);
    track?.stop();
    if (track) opens?.();
    track = undefined;
  };
  return {
    open: () => !!track,
    drop,
    async send(stop) {
      await opened;
      if (stop.aborted) drop();
      if (!track) return;
      try {
        await me.publishTrack(track);
        if (stop.aborted) await me.unpublishTrack(track, true);
        // (should that moment never be told: its end all the same, before she gives up on it after 10 s, WORDS_ARRIVE in
        // call/agent.py. Not much sooner: what is said between this end and the first sound on the line is in neither)
        const sent = track;
        setTimeout(() => ends.call(sent), 8000);
      } catch {
        drop(); // (the microphone's own start follows, and says what is wrong)
      }
    },
  };
}
