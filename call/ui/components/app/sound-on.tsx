'use client';

import { useCallback, useLayoutEffect, useRef, useState } from 'react';
import { ParticipantKind, type Room, RoomEvent } from 'livekit-client';
import { Volume2 } from 'lucide-react';
import { useSessionContext } from '@livekit/components-react';
import { canHear, silentWav } from '@/lib/sound';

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

export function SoundOn({ muted }: { muted: boolean }) {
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
