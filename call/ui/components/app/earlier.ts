'use client';

import { useEffect, useState } from 'react';
import { type ReceivedMessage, useSessionContext } from '@livekit/components-react';
import { nativePair } from '@/lib/native-call';

// A typed chat opens on the last of the one conversation, from any channel: when her agent joins it sends
// what she herself remembers of it (topic "viv.history", call/agent.py). Shown above the chat's own messages,
// so a chat reads as the same relationship going on, not as a blank page.

// (files: what the record keeps of a file the user sent, never its path or what was read from it)
type Said = {
  t: number;
  role: 'user' | 'assistant';
  turn?: string;
  text: string;
  interrupted?: boolean;
  files?: { name: string; type: string; bytes: number }[];
};

export function useEarlier(on: boolean): ReceivedMessage[] {
  const { room } = useSessionContext();
  const [earlier, setEarlier] = useState<ReceivedMessage[]>([]);
  useEffect(() => {
    if (!on || !room) return;
    let here = true;
    room.registerTextStreamHandler('viv.history', async (reader) => {
      try {
        const said: Said[] = JSON.parse(await reader.readAll());
        if (!here) return;
        setEarlier(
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
                from: item.role === 'user' ? room.localParticipant : undefined,
              }) as unknown as ReceivedMessage
          )
        );
      } catch {
        // only a courtesy: the chat works without it
      }
    });
    return () => {
      here = false;
      room.unregisterTextStreamHandler('viv.history');
    };
  }, [on, room]);
  // The same paired page owns its history through a transport restart.
  // A fresh history (including an empty one) still replaces it immediately.
  return on || nativePair() ? earlier : [];
}
