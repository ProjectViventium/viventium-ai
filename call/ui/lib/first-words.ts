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
  if (microphoneOff?.()) return; // Off while WebKit was still opening the track.
  type Kept = MediaRecorder & { byteStream: AsyncIterable<Uint8Array> };
  const mine = this as unknown as { localTrackRecorder?: Kept };
  const had = mine.localTrackRecorder;
  // (said before this page was there: the app has it, and this page keeps its own behind it all the same, as without the app)
  const app = !had && !ownOnly.has(this) && !!theApp();
  if (!app || KEEPS) opens.apply(this, asked);
  const recorder = mine.localTrackRecorder;
  if (recorder && recorder !== had) keepsItsOwn(recorder); // (else asked again while it runs: what waits already stays)
  if (app) keptByTheApp(this, recorder && recorder !== had ? recorder : undefined);
};
function keepsItsOwn(recorder: MediaRecorder & { byteStream: AsyncIterable<Uint8Array> }) {
  const pieces: Blob[] = [];
  let over = false;
  let more = () => {};
  let apart: Blob[] | undefined;
  let cut = false;
  recorder.addEventListener('dataavailable', (piece) => {
    if (recorder.state === 'paused') recorder.resume();
    (apart ?? pieces).push(piece.data);
    if (cut && piece.data.size) apart ??= []; // WebKit can answer requestData with an empty piece.
    more();
  });
  last.set(recorder, {
    waits() {
      cut = true;
      if (recorder.state === 'recording') {
        // Flush the partial WebKit segment at the first live packet. Keep recording in case her line opens later.
        recorder.pause();
        recorder.requestData();
      }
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
}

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
let microphoneOff: (() => boolean) | undefined;
let openingChoice: string | string[] | undefined;
let hall: (Pick<Room, 'remoteParticipants'> & Partial<Pick<Room, 'localParticipant'>>) | undefined; // (the page's room, where she is)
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
  room: Pick<Room, 'on' | 'off' | 'remoteParticipants'> &
    Partial<Pick<Room, 'localParticipant' | 'options'>>,
  off?: () => boolean
): () => void {
  hall = room;
  microphoneOff = off;
  // LiveKit can replace the track constraints with what WebKit opened.
  const requested = room.options?.audioCaptureDefaults?.deviceId;
  openingChoice =
    typeof requested === 'object' && 'exact' in requested ? requested.exact : undefined;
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
    if (hall === room) {
      hall = undefined;
      microphoneOff = undefined;
      openingChoice = undefined;
    }
    room.off(RoomEvent.LocalTrackSubscribed, end);
    room.off(RoomEvent.DataReceived, told);
  };
}

// What was said before this page was there at all: at an opening of her window in the Mac app, where Talk or Listen was left
// on (tools/menubar/main.swift, OpeningWords). The app keeps it in its memory from the opening on and hands it here as the
// microphone goes to her: then it is the one parcel of first words, plain sound as the app read it. This page keeps its own
// behind it from its start, as without the app, and that goes in its place wherever the app has nothing for her (let go, or
// no answer in time); an empty parcel where neither has any, since she waits for one. One of them goes, never both.
const TOPIC = 'lk.agent.pre-connect-audio-buffer';
type Asked = {
  postMessage: (ask: string) => Promise<unknown>;
  cancelled?: boolean;
  choice?: string;
};
type Handlers = {
  vivFirstWords?: Asked;
  vivPress?: { postMessage: (pair: string[]) => Promise<unknown> };
};
const handlers = () =>
  (globalThis as unknown as { webkit?: { messageHandlers?: Handlers } }).webkit?.messageHandlers;
let pressed: Asked | undefined;
const theApp = () => pressed ?? handlers()?.vivFirstWords;

// Every ask belongs to this press, even after another.
// LiveKit can set an exact device ID when the Mac's device list changes. Only a saved choice is theirs.
export function pressTalk(choice?: string, name?: string) {
  const app = handlers()?.vivPress;
  const picked = choice && choice !== 'default' ? choice : undefined;
  if (!app || !KEEPS || (picked && !name)) return;
  const id = crypto.randomUUID();
  const mine: Asked = { postMessage: (word) => app.postMessage([id, word]), choice: picked };
  pressed = mine;
  void ask(picked ? 'start ' + name : 'start', mine);
  return () => {
    mine.cancelled = true;
    void ask('drop', mine);
  };
}

async function ask(what: string, app = theApp()): Promise<unknown> {
  if (!app) return undefined;
  if (app === pressed && (what === 'drop' || what.startsWith('send'))) pressed = undefined;
  let late: ReturnType<typeof setTimeout> | undefined;
  try {
    return await Promise.race([
      app.postMessage(what),
      new Promise((none) => (late = setTimeout(none, 2000))),
    ]);
  } catch {
    return undefined;
  } finally {
    clearTimeout(late);
  }
}
/** What the app kept from the opening is not for her: the next microphone asks for nothing of it. */
export const appLetsGo = () => void ask('drop');
const instead = new Set<() => void>(); // (kept by the app, which let it go: this page's own from here on)
const ownOnly = new WeakSet<object>(); // (the microphones the app has nothing for any more)
function take(track: LocalAudioTrack) {
  const source = theApp();
  const input = track.mediaStreamTrack;
  const asked = track.constraints.deviceId;
  const exact = typeof asked === 'object' && 'exact' in asked ? asked.exact : undefined;
  const room = hall;
  const choice = pressed ? pressed.choice : (openingChoice ?? exact);
  const same = () =>
    room === hall &&
    !microphoneOff?.() &&
    !source?.cancelled &&
    (choice === undefined ||
      (!!choice &&
        track.mediaStreamTrack === input &&
        input.readyState === 'live' &&
        input.enabled &&
        !input.muted &&
        input.getSettings().deviceId === choice));
  const accepted = same()
    ? ask(choice === undefined ? 'take' : 'take ' + input.label, source)
    : Promise.resolve(false);
  return { source, choice, same, accepted };
}
globalThis.addEventListener?.('viv-first-words-gone', () => instead.forEach((own) => own()));
function keptByTheApp(
  track: LocalAudioTrack,
  real?: MediaRecorder & { byteStream: AsyncIterable<Uint8Array> },
  { source, choice, same, accepted } = take(track)
) {
  type Its = {
    localTrackRecorder?: object;
    autoStopPreConnectBuffer?: ReturnType<typeof setTimeout>;
  };
  const mine = track as unknown as Its;
  const request = (what: string) => ask(what, source);
  let hers = false;
  let gone = false; // (the app has nothing for her any more)
  let over = false;
  const kept = {
    mimeType: 'audio/pcm',
    stop() {
      if (over) return;
      over = true;
      instead.delete(own);
      void hand();
    },
  };
  const endsItsOwn = () => {
    try {
      if (real && real.state !== 'inactive') real.stop();
    } catch {
      // (already over)
    }
  };
  const own = () => {
    if (gone || over) return;
    gone = true;
    instead.delete(own);
    ownOnly.add(track);
    void request('drop');
    // (not yet on its way to her: this page's own, as without the app, and LiveKit sends it, since it reads the buffer in the
    // same step as it gives the microphone its sid. Once on its way, or with none of its own, it goes by hand() below)
    if (choice === undefined && real && !track.sid && mine.localTrackRecorder === kept)
      mine.localTrackRecorder = real;
  };
  async function hand() {
    const her = Array.from(hall?.remoteParticipants.values() ?? []).find(
      (one) => one.kind === ParticipantKind.AGENT
    );
    const me = hall?.localParticipant;
    if (!track.sid || !her || !me) {
      void request('drop'); // (never hers: nobody waits for it)
      return endsItsOwn();
    }
    const taken = await accepted;
    const answer =
      taken === true && !gone && same() ? await request(hers ? 'send hers' : 'send') : undefined;
    if (typeof answer !== 'string') void request('drop');
    const lost = choice !== undefined && taken === true && answer === undefined;
    const said = !same() || taken === '' || lost ? '' : answer;
    let body: AsyncIterable<Uint8Array> | undefined;
    let shape = { mimeType: 'audio/pcm', sampleRate: '24000', channels: '1' };
    if (typeof said === 'string') {
      endsItsOwn();
      const sound = Uint8Array.from(atob(said), (c) => c.charCodeAt(0));
      body = (async function* () {
        if (sound.length) yield sound;
      })();
    } else if (real) {
      // (this page's own, from its start: as LiveKit sends it, by the microphone's own numbers)
      const settings = track.getSourceTrackSettings();
      shape = {
        mimeType: real.mimeType,
        sampleRate: String(settings.sampleRate ?? 48000),
        channels: String(settings.channelCount ?? 1),
      };
      body = real.byteStream;
      endsItsOwn();
    }
    try {
      const to = await me.streamBytes({
        name: 'first-words',
        topic: TOPIC,
        mimeType: shape.mimeType,
        destinationIdentities: [her.identity],
        attributes: { trackId: track.sid, sampleRate: shape.sampleRate, channels: shape.channels },
      });
      for await (const piece of body ?? []) {
        if (!same()) break;
        await to.write(piece);
      }
      await to.close();
    } catch {
      // (she gives up on it by her own clock: WORDS_ARRIVE in call/agent.py)
    }
  }
  // (so LiveKit tells her that this microphone brings what was said before, and sends nothing of it itself; the cut at her
  // line is this page's own too, in case its own goes)
  mine.localTrackRecorder = kept;
  const its = real ? last.get(real) : undefined;
  last.set(kept, {
    waits: () => {
      void request('flows');
      its?.waits();
    },
    goes: () => {
      hers = true;
      its?.goes();
    },
  });
  if (source !== pressed) instead.add(own);
  clearTimeout(mine.autoStopPreConnectBuffer);
  mine.autoStopPreConnectBuffer = setTimeout(() => track.stopPreConnectBuffer(), 10_000); // (LiveKit's own limit)
  void accepted.then((yes) => yes === true || source?.cancelled || own());
}

export function firstWords(
  me: Pick<LocalParticipant, 'createTracks' | 'publishTrack' | 'unpublishTrack'>,
  opens?: (track?: LocalAudioTrack) => void // (the microphone this page keeps for her, and nothing once it is thrown away)
): FirstWords {
  const source = theApp();
  let over = !KEEPS && !source; // (what the app keeps needs no recorder of this page's)
  let track: LocalAudioTrack | undefined;
  const opened = over
    ? Promise.resolve()
    : me
        .createTracks({ audio: true })
        .catch((error: Error) => {
          // (the one they picked is not there today: this computer's own instead, as defaultInputInstead does it later. It is
          // the one the app keeps an opening with, so those words are still for her)
          const away = !over && error.name === 'OverconstrainedError';
          if (away && source !== pressed) openingChoice = undefined;
          else if (!over && source) void ask('drop', source);
          if (!away) throw error;
          return me.createTracks({ audio: { deviceId: { ideal: 'default' } } });
        })
        .then(async ([made]) => {
          if (over) return made.stop();
          const audio = made as LocalAudioTrack;
          if (!KEEPS) {
            const claim = take(audio);
            if ((await claim.accepted) !== true || over || !claim.same()) {
              void ask('drop', claim.source);
              return made.stop();
            }
            keptByTheApp(audio, undefined, claim);
          } else audio.startPreConnectBuffer();
          track = audio;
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
