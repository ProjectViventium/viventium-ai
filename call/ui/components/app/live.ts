'use client';

import { useEffect, useRef } from 'react';
import { type Participant, RoomEvent } from 'livekit-client';
import { useSessionContext } from '@livekit/components-react';
import { useHearing } from '@/components/app/mind-line';
import { LOOK_AGAIN, type Live, MICROPHONE_FAILED, liveAsk } from '@/lib/live';
import { defaultInputInstead, wishMicrophone } from '@/lib/microphone-wish';
import { pageModes } from '@/lib/mode-choice';
import { nativePair } from '@/lib/native-call';

// The page's side of what the menu bar changes on this conversation (lib/live.ts): her agent's messages on the room's
// "viv.live" text stream, each done by the page's own controls.
export function useLive(onMode: (id: string) => void) {
  const { room } = useSessionContext();
  const mode = useRef(onMode);
  const hearing = useHearing();
  const blocked = useRef(hearing);
  blocked.current = hearing;
  mode.current = onMode;
  useEffect(() => {
    if (!room) return;
    const look = () => window.dispatchEvent(new Event(LOOK_AGAIN));
    // Her agent tells what moves from the moment it is there: once for each, what moved while it was coming.
    let known = '';
    const there = (now: Record<string, string>, who: Participant) => {
      if (now['lk.agent.state'] !== 'listening' || who.identity === known) return;
      known = who.identity;
      look();
    };
    room.on(RoomEvent.ParticipantAttributesChanged, there);
    room.registerTextStreamHandler('viv.live', async (reader) => {
      try {
        liveAsk(JSON.parse(await reader.readAll()) as Live, {
          microphone: (on) => {
            // The native phone uses CallKit, even while its call is starting.
            // A Mac menu command must never open a parallel WebKit microphone.
            if (nativePair() || window.vivSheet || (on && blocked.current)) return;
            wishMicrophone(room.localParticipant, on);
            return room.localParticipant
              .setMicrophoneEnabled(on)
              .catch((error) =>
                defaultInputInstead(room, error, (why) =>
                  window.dispatchEvent(new CustomEvent(MICROPHONE_FAILED, { detail: why }))
                )
              );
          },
          mode: (id, at) => {
            if (pageModes.shows(at)) mode.current(id); // (never one older than this page's own last choice)
          },
          look,
        });
      } catch {
        // (a message that is not one of these is left alone)
      }
    });
    return () => {
      room.off(RoomEvent.ParticipantAttributesChanged, there);
      room.unregisterTextStreamHandler('viv.live');
    };
  }, [room]);
}
