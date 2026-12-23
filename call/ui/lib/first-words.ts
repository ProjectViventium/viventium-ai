// "Your first words after the tap are kept": what somebody says while she is still on her way. Their tap opens the
// microphone, never anything before it, and LiveKit's own pre-connect buffer keeps the sound in this page's memory, never
// in a file. Once she is here it goes to her once, ahead of anything said later (its agents' room input plays it first).
import { type LocalAudioTrack, type LocalParticipant, type Room, RoomEvent } from 'livekit-client';

export type FirstWords = {
  send: (stop: AbortSignal) => Promise<void>; // she is here: the microphone goes to her with what waited
  drop: () => void; // taken back, Quiet, or no start: thrown away, the microphone closed
};

// (the one form of it her agent reads; a browser without it starts the microphone once she is here, as before)
const readable =
  typeof MediaRecorder !== 'undefined' && MediaRecorder.isTypeSupported('audio/webm;codecs=opus');

// What the page's room opens every microphone with: one channel (two would be played to her at half speed), and the
// same buffer for the moment between its opening and her hearing it.
export const ONE_CHANNEL = { channelCount: 1 };
export const EARLY = readable ? { preConnectBuffer: true } : {};

// The buffer ends as she takes the microphone. LiveKit listens for that only once it has published, and on a slow Mac she
// was sometimes quicker: the buffer then went on, and she gave up on it, first words and all. So the page's room listens
// from its start; the end comes after LiveKit's own step in the same moment, which still has to pick the buffer up.
export function endsAsSheListens(room: Pick<Room, 'on' | 'off'>): () => void {
  const end = (taken: { track?: unknown }) => {
    setTimeout(() => (taken.track as LocalAudioTrack | undefined)?.stopPreConnectBuffer?.(), 0);
  };
  room.on(RoomEvent.LocalTrackSubscribed, end);
  return () => void room.off(RoomEvent.LocalTrackSubscribed, end);
}

export function firstWords(
  me: Pick<LocalParticipant, 'createTracks' | 'publishTrack' | 'unpublishTrack'>
): FirstWords {
  let over = !readable;
  let track: LocalAudioTrack | undefined;
  const opened = over
    ? Promise.resolve()
    : me
        .createTracks({ audio: true })
        .then(([made]) => {
          if (over) return made.stop();
          track = made as LocalAudioTrack;
          track.startPreConnectBuffer();
          // (LiveKit ends it after 10 s, which cuts a longer start in two; the kept tap's own 20 s end this one)
          clearTimeout(
            (track as unknown as { autoStopPreConnectBuffer?: number }).autoStopPreConnectBuffer
          );
        })
        .catch(() => undefined); // (blocked or gone: the microphone's own start, once she is here, says why)
  const drop = () => {
    over = true;
    track?.stopPreConnectBuffer();
    track?.stop();
    track = undefined;
  };
  return {
    drop,
    async send(stop) {
      await opened;
      if (stop.aborted) drop();
      if (!track) return;
      try {
        await me.publishTrack(track);
        if (stop.aborted) await me.unpublishTrack(track, true);
        // (should that moment never be told: its end all the same, before she gives up on it after 3 s)
        const sent = track;
        setTimeout(() => sent.stopPreConnectBuffer(), 2000);
      } catch {
        drop(); // (the microphone's own start follows, and says what is wrong)
      }
    },
  };
}
