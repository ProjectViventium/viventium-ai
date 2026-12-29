import { execFile } from 'node:child_process';
import { timingSafeEqual } from 'node:crypto';
import { accessSync, constants, mkdirSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { dataPath } from '../../../lib/paths';

// What every route of this page shares: who may call it, and how it asks the settings package (the one owner of
// what a choice means). A route only carries JSON.

const cwd = process.cwd();
export const ROOT =
  process.env.VX_ROOT ??
  (cwd.endsWith(path.join('call', 'ui')) ? path.resolve(cwd, '..', '..') : cwd);

const LOOPBACK = new Set(['localhost', '127.0.0.1', '[::1]']);
const SAFE = new Set(['GET', 'HEAD']); // (every other method changes something)

const bare = (url: URL) =>
  !url.username && !url.password && url.pathname === '/' && !url.search && !url.hash;

// Only a page served for this computer by ./vx (LOCAL_ONLY=1, the bench too), or a developer's own server.
const served = () => process.env.LOCAL_ONLY === '1' || process.env.NODE_ENV === 'development';

// Asked the way the browser asks from that origin: its fetch metadata says same-origin (or a typed address), its
// Origin, when sent, is that origin, and a change names that origin and comes in a form a browser sends another site
// only after asking first (JSON for a POST: a form or plain text could be posted from anywhere).
function sameOrigin(req: Request, origin: string, writing: boolean): boolean {
  const site = req.headers.get('sec-fetch-site');
  if (site && site !== 'same-origin' && site !== 'none') return false;
  const sent = req.headers.get('origin');
  if (sent && sent !== origin) return false;
  if (writing || !SAFE.has(req.method)) {
    if (!sent) return false;
    const type = (req.headers.get('content-type') ?? '').toLowerCase();
    if (req.method === 'POST' && !type.startsWith('application/json')) return false;
  }
  return true;
}

// The phone's page door (call/phone.py) carries a request from the local network only with this mark, set to the pass of the
// door's own start (in private state, read on every request to detect a restart at once).
// A request with the mark came from the network, whatever its Host says: never this computer.
const DOOR = 'x-viventium-door';
const PASS = path.join(dataPath('state', ROOT), 'core', 'phone', 'door-pass');
function throughDoor(req: Request): boolean {
  const said = req.headers.get(DOOR);
  let pass = '';
  try {
    pass = readFileSync(PASS, 'utf8').trim();
  } catch {
    return false; // (no door has started: nothing came through one)
  }
  const [a, b] = [Buffer.from(said ?? ''), Buffer.from(pass)];
  return pass.length >= 32 && a.length === b.length && timingSafeEqual(a, b);
}

// The page on this computer: http, a loopback name and the port this server itself listens on (Next sets PORT when it
// starts: 3400 for the installed app, 3500 for the bench, a test's own; 3400, vx's own, when nothing says), and not through the
// phone's door. Her settings, what her brain did and the call from this Mac answer only this. Another site open in the
// browser, a name pointed at this computer (DNS rebinding), another page or port of this computer, anything from the
// network (a Host naming this computer sent through the door too): refused.
export function allowed(req: Request, writing: boolean): boolean {
  if (!served() || req.headers.has(DOOR)) return false;
  let url: URL;
  try {
    url = new URL(`http://${req.headers.get('host') ?? ''}`);
  } catch {
    return false;
  }
  if (!bare(url) || !LOOPBACK.has(url.hostname) || url.port !== (process.env.PORT || '3400'))
    return false;
  return sameOrigin(req, url.origin, writing);
}

// The phone on the same Wi-Fi, when calling from it is on: exactly one https address on the local network
// (VX_LAN_ORIGIN, e.g. https://my-mac.local:3443; read at every request). Anything else in it, or nothing: off.
export function lanOrigin(): URL | null {
  const value = process.env.VX_LAN_ORIGIN?.trim();
  if (!value) return null;
  try {
    const url = new URL(value);
    return url.protocol === 'https:' && bare(url) && !LOOPBACK.has(url.hostname) ? url : null;
  } catch {
    return null;
  }
}

// Where the phone reaches LiveKit from that address (VX_LAN_LIVEKIT_URL, wss on the local network), or null.
function lanLiveKit(): string | null {
  try {
    const url = new URL(process.env.VX_LAN_LIVEKIT_URL ?? '');
    if (url.protocol !== 'wss:' || url.username || url.password) return null;
    return url.href.endsWith('/') ? url.href.slice(0, -1) : url.href;
  } catch {
    return null;
  }
}

// Calling from away, through Tailscale (call/tailnet.py): while its switch is on (state/core/phone/away, under calling
// from the phone), the phone's second address is this Mac's tailnet name its doors opened under (tailnet-name beside
// it), on the same two door ports. Read at every request: the switch off, that address is refused from the next one.
const PHONE_STATE = path.join(dataPath('state', ROOT), 'core', 'phone');
const TAILNET_NAME =
  /^(?=.{1,253}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$/;
function awayName(): string | null {
  try {
    readFileSync(path.join(PHONE_STATE, 'away'));
    const name = readFileSync(path.join(PHONE_STATE, 'tailnet-name'), 'utf8').trim().toLowerCase();
    return TAILNET_NAME.test(name) && !name.endsWith('.local') ? name : null;
  } catch {
    return null; // (off, or no tailnet name yet)
  }
}

// The phone's addresses now, each with its LiveKit: the one on the local network (VX_LAN_ORIGIN), and, while calling from
// away is on, the tailnet one (away). None while calling from the phone is off.
export type PhoneAddress = { origin: URL; livekit: string | null; away: boolean };
export function phoneAddresses(): PhoneAddress[] {
  const lan = lanOrigin();
  if (!lan) return [];
  const livekit = lanLiveKit();
  const found: PhoneAddress[] = [{ origin: lan, livekit, away: false }];
  const name = awayName();
  if (name && name !== lan.hostname) {
    const origin = new URL(lan.href);
    origin.hostname = name;
    let far: string | null = null;
    if (livekit) {
      const url = new URL(livekit);
      url.hostname = name;
      far = url.href.endsWith('/') ? url.href.slice(0, -1) : url.href;
    }
    found.push({ origin, livekit: far, away: true });
  }
  return found;
}

// Which of those addresses this request names (its Host), or null: each door carries only its own (call/phone.py).
export function arrivedAt(req: Request): PhoneAddress | null {
  const host = (req.headers.get('host') ?? '').toLowerCase();
  return phoneAddresses().find((at) => at.origin.host === host) ?? null;
}

// A request from one of those addresses, carried by the phone's door (its pass), asked the way the phone's browser
// asks from that address. Only the call's own routes take it, and only from a phone paired there
// (app/api/token/pairing.ts); everything else stays on this computer. (The page itself listens on this computer only:
// the doors are the one way in from the local network and the tailnet.)
export function fromPhone(req: Request, writing: boolean): boolean {
  const at = arrivedAt(req);
  if (!served() || !at) return false;
  return throughDoor(req) && sameOrigin(req, at.origin.origin, writing);
}

// Calling from away is on, so the tailnet address is the phone's own: a request at the address on the local network came by
// the home backup, and the call page says so (fallbacks are named when they take over).
export function onBackup(req: Request): boolean {
  const at = arrivedAt(req);
  return !!at && !at.away && phoneAddresses().some((other) => other.away);
}

// What her Python is run in for a read. A release's compiled files are kept in its own folder beside the app, which goes with
// it (core/updates.py prune), never inside it. A change starts other work of hers from these surroundings: they stay as they are.
export function surroundings(input: string): NodeJS.ProcessEnv {
  if (input) return process.env;
  try {
    const release = readFileSync(path.join(ROOT, '.vx-release'), 'utf8').match(/^\S+/)![0];
    const kept = path.join(`${ROOT}-envs`, release, 'compiled');
    mkdirSync(kept, { recursive: true });
    accessSync(kept, constants.W_OK);
    return { ...process.env, PYTHONDONTWRITEBYTECODE: '', PYTHONPYCACHEPREFIX: kept };
  } catch {
    /* (a development copy, or a place that cannot be written: there Python would compile everything anew each time) */
  }
  return process.env;
}

export function settings(args: string[], input = ''): Promise<unknown> {
  return new Promise((resolve, reject) => {
    const child = execFile(
      path.join(ROOT, '.venv', 'bin', 'python'),
      ['-m', 'settings', ...args],
      { cwd: ROOT, env: surroundings(input), timeout: 240_000, maxBuffer: 2_000_000 },
      (error, stdout) => {
        // execFile errors can include the child's private output.
        if (error && args[0] === 'suggestions')
          return reject(new Error('suggestions did not answer'));
        try {
          resolve(JSON.parse(stdout));
        } catch {
          reject(error ?? new Error('settings did not answer'));
        }
      }
    );
    child.stdin?.end(input);
  });
}

export const headers = { 'Cache-Control': 'no-store' };

// The person's own picture for her face, under the name the settings say (settings/art.py): the Mac's own page and a paired
// phone draw it.
export function picture(name: string | null): Response {
  try {
    if (!/^[0-9a-f]{32}$/.test(name ?? '')) throw new Error();
    const file = path.join(dataPath('state', ROOT), 'soul-art', `${name}.png`);
    return new Response(new Uint8Array(readFileSync(file)), {
      headers: { ...headers, 'Content-Type': 'image/png', 'X-Content-Type-Options': 'nosniff' },
    });
  } catch {
    return new Response(null, { status: 404, headers });
  }
}
