import { ParticipantKind } from 'livekit-client';
import type { ReceivedMessage } from '@livekit/components-react';

// LiveKit assigns different IDs to captions and saved turns. A live status stands on
// its own. Only restored history can reliably attach the state to a particular caption.
export function speechStatus(line: ReceivedMessage): 'live' | 'history' | undefined {
  if (!line.attributes?.['viv.speech.interrupted']) return;
  if (line.type === 'agentTranscript' && !line.from) return 'history';
  if (
    line.type === 'chatMessage' &&
    !line.from?.isLocal &&
    line.from?.kind === ParticipantKind.AGENT
  )
    return 'live';
}
