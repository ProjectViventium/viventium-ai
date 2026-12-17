import type { LocalParticipant, Participant } from 'livekit-client';
import type { ReceivedMessage } from '@livekit/components-react';

// Their spoken words through a call leg of this page (their phone's native call in this room, call/agent.py His) are theirs.
// LiveKit's transcript files every transcription not from this page's own identity as hers (useSessionMessages), so a
// line from a participant whose token, signed by this Mac's token route, names this page (viv.leg_of) is filed as this
// page's own: typed in the token, never read from a name. Kept per line in `his`: once the leg has left, LiveKit no
// longer finds who sent its earlier lines, and they would turn into hers.
const LEG_OF = 'viv.leg_of'; // (call/agent.py LEG_OF, call/ui/app/api/token/route.ts)

export function legOf(person: Participant | undefined, page: LocalParticipant): boolean {
  return !!person && !person.isLocal && person.attributes?.[LEG_OF] === page.identity;
}

export function hisLines(
  messages: ReceivedMessage[],
  page: LocalParticipant,
  his: Set<string>
): ReceivedMessage[] {
  return messages.map((message) => {
    if (message.type === 'agentTranscript' && legOf(message.from, page)) his.add(message.id);
    if (message.type !== 'agentTranscript' || !his.has(message.id)) return message;
    return { ...message, type: 'userTranscript', from: page } as ReceivedMessage;
  });
}
