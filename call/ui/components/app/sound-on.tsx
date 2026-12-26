'use client';

import { useCallback, useLayoutEffect, useRef, useState } from 'react';
import {
  ConnectionState,
  type LocalTrack,
  type LocalTrackPublication,
  ParticipantKind,
  type Room,
  RoomEvent,
  Track,
  TrackEvent,
  type TrackPublication,
} from 'livekit-client';
import { Volume2 } from 'lucide-react';
import { useSessionContext } from '@livekit/components-react';
import { canHear, renewHerPlayer, silentWav } from '@/lib/sound';
import { macWindow } from '@/lib/start-call';

// Her voice on this page, never spoken into silence (core/page_sound.py). Before her first greeting she asks
// ("viv.sound"): the page tries her own track and answers "on" or "off". While the browser keeps the page silent, one
// plain control shows; it, or any first click or key press on the page, starts sound in that same gesture (LiveKit's
// room.startAudio), and the page tells her ("viv.sound" text) so she greets. It replaces LiveKit's 'Start Audio'
// button, which sat below the full-height page where nobody saw it.

function herElements(room: Room): HTMLMediaElement[] {
  return [...room.remoteParticipants.values()]
    .filter((person) => person.kind === ParticipantKind.AGENT)
    .flatMap((person) => [...person.audioTrackPublications.values()])
    .flatMap((publication) => publication.track?.attachedElements ?? []);
}

function sample(): HTMLAudioElement {
  const url = URL.createObjectURL(new Blob([silentWav() as BlobPart], { type: 'audio/wav' }));
  const element = new Audio(url);
  element.addEventListener('ended', () => URL.revokeObjectURL(url), { once: true });
  return element;
}

// (her player out of the page this long and in again: the act of the bar's speaker, done for a moment)
const OUT = 250;

export function SoundOn({ muted, out }: { muted: boolean; out?: (gap: number) => void }) {
  const { room } = useSessionContext();
  const [blocked, setBlocked] = useState<Room | null>(null);
  const off = !!room && blocked === room;
  const silent = useRef<Room | null>(null); // (the same, for the gesture listeners)

  // Muting, handing audio to a native call or leaving the room retires pending playback checks.
  const generation = useRef(0);

  const mark = useCallback(
    (value: boolean) => {
      silent.current = value && room ? room : null;
      setBlocked(silent.current);
    },
    [room]
  );

  const tell = useCallback(() => {
    if (!room) return;
    const agent = [...room.remoteParticipants.values()].find(
      (person) => person.kind === ParticipantKind.AGENT
    );
    room.localParticipant
      .sendText('on', {
        topic: 'viv.sound',
        ...(agent ? { destinationIdentities: [agent.identity] } : {}),
      })
      .catch(() => undefined);
  }, [room]);

  // In the person's own click or key press: LiveKit plays every attached track now, then the page tries hers again.
  const turnOn = useCallback(() => {
    if (!room || muted || silent.current !== room || window.location.pathname !== '/') return;
    const attempt = ++generation.current;
    const active = () => attempt === generation.current && room.canPlaybackAudio;
    const started = room.startAudio();
    const unlocked = sample().play(); // (the same gesture: a page with no track of hers yet is allowed too)
    void Promise.allSettled([started, unlocked]).then(async () => {
      if (!active()) return;
      if ((await canHear(herElements(room), sample)) && active()) {
        mark(false);
        tell();
      }
    });
  }, [room, muted, mark, tell]);

  useLayoutEffect(() => {
    if (!room) return;
    const retire = () => {
      generation.current += 1;
    };
    const disconnected = () => {
      retire();
      mark(false);
    };
    const status = () => {
      if (!room.canPlaybackAudio) mark(true);
    };
    room.on(RoomEvent.AudioPlaybackStatusChanged, status);
    room.on(RoomEvent.Disconnected, disconnected);
    room.registerRpcMethod('viv.sound', async () => {
      if (muted) {
        status();
        return 'off';
      }
      const request = generation.current;
      const heard = room.canPlaybackAudio && (await canHear(herElements(room), sample));
      if (request !== generation.current) return 'off';
      const on = heard && room.canPlaybackAudio;
      mark(!on);
      return on ? 'on' : 'off';
    });
    const events = ['mousedown', 'keydown', 'touchend'] as const;
    for (const name of events) window.addEventListener(name, turnOn, true);
    return () => {
      retire();
      room.off(RoomEvent.Disconnected, disconnected);
      room.off(RoomEvent.AudioPlaybackStatusChanged, status);
      room.unregisterRpcMethod('viv.sound');
      for (const name of events) window.removeEventListener(name, turnOn, true);
    };
  }, [room, muted, mark, turnOn]);

  // Her player renewed after the page stood still and after each start of a microphone (lib/sound.ts says why): the
  // page's own clock and microphone, the room's players and her state ('lk.agent.state': she speaks, or thinks and is
  // about to, so the gap never takes the first sound of an answer; or the room hears her speak), nothing else; the act
  // is the page's own (app.tsx: her player out of the page a moment, as the bar's speaker). The clock looks for as long
  // as the page holds her room and sounds, with a microphone or none.
  useLayoutEffect(() => {
    if (!room || muted || !out) return;
    let microphone: { publication: LocalTrackPublication; track: LocalTrack } | undefined;
    let held: { track: LocalTrack; restarted: () => void } | undefined;
    const watcher = renewHerPlayer({
      sent: async () => {
        let seconds: number | undefined;
        (await microphone?.track.getRTCStatsReport())?.forEach((entry) => {
          if (entry.type === 'media-source' && typeof entry.totalSamplesDuration === 'number')
            seconds = entry.totalSamplesDuration;
        });
        return seconds;
      },
      microphone: () =>
        !!microphone &&
        room.state !== ConnectionState.Disconnected &&
        microphone.publication.track === microphone.track &&
        !microphone.track.isMuted &&
        microphone.track.mediaStreamTrack?.readyState === 'live',
      elements: () =>
        [...room.remoteParticipants.values()]
          .flatMap((person) => [...person.audioTrackPublications.values()])
          .flatMap((sound) => sound.track?.attachedElements ?? []),
      renew: () =>
        new Promise<void>((resolve) => {
          out(OUT);
          setTimeout(resolve, OUT * 2);
        }),
      speaking: () =>
        [...room.remoteParticipants.values()].some(
          (person) =>
            person.kind === ParticipantKind.AGENT &&
            (person.isSpeaking ||
              ['thinking', 'speaking'].includes(person.attributes?.['lk.agent.state'] ?? ''))
        ),
      seen: () => typeof document === 'undefined' || document.visibilityState === 'visible',
      refused: () => mark(true),
      played: () => {
        if (!room.canPlaybackAudio) void room.startAudio().catch(() => undefined);
      },
      renewed: (round, why) =>
        console.info(`viv.sound: her player renewed (${why}), round ${round}`),
    });
    const watch = (publication?: LocalTrackPublication) => {
      const track = publication?.track;
      if (!publication || publication.source !== Track.Source.Microphone || !track) return;
      held?.track.off(TrackEvent.Restarted, held.restarted);
      const restarted = () => {
        microphone = { publication, track };
        watcher.started();
      };
      track.on(TrackEvent.Restarted, restarted);
      held = { track, restarted };
      restarted();
    };
    // In the Mac window, WebKit can keep reading the input for as long as her player uses
    // the same audio unit. Once the actual track has stopped, let that player go in her quiet.
    const released = (publication: TrackPublication) => {
      if (microphone?.publication !== publication || !macWindow()) return;
      if (microphone.track.mediaStreamTrack.readyState !== 'ended') return;
      microphone = undefined;
      watcher.released();
    };
    room.on(RoomEvent.TrackMuted, released);
    room.on(RoomEvent.LocalTrackUnpublished, released);
    room.on(RoomEvent.LocalTrackPublished, watch);
    watch(room.localParticipant.getTrackPublication(Track.Source.Microphone));
    return () => {
      watcher.stop();
      held?.track.off(TrackEvent.Restarted, held.restarted);
      room.off(RoomEvent.TrackMuted, released);
      room.off(RoomEvent.LocalTrackUnpublished, released);
      room.off(RoomEvent.LocalTrackPublished, watch);
    };
  }, [room, muted, out, mark]);

  // A muted conversation or a native call has no web audio to unlock.
  // Keep the room handshake and gesture listener ready for an explicit unmute.
  if (!off || muted) return null;
  return (
    <div className="vx-audio-unlock pointer-events-none relative z-10 flex justify-center px-4 pt-2">
      <button
        type="button"
        onClick={turnOn}
        className="pointer-events-auto inline-flex min-h-10 items-center gap-2 rounded-full px-4 text-sm font-medium transition-opacity hover:opacity-90"
      >
        <Volume2 className="size-4" aria-hidden />
        Turn on sound
      </button>
    </div>
  );
}
