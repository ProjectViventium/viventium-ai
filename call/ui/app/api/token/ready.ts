import { RoomServiceClient } from 'livekit-server-sdk';
import { createHash } from 'node:crypto';
import { promises as fs } from 'node:fs';
import path from 'node:path';
import { dataPath } from '../../../lib/paths';
import { STATE, writePrivate } from './private';

// Can she take a call this second? A room only gets her if she was registered with LiveKit before it opened,
// and right after a start or a settings change she needs a few seconds. Her agent answers "OK" on its own
// health page once LiveKit knows her (call/agent.py); a settings change that is restarting her says so in
// logs/settings-pending.json (settings/runtime.py).

const cwd = process.cwd();
const ROOT =
  process.env.VX_ROOT ??
  (cwd.endsWith(path.join('call', 'ui')) ? path.resolve(cwd, '..', '..') : cwd);
const LOGS = dataPath('logs', process.env.VX_SETTINGS_ROOT ?? ROOT);
const LIVE = path.join(STATE, 'core', 'call-live');
// (and the page's own mark among those who hold it, so a room that ends meanwhile leaves it: core/state.py)
const HOLDS = path.join(STATE, 'core', 'call-live.d', 'page');
const HEALTH = `http://127.0.0.1:${process.env.AGENT_PORT ?? '8870'}/`;

// Local speech starts independently of typing. Never expose process IDs to a client or
// accept a previous launch's ready record while its replacement is loading.
export async function hearing(): Promise<'preparing' | 'ready' | 'failed' | undefined> {
  try {
    // (this Mac's own only stands behind a connected plan's, which hears them already: nobody waits for it, vx up)
    const mark = await fs.readFile(path.join(LOGS, '.local-hearing'), 'utf8');
    if (mark.trim() === 'behind') return undefined;
  } catch (err) {
    return (err as NodeJS.ErrnoException).code === 'ENOENT' ? undefined : 'preparing';
  }
  try {
    const [owner, record] = await Promise.all([
      fs.readFile(path.join(LOGS, 'stt.pid'), 'utf8'),
      fs.readFile(path.join(STATE, 'downloads', 'hearing.json'), 'utf8'),
    ]);
    const service = JSON.parse(record);
    if (
      !Number.isSafeInteger(service.owner) ||
      service.owner < 2 ||
      String(service.owner) !== owner.trim()
    )
      return 'preparing';
    if (service.status === 'failed') return 'failed';
    if (service.status !== 'ready' || !Number.isSafeInteger(service.pid) || service.pid < 2)
      return 'preparing';
    process.kill(service.owner, 0);
    process.kill(service.pid, 0);
    return 'ready';
  } catch {
    return 'preparing';
  }
}

/** Why her ears' files could not come at the last try, in vx's one word (download_failed); '' while they are on their way. */
export async function heldUp(): Promise<string> {
  const said = await fs.readFile(path.join(LOGS, 'blocked-whisper'), 'utf8').catch(() => '');
  return said.trim().split(' ')[0];
}

async function restarting(): Promise<boolean> {
  try {
    const pending = JSON.parse(await fs.readFile(path.join(LOGS, 'settings-pending.json'), 'utf8'));
    if (pending?.state !== 'restarting') return false;
    const pid = Number(await fs.readFile(path.join(LOGS, 'settings-apply.pid'), 'utf8'));
    if (!Number.isInteger(pid) || pid <= 0) return false;
    process.kill(pid, 0);
    return true;
  } catch {
    return false;
  }
}

// The Mac app's first setup is not over (tools/menubar/main.swift recordFirstConversation): her page may stand already, but her
// very first hello is for a conversation that opens after it (core/live.py first_conversation). One opened before gets none.
export async function settingUp(): Promise<boolean> {
  const size = (file: string) =>
    fs.stat(file).then(
      (at) => at.size,
      () => -1
    );
  const [begun, over, said] = await Promise.all([
    size(path.join(LOGS, '.first-conversation-pending')),
    size(path.join(LOGS, '.first-ready')),
    size(path.join(STATE, 'core', 'conversation.jsonl')),
  ]);
  return begun > 0 && over < 0 && said <= 0;
}

export async function ready(): Promise<boolean> {
  if ((await restarting()) || (await settingUp())) return false;
  try {
    return (await fetch(HEALTH, { cache: 'no-store', signal: AbortSignal.timeout(1500) })).ok;
  } catch {
    return false;
  }
}

// Whether she has every conversation she takes at once open already: her agent's own load on LiveKit's worker page
// (/worker, beside its health page) is at FULL_LOAD, which is call/agent.py FULL (tests/call_page_test.py holds them
// equal). Every open page holds one conversation, typed or not, and a room opened then never gets her: LiveKit gives a
// room its agent once, when it opens. Unknown (an agent without that page, or not answering): not full, so the page
// tries, and a room she did not join is left and asked again (components/app/app.tsx).
const FULL_LOAD = 0.65;

export async function full(): Promise<boolean> {
  try {
    const worker = await (
      await fetch(`${HEALTH}worker`, { cache: 'no-store', signal: AbortSignal.timeout(1500) })
    ).json();
    return Number(worker?.worker_load) >= FULL_LOAD;
  } catch {
    return false;
  }
}

const AGENT = 4; // (ParticipantInfo.Kind AGENT in LiveKit's protocol)
export const rooms = () =>
  new RoomServiceClient(
    process.env.LIVEKIT_URL!,
    process.env.LIVEKIT_API_KEY,
    process.env.LIVEKIT_API_SECRET,
    { failover: false, requestTimeout: 5 }
  );

const ROOMS = path.join(STATE, 'core', 'conversations'); // (core/live.py: her rooms' own status)
const since = async (name: string) =>
  Date.now() - (await fs.stat(path.join(ROOMS, name)).catch(() => ({ mtimeMs: 0 }))).mtimeMs;

const markOf = (room: string) => createHash('sha256').update(room).digest('hex').slice(0, 16);

/** Whether that room is hers: her agent waits in it for a return (route.ts KEPT), or is on her way to it. */
export async function hers(room: string): Promise<boolean> {
  if ((await since(`${markOf(room)}.coming`)) < 210_000) return true;
  return (await rooms().listParticipants(room)).some((one) => one.kind === AGENT);
}

/** Her conversations with somebody in them now, by LiveKit's own list: one that could be closed. Hers that is only starting, or
 * ending, or waits for a phone to come back, is none. */
async function open(): Promise<string[]> {
  const names = (await fs.readdir(ROOMS).catch(() => [] as string[])).filter((name) =>
    name.endsWith('.json')
  );
  const found = await Promise.all(
    names.map(async (name) => {
      try {
        const { room } = JSON.parse(await fs.readFile(path.join(ROOMS, name), 'utf8'));
        const there = await rooms().listParticipants(room);
        return there.some((one) => one.kind !== AGENT) ? name : '';
      } catch {
        return (await since(name)) < 60_000 ? name : ''; // (not known: as her own status says)
      }
    })
  );
  return found.filter(Boolean);
}

/** The places of rooms their page has left, given back at once: one she is only on her way to (closed, or loaded again, while
 * she was starting: her worker ends it, call/agent.py look_after_starts), and one whose goodbye she has not heard yet (LiveKit
 * tells her up to 3 s later; she writes it open again if somebody is there after all). How many. */
async function free(stay: string[]): Promise<number> {
  const names = await fs.readdir(ROOMS);
  const coming = names.filter((name) => name.endsWith('.coming'));
  const left = names.filter((name) => name.endsWith('.json') && !stay.includes(name));
  if (coming.length) {
    const waited = new Set<string>();
    for (const { name: room } of await rooms().listRooms()) {
      const mark = markOf(room);
      if (!coming.includes(`${mark}.coming`)) continue;
      if ((await rooms().listParticipants(room)).length) waited.add(`${mark}.coming`);
      else await rooms().deleteRoom(room);
    }
    left.push(...coming.filter((name) => !waited.has(name)));
  }
  for (const name of left) {
    const apart = path.join(ROOMS, `${path.parse(name).name}.apart`);
    await fs
      .rename(path.join(ROOMS, name), apart)
      .then(() => fs.utimes(apart, new Date(), new Date())) // (since now: core/live.py left_alone)
      .catch(() => undefined); // (she did it herself meanwhile)
  }
  return left.length;
}

let gave = 0; // (when a place was last given back: her worker counts it within half a second)

/** Whether a conversation can open now, in a moment, or only once one that is open is closed. */
async function place(): Promise<'free' | 'soon' | 'taken'> {
  if (!(await full())) return 'free';
  const stay = await open();
  if (await free(stay).catch(() => 0)) gave = Date.now();
  return stay.length && Date.now() - gave > 1500 ? 'taken' : 'soon';
}

/** Every conversation she takes at once is open, and one of them can be closed. */
export const taken = async () => (await place()) === 'taken';

// A call is starting: the same mark her agent keeps while a call is on (core/state.py), so a settings change
// waits for the call instead of restarting her under it. Then one more look, in case a restart began just before.
// Only the user can access this mark. It is never written through a link (private.ts). The click never waits for the check that
// allows it (refused while that is not in): refused, the call still starts, and the page's log says why.
// With every conversation she takes at once open, nothing is marked ('full'): looked at right before each mark, so a
// page that cannot get her never holds a restart back. (The page also stops asking after a few joins that failed:
// components/app/app.tsx.)
export async function claim(seconds: number): Promise<boolean | 'full'> {
  const until = Date.now() + seconds * 1000;
  for (;;) {
    const now = await place();
    if (now === 'taken') return 'full';
    if (now === 'free' && (await ready())) {
      // Its own mark among those who hold call-live first, then the shared one (core/state.py release_call: a room
      // ending meanwhile, which looks under its lock, then sees this one before the shared mark can be lost).
      for (const mark of [HOLDS, LIVE])
        await writePrivate(mark, '', { wait: false }).catch((error) =>
          console.error(`call mark not written: ${error}`)
        );
      if (!(await restarting())) return true;
    }
    if (Date.now() > until) return false;
    await new Promise((done) => setTimeout(done, now === 'free' ? 400 : 150));
  }
}
