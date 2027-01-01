'use client';

import { useEffect, useState } from 'react';
import { type Room, RoomEvent } from 'livekit-client';
import { useSessionContext } from '@livekit/components-react';

// While a sentence waits for its words her agent says "late" on herself in the room, again every few seconds, and
// takes it back once they are here (call/agent.py hearing_late). A part of hers that ended says nothing more, so a
// line stands only this long after the last word of it. With each sentence that is over comes an empty word with its time.
const STANDS = 10_000;
export const LINES: Record<string, string> = {
  late: 'Still working out what you said. You can also type.',
  lost: 'That did not come through. Please type it, or say it again.',
  none: 'No sound is coming from your microphone. Check that it is on, or type.', // (hooks/use-said.ts)
};
/** The same where Talk is off by then: nobody would hear them say it. */
export const LOST_DARK =
  'That did not come through. Please type it, or press Talk and say it again.';
/** While LiveKit makes the line again: nothing said then is kept, and what is typed waits (lib/outbox.ts). */
export const LINE_GONE =
  "Viventium AI is reconnecting and can't hear you right now. Type it, or say it again in a moment.";

export function watchHearing(
  room: Room,
  say: (line: string) => void,
  through: (at: number) => void = () => {}
) {
  let last = 0; // (when the newest word was said, on her Mac's clock: an older one never comes back)
  let over: number | undefined;
  const look = () => {
    let word = '';
    let at = 0;
    for (const participant of room.remoteParticipants.values()) {
      if (!participant.isAgent) continue;
      const [said, stamp] = (participant.attributes['viv.hearing'] ?? '').split(' ');
      if (Number(stamp) > at) [word, at] = [said, Number(stamp)];
    }
    if (at && at === last) return;
    window.clearTimeout(over);
    if (at < last || !at) return say('');
    last = at;
    say(LINES[word] ?? '');
    if (word !== 'late') through(at);
    over = window.setTimeout(() => say(''), STANDS);
  };
  const events = [
    RoomEvent.ParticipantAttributesChanged,
    RoomEvent.ParticipantConnected,
    RoomEvent.ParticipantDisconnected,
    RoomEvent.ConnectionStateChanged,
  ] as const;
  for (const event of events) room.on(event, look);
  look();
  return () => {
    for (const event of events) room.off(event, look);
    window.clearTimeout(over);
  };
}

/** What stands beside the microphone while her hearing is late with a sentence, '' otherwise, and when her agent was last
 * through with one. */
export function useHearingLate(): [line: string, over: number] {
  const { room } = useSessionContext();
  const [line, setLine] = useState('');
  const [over, setOver] = useState(0);
  useEffect(() => {
    if (!room) return;
    setLine('');
    return watchHearing(room, setLine, setOver);
  }, [room]);
  return [line, over];
}
