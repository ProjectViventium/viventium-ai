'use client';

import { useEffect, useRef } from 'react';
import { type Participant, RoomEvent } from 'livekit-client';
import { useSessionContext } from '@livekit/components-react';
import { useConversationDraft } from '@/components/app/conversation-draft';
import { HEARING_COMES, useHearing } from '@/components/app/mind-line';
import { HELLO_ASKED, answerAloud, helloOver, inFront } from '@/lib/first-hello';
import { ACCOUNTS_MOVED, LOOK_AGAIN, type Live, MICROPHONE_FAILED, liveAsk } from '@/lib/live';
import {
  cameOnByItself,
  choseMicrophone,
  defaultInputInstead,
  wishMicrophone,
} from '@/lib/microphone-wish';
import { pageModes } from '@/lib/mode-choice';
import { nativePair } from '@/lib/native-call';
import { isAway } from '@/lib/put-away';

// The page's side of what the menu bar changes on this conversation (lib/live.ts): her agent's messages on the room's
// "viv.live" text stream, each done by the page's own controls.
// shown: the mode the page shows.
export function useLive(onMode: (id: string) => void, shown?: string) {
  const { room } = useSessionContext();
  const mode = useRef(onMode);
  const hearing = useHearing();
  const blocked = useRef(hearing);
  blocked.current = hearing;
  mode.current = onMode;
  const showing = useRef(shown);
  showing.current = shown;
  const { writing, files, isSending } = useConversationDraft();
  const draft = useRef(false); // (they are typing: words or files not sent yet)
  draft.current = Boolean(writing || files.length || isSending);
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
            if (on && isAway()) return; // (never behind a closed window, nor made good once it is opened again)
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
          accounts: (answered) =>
            window.dispatchEvent(new CustomEvent(ACCOUNTS_MOVED, { detail: answered })),
        });
      } catch {
        // (a message that is not one of these is left alone)
      }
    });
    // (her very first hello was said: Talk goes on by itself for the answer, once: lib/first-hello.ts)
    const me = room.localParticipant;
    let here = true;
    // (beside the conversation, in Settings, nobody sees it go on: it waits for them there as for her hearing on its way)
    const hears = () => (window.location.pathname === '/' ? blocked.current : HEARING_COMES);
    room.registerRpcMethod('viv.hello', () => {
      window.dispatchEvent(new Event(HELLO_ASKED));
      return answerAloud({
        free: () =>
          here &&
          !isAway() &&
          showing.current === 'talk' &&
          !me.isMicrophoneEnabled &&
          !choseMicrophone(me) &&
          !draft.current &&
          !document.hidden &&
          !nativePair() &&
          !window.vivSheet,
        hearing: hears,
        loads: () => hears() === HEARING_COMES,
        front: (still, wait, busyUntil) => inFront(window, still, wait, busyUntil),
        on: async () => {
          wishMicrophone(me, true);
          try {
            cameOnByItself(me);
            await me.setMicrophoneEnabled(true);
            cameOnByItself(me, Date.now(), true);
          } finally {
            if (!me.isMicrophoneEnabled) wishMicrophone(me, false); // (it did not go on: not kept as on)
          }
          return me.isMicrophoneEnabled;
        },
      }).finally(helloOver);
    });
    return () => {
      here = false;
      room.unregisterRpcMethod('viv.hello');
      room.off(RoomEvent.ParticipantAttributesChanged, there);
      room.unregisterTextStreamHandler('viv.live');
    };
  }, [room]);
}
