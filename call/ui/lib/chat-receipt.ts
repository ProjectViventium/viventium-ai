import type { LocalParticipant, Room } from 'livekit-client';
import { ParticipantKind } from 'livekit-client';
import type { ReceivedMessage } from '@livekit/components-react';
import type { Unsent } from './outbox';

/** Whether her program in this room says when a line is hers (viv.chat.saved). */
export function givesReceipts(room: Pick<Room, 'remoteParticipants'>): boolean {
  return Array.from(room.remoteParticipants.values()).some(
    (peer) => peer.kind === ParticipantKind.AGENT && peer.attributes['viv.receipt'] === '1'
  );
}

/** A line that waits (outbox.ts), as the transcript shows it: theirs, with its files, from the moment it was sent. One
 * with files that she is at (a long recording) stands as hers does, and she thinks, unless they pressed Stop. */
export function asSent(line: Unsent, me: LocalParticipant): ReceivedMessage {
  const working = line.working && line.files.length > 0;
  return {
    id: line.key,
    type: 'chatMessage',
    timestamp: line.at,
    message: line.text,
    from: me,
    attributes: {
      'viv.turn': line.key,
      [working ? (line.stopped ? 'viv.stopped' : 'viv.working') : 'viv.unsent']: '1',
      ...(line.later && { 'viv.later': '1' }), // (she is not at it, and nothing she says now is about it)
    },
    attachedFiles: line.files,
  } as unknown as ReceivedMessage;
}

// LiveKit shows a sent line of its own accord, each time it was sent, before it is known to have arrived. Until it is hers
// the waiting line stands for it; then the first of LiveKit's does, by the same id, so nothing on the page is drawn anew,
// or the one in her history.
export function confirmed(
  messages: ReceivedMessage[],
  earlier: ReceivedMessage[],
  waiting: Unsent[]
): ReceivedMessage[] {
  const seen = new Set([...earlier.map((m) => m.id), ...waiting.map((line) => line.key)]);
  return messages.flatMap((m) => {
    const key = m.from?.isLocal && m.attributes?.['viv.turn'];
    if (!key) return [m];
    if (seen.has(key)) return [];
    seen.add(key);
    return [{ ...m, id: key }];
  });
}

/** What each line that waits stands behind now: the last message, and one of theirs behind the other. */
export function standing(behind: Map<string, string>, last: string | undefined, unsent: Unsent[]) {
  if (!last) return;
  for (const { key } of unsent) {
    behind.delete(key); // (inPlace goes by the order they were set in: the one that goes first, first)
    behind.set(key, last);
    last = key;
  }
}

/** A line that waited stood under everything. Hers now, it stays under what it stood behind (`behind`: its number, and the
 * id of the last message then), also where LiveKit's own order goes by when it was sent. */
export function inPlace(
  messages: ReceivedMessage[],
  behind: Map<string, string>
): ReceivedMessage[] {
  const out = [...messages];
  for (const [key, last] of behind) {
    const from = out.findIndex((m) => m.id === key);
    const to = out.findIndex((m) => m.id === last);
    if (from >= 0 && to > from) out.splice(to, 0, ...out.splice(from, 1));
  }
  return out;
}
