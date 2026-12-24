// Her voice in this Mac's menu bar, in the conversation this page shows (call/mac_voice.py: this page's call leg). One Mac
// and one person: whichever of the two has the microphone, the page lights the same mode and the same microphone, and a tap
// on what is lit ends it there. Known by what the token route signed (app/api/token: the leg's page and its kind), never by
// a name a person gives. Typed state only; nothing but types is imported, so it runs as it is in Node too
// (tests/menu_voice.mjs).
import type { Room } from 'livekit-client';

const LEG_OF = 'viv.leg_of'; // (call/agent.py LEG_OF; app/api/token/route.ts)
const MAC_VOICE = 'voice_assistant_user_voice_'; // (app/api/token/route.ts MAC_VOICE)

type Person = {
  identity: string;
  attributes?: Readonly<Record<string, string>>;
  isMicrophoneEnabled?: boolean;
};

export type MenuVoice = {
  /** Who it is in the room. */
  identity: string;
  /** Its microphone is on; until then it is on its way. */
  hears: boolean;
};

/** Her voice in the menu bar as this page's own leg, or nothing. */
export function menuVoice(
  page: string | undefined,
  others: Iterable<Person>
): MenuVoice | undefined {
  if (!page) return undefined;
  for (const one of others)
    if (one.identity.startsWith(MAC_VOICE) && one.attributes?.[LEG_OF] === page)
      return { identity: one.identity, hears: !!one.isMicrophoneEnabled };
  return undefined;
}

/** Turned off from this page: told to that voice alone, in the words her agent uses for it (call/mac_voice.py live_told), so
 * the menu bar takes it as asked and stays off. */
export function endMenuVoice(
  room: { localParticipant: Pick<Room['localParticipant'], 'sendText'> },
  voice: MenuVoice
): Promise<unknown> {
  return room.localParticipant.sendText(JSON.stringify({ ears: false }), {
    topic: 'viv.live',
    destinationIdentities: [voice.identity],
  });
}
