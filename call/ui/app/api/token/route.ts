import { NextResponse } from 'next/server';
import {
  AccessToken,
  type AccessTokenOptions,
  RoomConfiguration,
  TokenVerifier,
  TrackSource,
  type VideoGrant,
} from 'livekit-server-sdk';
import { type InlineMode, NATIVE_AUDIO } from '@/lib/native-call';
import { allowed, arrivedAt, fromPhone, onBackup } from '../settings/carry';
import { mindDown, mindSays } from './mind';
import { paired, phoneTag, renewed, roundMark } from './pairing';
import { claim, hearing, heldUp, hers, ready, rooms, settingUp, taken } from './ready';
import { currentReplies } from './replies';

type ConnectionDetails = {
  serverUrl: string;
  roomName: string;
  participantName: string;
  participantToken: string;
};

// Light's own LiveKit key, made once on this Mac and kept in its Keychain: ./vx gives it to this page, LiveKit and her
// agent through their environment (never a file or a command line).
const API_KEY = process.env.LIVEKIT_API_KEY;
const API_SECRET = process.env.LIVEKIT_API_SECRET;
const LIVEKIT_URL = process.env.LIVEKIT_URL;

// don't cache the results
export const revalidate = 0;

// Who may use these three: the page on this computer, as in Settings (allowed() in ../settings/carry.ts), or the
// phone at the phone address once paired (./pairing.ts). A call's token lets whoever holds it hear and speak
// with her, so another site open in the browser, a name pointed at this computer or another device on the local network
// never gets one, nor holds her restarts, nor learns whether she is up.
function caller(req: Request, writing: boolean): 'mac' | 'phone' | null {
  if (allowed(req, writing)) return 'mac';
  if (fromPhone(req, writing) && paired(req)) return 'phone';
  return null;
}
const refused = () => new NextResponse('Not from here.', { status: 403 });

// Where the phone reaches LiveKit from the address it came to (wss: VX_LAN_LIVEKIT_URL on the local network, or the same
// port on the tailnet name while calling from away is on: ../settings/carry.ts): LIVEKIT_URL is this computer's own.
function phoneLiveKit(req: Request): string | null {
  return arrivedAt(req)?.livekit ?? null;
}

// The call door's own address for a page to reach (https, as the phone's browser checks its certificate), or null.
function phoneDoor(req: Request): string | null {
  const lk = phoneLiveKit(req);
  return lk ? `https://${new URL(lk).host}/` : null;
}

const PASS = 'x-viv-pass'; // (a page's last pass, when it comes back: components/app/app.tsx)

// How long her room stays, with her in it, after a page dropped off without closing (a phone locked in a pocket, a line
// lost): LiveKit's own departure time. A return in that time is the same room, and an answer that came meanwhile is
// there. A page that is closed ends its conversation at once, as before (call/agent.py His.closes).
const KEPT = 30 * 60;

// The room a page was in, if she still waits for it there: the page shows its last pass (made only here), and it is the
// same page's (this Mac's, or the same paired phone's). Null: a new room, as before.
async function back(req: Request, who: 'mac' | 'phone', pass: unknown) {
  if (typeof pass !== 'string' || !pass || pass.length > 4096) return null;
  try {
    const was = await new TokenVerifier(API_KEY!, API_SECRET!).verify(pass, '7d'); // (the pairing is what expires)
    const { sub: identity, attributes, video } = was;
    if (
      !identity?.startsWith(`voice_assistant_user_${who}_`) ||
      !video?.room ||
      attributes?.[LEG_OF]
    )
      return null;
    if (who === 'phone' && phoneTag(req, 'page', identity) !== attributes?.['viv.phone_page'])
      return null;
    return (await hers(video.room)) ? { identity, room: video.room } : null;
  } catch {
    return null;
  }
}

// One Mac, one person, one conversation: talking from this Mac's menu bar with no page open, they open the window, and it
// is that conversation, with what was just said in it. Her voice there has been the leg of a page from its first moment
// (POST below): of one that is still to come. That page is whoever opens here first while nobody of that name is in the
// room, so nothing ends, no second place is asked for, and a page loaded again comes back to it. Found in LiveKit's own
// list, never from what is asked; only for a page of this Mac, and only as it joins (JOINS: lib/joins.ts). taking: its
// token is made now, and a name is never given to two (LiveKit would put the first one out): who asks while a pass of a
// moment ago is not used yet waits until it is, and is then answered as any other, or until it no longer counts (that
// window went again), and is that page.
const JOINS = 'x-viv-joins';
const WINDOW = 'x-viv-window';
const START = 45; // seconds allowed for a call to start (claimed below)
const COMES = 4_000; // (from its pass until a window is in the room, on a slow Mac)
type Page = { identity: string; room: string };
// Between issuing a pass and appearing in LiveKit, neither side can see the other yet.
// Pair the two real starts here, without an await between looking and choosing.
let opening: (Page & { voice: boolean; at: number; tab: string | null }) | undefined;
function meet(
  voice: boolean,
  found: Page | null,
  previous: Page | null,
  tab: string | null
): Page | null {
  if (found && !voice) return found;
  if (!found && opening && opening.voice !== voice && Date.now() - opening.at < START * 1000) {
    // Even if the page arrives and reloads first, the pending voice still names that page.
    if (!voice && tab && opening.tab && tab !== opening.tab) return previous;
    opening.voice = true;
    opening.tab ??= tab;
    reserve(opening, opening.tab);
    return opening;
  }
  const page = found ??
    previous ?? {
      identity: `${MAC_PAGE}${crypto.randomUUID()}`,
      room: `conversation_${crypto.randomUUID()}`,
    };
  if (voice && opening?.identity === page.identity) tab = opening.tab;
  opening = { ...page, voice, tab, at: Date.now() };
  void seen(opening);
  return opening;
}
// Once it is in its room it is found there, for as long as it stays: a talk that has ended is never joined.
async function seen(mine: NonNullable<typeof opening>) {
  while (opening === mine && Date.now() - mine.at < START * 1000) {
    await new Promise((later) => setTimeout(later, 200));
    const people = await rooms()
      .listParticipants(mine.room)
      .catch(() => []);
    if (
      people.some((one) => (mine.voice ? one.attributes?.[LEG_OF] : one.identity) === mine.identity)
    )
      mine.at = 0;
  }
}
let given = { identity: '', at: 0, tab: null as string | null }; // (that page's name, and when it was given out)
function reserve({ identity, room }: Page, tab: string | null) {
  given = { identity, tab, at: Date.now() };
  void arrives(given, room);
}
const onItsWay = (identity: string) => given.identity === identity && Date.now() - given.at < COMES;
// (once it is in the room it is found there: its pass is used, and a page loaded again a second later is held up by nothing)
async function arrives(mine: typeof given, room: string) {
  while (given === mine && onItsWay(mine.identity)) {
    await new Promise((later) => setTimeout(later, 200));
    const people = await rooms()
      .listParticipants(room)
      .catch(() => []);
    if (people.some((one) => one.identity === mine.identity)) mine.at = 0;
  }
}
async function inMenuBar(
  req: Request,
  taking = false
): Promise<{ identity: string; room: string } | null> {
  const talks = (await everybody()).flatMap(({ room, people }) => {
    const voice = people.find((one) => one.identity.startsWith(MAC_VOICE));
    const identity = voice?.attributes?.[LEG_OF];
    return identity?.startsWith(MAC_PAGE) && !people.some((one) => one.identity === identity)
      ? [{ identity, room, since: Number(voice?.joinedAt ?? 0) }]
      : [];
  });
  talks.sort((a, b) => b.since - a.since); // (one that was cut off can stand beside the new one for a few seconds)
  for (const { identity, room } of talks) {
    // A participant can already be there while the agent is still joining the room we just made.
    if (opening?.room === room)
      opening.at = 0; // if it disappears before the POST, it ended
    else if (!(await hers(room).catch(() => false))) continue;
    const tab = req.headers.get(WINDOW);
    if (onItsWay(identity) && (!tab || tab !== given.tab)) {
      await new Promise((later) => setTimeout(later, 200));
      return await inMenuBar(req, taking);
    }
    if (taking) reserve({ identity, room }, tab);
    return { identity, room };
  }
  return null;
}

// The other way round: their window was closed and its page waits behind it (lib/put-away.ts), so none of her conversations
// is open, and they talk from the menu bar. Her voice goes on in that page's own room, as its leg.
async function behindWindow(): Promise<{ identity: string; room: string } | null> {
  for (const { room, people } of await everybody()) {
    const page = people.find(
      (one) => one.identity.startsWith(MAC_PAGE) && one.attributes?.[LEG_OF] === undefined
    );
    if (!page || people.some((one) => one.identity.startsWith(MAC_VOICE))) continue;
    if (opening?.room === room || (await hers(room).catch(() => false)))
      return { identity: page.identity, room };
  }
  return null;
}

/** Who is in each open room, her agents left out. LiveKit does not answer: nobody, and a conversation of its own, as ever. */
async function everybody() {
  try {
    const open = await rooms().listRooms();
    return await Promise.all(
      open.map(async ({ name: room }) => ({
        room,
        people: (await rooms().listParticipants(room)).filter((one) => one.kind === PERSON),
      }))
    );
  } catch {
    return [];
  }
}

// Whether she can take a call right now, and who is asking: the call page asks before it offers "Start call". "mac" is
// the page on this computer, "phone" a paired phone; a phone at the phone address that is not paired yet is told so
// (its page then opens the pairing page, /pair) and learns nothing else. Anyone else: refused, as before. A paired
// phone also learns when Viventium's root was made new since it trusted one (its pairing page then shows the steps and
// the fingerprint), and where the call's door is, to see whether it trusts the new one yet. Both also learn when the last
// start found that her mind cannot answer until something is changed (mind: 'down', ./mind.ts): the page then says
// so at its top.
export async function GET(req: Request) {
  const who = caller(req, false);
  if (!who) {
    if (fromPhone(req, false))
      return NextResponse.json(
        { ready: false, here: 'unpaired' },
        { status: 403, headers: { 'Cache-Control': 'no-store' } }
      );
    return refused();
  }
  const fresh = who === 'phone' ? renewed(req) : null;
  const up = await ready();
  const waits = up && who === 'mac' && !!req.headers.get(JOINS) && !!(await inMenuBar(req));
  const kept = waits || (up && !!(await back(req, who, req.headers.get(PASS))));
  // (in the app's first setup the app's own window says why she does not start, and of which account)
  const setup = await settingUp();
  const why = setup ? '' : await mindSays();
  return NextResponse.json(
    {
      ready: up,
      here: who,
      hearing: await hearing(),
      held: await heldUp(),
      ...(waits ? { waits } : {}), // (told only to a page that joins: its pass from before is another room's)
      ...(kept ? { kept } : up && (await taken()) ? { full: true } : {}), // (her room is still open, or they talk from the menu bar; or every one is taken)
      ...(!setup && (await mindDown()) ? { mind: 'down' } : {}),
      ...(why ? { why } : {}), // (her provider's refusal, as the start says it)
      ...(fresh ? { renewed: true, ...fresh, door: phoneDoor(req) } : {}),
      ...(who === 'phone' && onBackup(req) ? { backup: true } : {}), // (the home address, with calling from away on)
    },
    { headers: { 'Cache-Control': 'no-store' } }
  );
}

// The page joining its conversation: waits until she can answer, and marks it as starting so a settings change holds
// its restart. (The token below is fetched by the session itself, so it cannot be what waits or what marks.) With every
// conversation she takes at once open, nothing is marked and the page is told so (429): it asks again by itself.
export async function PUT(req: Request) {
  if (!caller(req, true)) return refused();
  return (await claimed()) ?? new NextResponse(null, { status: 204 });
}

// Why no conversation can open now, or null once one can.
async function claimed(): Promise<NextResponse | null> {
  const place = await claim(START);
  if (place === 'full')
    return new NextResponse('Viventium AI has every conversation she takes at once open.', {
      status: 429,
    });
  if (place) return null;
  return new NextResponse('Viventium AI is still starting. Try again in a moment.', {
    status: 503,
  });
}

export async function POST(req: Request) {
  const who = caller(req, true);
  if (!who) return refused();
  const serverUrl = who === 'phone' ? phoneLiveKit(req) : LIVEKIT_URL;
  if (who === 'phone' && !serverUrl)
    return new NextResponse('Calls from your phone are not set up yet.', { status: 503 });

  try {
    if (serverUrl === undefined || serverUrl === null) {
      throw new Error('LIVEKIT_URL is not defined');
    }
    if (API_KEY === undefined) {
      throw new Error('LIVEKIT_API_KEY is not defined');
    }
    if (API_SECRET === undefined) {
      throw new Error('LIVEKIT_API_SECRET is not defined');
    }

    // Parse room config from request body.
    const body = await req.json();
    if (body?.replies !== undefined) {
      if (who !== 'phone') return refused();
      const text = await currentReplies(req, body.replies);
      if (!text || !paired(req)) return refused();
      return new NextResponse(text, {
        headers: { 'Cache-Control': 'no-store', 'Content-Type': 'application/json' },
      });
    }
    if (body?.leg !== undefined) return await leg(req, who, body.leg, serverUrl);
    // Her voice in this Mac's menu bar (call/mac_voice.py): no page open to join, so a room of its own, a microphone only,
    // or that of the page behind their closed window (behindWindow).
    // Only from this Mac: a phone's voice is its own page and its app's leg.
    const voice = body?.voice === true;
    if (voice && who !== 'mac') return refused();
    const roomConfig = body?.room_config
      ? RoomConfiguration.fromJson(body.room_config, { ignoreUnknownFields: true })
      : new RoomConfiguration();

    if (roomConfig.metadata === NATIVE_AUDIO) roomConfig.metadata = '';
    if (who === 'phone' && body?.participant_metadata === NATIVE_AUDIO && !roomConfig.metadata)
      roomConfig.metadata = NATIVE_AUDIO;

    // Generate participant token
    const participantName = 'user';
    // One kind of room for every conversation (the requirement: no chat/call path separation): typing and talking
    // happen in the same room, and her agent follows the microphone (call/agent.py set_voice). Unique per page visit:
    // memory summaries and telemetry group a conversation by its room name.
    // Back from an absence, it is the same page in the same room, if she still waits there (back, KEPT).
    // Talking from this Mac's menu bar, their window opens on that conversation (inMenuBar).
    const joins = who === 'mac' && !voice && !!req.headers.get(JOINS);
    const here = voice ? await behindWindow() : joins ? await inMenuBar(req, true) : null;
    const previous = voice || here ? null : await back(req, who, req.headers.get(PASS));
    if (joins && !here && !previous && req.headers.get(JOINS) !== 'claimed') {
      // (told that a conversation waits for it, this page claimed no place; that one ended meanwhile: claimed here)
      const refusal = await claimed();
      if (refusal) return refusal;
    }
    const page = voice || joins ? meet(voice, here, previous, req.headers.get(WINDOW)) : previous;
    if (voice && here)
      return await legToken(
        here.room,
        here.identity,
        `${MAC_VOICE}${crypto.randomUUID()}`,
        serverUrl
      );
    const participantIdentity = voice
      ? `${MAC_VOICE}${crypto.randomUUID()}`
      : (page?.identity ?? `voice_assistant_user_${who}_${crypto.randomUUID()}`);
    const roomName = page?.room ?? `conversation_${crypto.randomUUID()}`;
    if (!voice) roomConfig.departureTimeout = KEPT;

    const owner = who === 'phone' ? phoneTag(req, 'page', participantIdentity) : null;
    if (who === 'phone' && !owner) return refused();
    const participantToken = await createParticipantToken(
      {
        identity: participantIdentity,
        ...(owner ? { attributes: { 'viv.phone_page': owner, 'viv.round': roundMark() } } : {}),
        // (her voice in the menu bar is the leg of a page from its first moment: of the one that opens on it, if any)
        ...(voice ? { attributes: { [LEG_OF]: page!.identity } } : {}),
        name: participantName,
      },
      roomName,
      roomConfig,
      voice
    );

    // Return connection details
    const data: ConnectionDetails = {
      serverUrl,
      roomName,
      participantName,
      participantToken,
    };
    const headers = new Headers({
      'Cache-Control': 'no-store',
    });
    return NextResponse.json(data, { headers });
  } catch (error) {
    if (error instanceof Error) {
      console.error(error);
      return new NextResponse(error.message, { status: 500 });
    }
  }
}

// A call leg (the same conversation): a second connection of theirs into the room their page is already in, so her ears can
// follow it (call/agent.py His) while the page keeps the typed chat, files, Stop and sound. Two kinds, each typed here:
// - their phone's native call: asked as {leg: {room, identity, mode?}} for itself, and only by a phone they paired:
//   LiveKit's own server API must show that identity in that room, as a person (not her agent, not another leg).
// - her voice in this Mac's menu bar (call/mac_voice.py, no screen): asked as {leg: {room}} from this Mac only; it names
//   no identity: the route finds the one page of this Mac in that room itself (voice_assistant_user_mac_*, a person, not
//   a leg), and refuses while a voice of the menu bar is in that room already (one voice at a time). With no page open it
//   has a room of its own, as the leg of a page that is still to come (inMenuBar).
// The leg is a new identity whose token, signed here, names the page (viv.leg_of): the agent trusts that attribute because
// only this route signs it, never a name. No metadata grant (it cannot rename itself or change its attributes), and no
// room config (the room is open already, with her in it). Anything else asked as a leg is refused: never a new room.
const LEG_OF = 'viv.leg_of'; // (call/agent.py LEG_OF)
const PERSON = 0; // (ParticipantInfo.Kind STANDARD in LiveKit's protocol: a person, not an agent, SIP or ingress)
const MAC_PAGE = 'voice_assistant_user_mac_'; // (call/agent.py mac_participant)
const MAC_VOICE = 'voice_assistant_user_voice_'; // (call/agent.py on_this_mac)

async function leg(req: Request, who: 'mac' | 'phone', asked: unknown, serverUrl: string) {
  const { room, identity, mode } = (asked ?? {}) as {
    room?: unknown;
    identity?: unknown;
    mode?: unknown;
  };
  if (typeof room !== 'string' || !room || room.length > 128)
    return new NextResponse('That is not a conversation of yours.', { status: 400 });
  if (who === 'mac')
    return mode === undefined ? await macLeg(room, identity, serverUrl) : refused();
  if (mode !== undefined && mode !== 'talk' && mode !== 'wing' && mode !== 'listen')
    return refused();
  if (typeof identity !== 'string' || !identity || identity.length > 128)
    return new NextResponse('That is not a conversation of yours.', { status: 400 });
  let page;
  try {
    page = await rooms().getParticipant(room, identity);
  } catch {
    return new NextResponse('That conversation is not open here.', { status: 404 });
  }
  if (page.identity !== identity || page.kind !== PERSON || page.attributes?.[LEG_OF] !== undefined)
    return refused();
  const owner = phoneTag(req, 'page', identity);
  if (!owner || owner !== page.attributes?.['viv.phone_page']) return refused();
  const activeLeg = `voice_assistant_leg_${crypto.randomUUID()}`;
  const tag = phoneTag(req, 'replies', activeLeg);
  if (!tag) return refused();
  return await legToken(room, identity, activeLeg, serverUrl, { tag, mode });
}

// Her voice in the menu bar, joining the conversation their page on this Mac has open (see leg above).
async function macLeg(room: string, identity: unknown, serverUrl: string) {
  if (identity !== undefined) return refused(); // (it never names whose leg it is: the route finds the page)
  let people;
  try {
    people = await rooms().listParticipants(room);
  } catch {
    return new NextResponse('That conversation is not open here.', { status: 404 });
  }
  if (people.some((one) => one.identity.startsWith(MAC_VOICE)))
    return new NextResponse('Her voice in the menu bar is in that conversation already.', {
      status: 409,
    });
  const page = people.find(
    (one) =>
      one.identity.startsWith(MAC_PAGE) &&
      one.kind === PERSON &&
      one.attributes?.[LEG_OF] === undefined
  );
  if (!page)
    return new NextResponse('No page of this Mac is in that conversation.', { status: 404 });
  meet(true, { identity: page.identity, room }, null, null);
  return await legToken(room, page.identity, `${MAC_VOICE}${crypto.randomUUID()}`, serverUrl);
}

async function legToken(
  room: string,
  page: string,
  identity: string,
  serverUrl: string,
  phone?: { tag: string; mode?: InlineMode }
) {
  const at = new AccessToken(API_KEY, API_SECRET, {
    identity,
    name: 'user',
    attributes: {
      [LEG_OF]: page,
      ...(phone ? { 'viv.replies_for': phone.tag, 'viv.round': roundMark() } : {}),
      ...(phone?.mode ? { 'viv.initial_mode': phone.mode } : {}),
    },
    ttl: '15m',
  });
  at.addGrant({
    room,
    roomJoin: true,
    canPublish: process.env.STT !== 'off',
    canPublishSources: [TrackSource.MICROPHONE], // (a call leg is a voice: never a camera or a screen)
    canPublishData: true, // (Talk, Quiet or Listen: the page's own viv.mode message)
    canSubscribe: true,
    canUpdateOwnMetadata: false,
  });
  const data: ConnectionDetails = {
    serverUrl,
    roomName: room,
    participantName: 'user',
    participantToken: await at.toJwt(),
  };
  return NextResponse.json(data, { headers: { 'Cache-Control': 'no-store' } });
}

function createParticipantToken(
  userInfo: AccessTokenOptions,
  roomName: string,
  roomConfig: RoomConfiguration | undefined,
  voice = false
): Promise<string> {
  const at = new AccessToken(API_KEY, API_SECRET, {
    ...userInfo,
    ttl: '15m',
  });
  const grant: VideoGrant = {
    room: roomName,
    roomJoin: true,
    canPublish: process.env.STT !== 'off',
    canPublishData: true,
    canSubscribe: true,
    ...(userInfo.attributes?.['viv.phone_page'] ? { canUpdateOwnMetadata: false } : {}),
    // (her voice in the menu bar is a voice: never a camera or a screen, and it cannot rename itself)
    ...(voice ? { canPublishSources: [TrackSource.MICROPHONE], canUpdateOwnMetadata: false } : {}),
  };
  at.addGrant(grant);

  if (roomConfig) {
    at.roomConfig = roomConfig;
  }

  return at.toJwt();
}
