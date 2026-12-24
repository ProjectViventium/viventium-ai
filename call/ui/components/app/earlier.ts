'use client';

import { useEffect, useState } from 'react';
import type { LocalParticipant } from 'livekit-client';
import { type ReceivedMessage, useSessionContext } from '@livekit/components-react';
import { type Said, nativePair } from '@/lib/native-call';

// A typed chat opens on the last of the one conversation, from any channel: when her agent joins it sends
// what she herself remembers of it (topic "viv.history", call/agent.py). Shown above the chat's own messages,
// so a chat reads as the same relationship going on, not as a blank page. Until she is here, a paired phone's app shows it
// as it was last: the app keeps those lines (vivLast), the page never writes them down, and only what she sends is kept,
// from her record as it stands (call/agent.py show_history), so what they asked to forget goes from the phone too.

const last = (): Said[] => {
  const kept = nativePair() && window.vivLast;
  return Array.isArray(kept) ? kept : [];
};
const MOST = 200_000; // characters, the newest lines first
function keep(said: Said[]) {
  let room = MOST;
  const from = said.findLastIndex((line) => (room -= line.text.length) < 0) + 1;
  nativePair()?.postMessage({ said: JSON.stringify(said.slice(from)) });
}

const received = (said: Said[], me: LocalParticipant) =>
  said.map(
    (item, n) =>
      ({
        id: item.turn ?? `earlier-${n}`,
        timestamp: item.t * 1000,
        // (what she put in a call's chat was simply shown there, as it is here)
        message: item.text.replace(/^\(in the chat\) /, ''),
        attributes:
          item.role === 'assistant' && item.interrupted === true
            ? { 'viv.speech.interrupted': '1' }
            : undefined,
        attachedFiles: (item.files ?? []).map((f) => ({
          name: f.name,
          size: f.bytes,
          type: f.type,
        })),
        type: item.role === 'user' ? 'chatMessage' : 'agentTranscript',
        from: item.role === 'user' ? me : undefined,
      }) as unknown as ReceivedMessage
  );

export function useEarlier(on: boolean): ReceivedMessage[] {
  const { room } = useSessionContext();
  const [earlier, setEarlier] = useState(() => received(last(), room?.localParticipant));
  useEffect(() => {
    if (!on || !room) return;
    let here = true;
    room.registerTextStreamHandler('viv.history', async (reader) => {
      try {
        const said: Said[] = JSON.parse(await reader.readAll());
        if (!here) return;
        setEarlier(received(said, room.localParticipant));
        keep(said);
      } catch {
        // only a courtesy: the chat works without it
      }
    });
    // (the same after each line said here, for the next opening only: nothing on this page moves)
    room.registerTextStreamHandler('viv.kept', async (reader) => {
      try {
        const said: Said[] = JSON.parse(await reader.readAll());
        if (here) keep(said);
      } catch {
        // (the next one comes with the next line)
      }
    });
    return () => {
      here = false;
      room.unregisterTextStreamHandler('viv.history');
      room.unregisterTextStreamHandler('viv.kept');
    };
  }, [on, room]);
  // The page owns its history through a transport restart.
  // A fresh history (including an empty one) still replaces it immediately.
  return earlier;
}
