import type { LocalParticipant, Room } from 'livekit-client';
import { ParticipantKind } from 'livekit-client';
import type { ReceivedMessage } from '@livekit/components-react';
import type { Left } from './native-call';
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
      ...(!line.later && !line.beside && { 'viv.sentAt': String(line.at) }),
      ...(line.note && { 'viv.note': line.note }),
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
    const key = m.attributes?.['viv.turn'];
    if (!key) return [m];
    if (seen.has(key)) return [];
    if (!m.from?.isLocal) return [m]; // a reply still streaming can have several parts
    seen.add(key);
    return [{ ...m, id: key }];
  });
}

/** What each line that waits stands behind now: the last message, and one of theirs behind the other. */
export function standing(behind: Map<string, string>, last: string | undefined, unsent: Unsent[]) {
  if (!last) return;
  for (const { key, note } of unsent) {
    if (note) continue; // Its own time survives a later delivery and a reload.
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

/** A saved or withdrawn turn is also a receipt. Project it before appending local files, even
 * in the render before the outbox hears about it. */
export function chatMessages(
  received: ReceivedMessage[],
  earlier: ReceivedMessage[],
  known: ReceivedMessage[],
  withdrawn: ReadonlyMap<string, string | null> | undefined,
  unsent: Unsent[],
  me: LocalParticipant,
  behind: Map<string, string>,
  awaitingEcho: Set<string>,
  other: Left[] = []
) {
  const saved: string[] = [];
  const waiting = unsent.filter(({ key }) => {
    if (!withdrawn?.has(key) && !known.some((line) => line.id === key)) return true;
    saved.push(key);
    awaitingEcho.add(key);
    return false;
  });
  const delivered = inPlace(confirmed(received, earlier, waiting), behind);
  // If the upload has not returned, use the saved row until the local echo takes its place.
  for (const key of awaitingEcho) {
    const row = known.find((line) => line.id === key);
    if (
      !row ||
      withdrawn?.get(key) === null ||
      earlier.some((line) => line.id === key) ||
      delivered.some((line) => line.id === key)
    )
      awaitingEcho.delete(key);
    else delivered.push(row);
  }
  standing(behind, delivered.at(-1)?.id, waiting);
  // A hint from the phone is never a waiting line or a receipt.
  const hints = other
    .filter(({ key }) => !withdrawn?.has(key) && !known.some((row) => row.id === key))
    .map(({ key, note, at, failed }) => ({
      id: key,
      type: 'chatMessage' as const,
      timestamp: at,
      message: '',
      from: me,
      attributes: { 'viv.elsewhere': '1', 'viv.noteAt': String(at) },
      noteError: `${note === 'video' ? 'Video' : 'Voice'} note kept. ${failed ? 'Tap Retry' : 'It sends'} once you are back on the connection you recorded it on.`,
    }));
  // (a note kept for another Mac belongs to that conversation: here it is named beside the box alone)
  const here = waiting.filter((line) => !line.otherMac).map((line) => asSent(line, me));
  return { messages: [...delivered, ...hints, ...here], saved };
}
