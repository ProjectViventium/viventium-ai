// The page's one adapter to her settings (settings/service.py, through /api/settings).
// Everything the page shows comes from `show`; every change is one small `save`.
import type { Palette } from './palette';

export type Where = 'mac' | 'key' | 'plan';
export type PartId = 'listen' | 'talk' | 'mind' | 'manager' | 'hands';

export type Option = {
  companion?: boolean;
  id: string;
  provider: string;
  model: string;
  title?: string;
  detail?: string;
  mark: string;
  where: Where;
  words?: string[];
  speed?: 'fast' | 'ok' | 'slow';
  smart?: 'smart' | 'balanced' | 'simple';
  timed?: string;
  efforts?: string[];
  effort?: string;
  sample?: string;
  voices?: VoiceChoice[];
  voice?: string;
  backup_name?: string;
  alone?: boolean;
  pick?: boolean;
  instead?: string; // (a Worker) another model of that row's program: chosen in its place, never beside it
  more?: boolean; // (an earlier model its program still offers: under More choices until it is chosen)
  unlisted?: boolean; // (a Worker program's own row whose model it has replaced or dropped: for its cards, not the list)
  fast?: { name: string; on: boolean; price?: string }; // (a plan's model with faster replies, by its program's own word)
  said?: string; // (the one thing to say of it where it is chosen)
  decides?: boolean; // (a mind) it decides itself when work goes to a Worker; false: a quick check beside it does
  tried: boolean;
  cannot?: boolean; // (this Mac cannot run it: gray, and `words` says why)
  needs: string; // "" | "key:NAME" | "signin:NAME" | "model"
  needs_name?: string;
  connection?: 'key' | 'mind' | 'plan' | ''; // the exact credential route, even when available
  account?: string; // the account (System) that would make it ready
  install?: Install | null; // with needs "model": one click gets it
};

// Something not on this Mac yet, and how getting it is going (settings/install.py).
export type Install = {
  id: string;
  name: string;
  size_gb: number; // what is still to download (0: small)
  state: '' | 'running' | 'failed';
  percent: number;
  words: string;
  error: string;
};

export type Part = {
  name: string;
  region: string;
  hint: string;
  many: boolean;
  absent?: Partial<Record<Where, string>>; // why a group offers nothing for this part
  options: Option[];
};
export type One = { id: string; effort?: string };
export type VoiceChoice = {
  failed?: boolean;
  id: string;
  name: string;
  says?: string;
  character?: boolean;
  sample?: string;
  more?: boolean;
};
export type Many = { use: string[]; effort: Record<string, string> };
// One of a feeling's five levels: its word, what it says (main Viventium's words, or yours in their place: `original` is
// main's), and your own words added to it.
export type Level = {
  word: string;
  text: string;
  original: string;
  yours: string;
  inUse?: boolean;
};
export type Band = {
  id: string;
  name: string;
  low: string;
  high: string;
  color: string;
  word: string;
  now: number;
  rest: number;
  on: boolean;
  pace: number; // minutes to come halfway back to where it rests
  trail: { t: string; from: number; to: number }[];
  bounds: number[]; // where levels 1 to 4 begin (as shipped: 20, 40, 60, 80)
  levels: Level[]; // the five levels, lowest first
};
export type Nature = { id: string; name: string; sign: string; line?: string; rests: number[] };
export type Account = {
  advice?: string;
  declined?: 'mind' | 'plan';
  failed_at?: number;
  setupCheck?: {
    what: string;
    sentence: string;
    action: string;
    done: boolean;
    failed_at?: number;
  };
  companion?: boolean; // shortened for a paired phone
  id: string;
  name: string;
  product: string;
  mark: string;
  connect?: string;
  background?: boolean;
  // on: kept (the Keychain, or logged in); use: Light uses it (you can turn it off; nothing is logged out or deleted);
  // state: how it was last found when it is not answering ("limited", "sign_in", "down"), else ""
  // by: what found its fault, "voice" (her voice's own provider) or "" (a turn of her mind's)
  key: {
    advice?: string;
    name: string;
    on: boolean;
    use: boolean;
    state: string;
    by?: string;
    // only a key made in the browser, never pasted (OpenRouter). url: its page, while it waits for them there
    browser?: { url?: string; failed?: boolean };
    page?: string; // where a person makes the key they paste, linked beside the open field (OpenAI)
  };
  plan?: {
    id: string;
    name: string;
    on: boolean;
    installed: boolean;
    checking?: boolean; // its program has not answered yet whether it is signed in
    // only where its program cannot say whether it is signed in (Grok): whether her Workers need that sign-in and do not
    // have it (settings/service.own_sign_in_needed); there, on is never true
    needed?: boolean;
    use: boolean;
    state: string;
    install?: Install | null;
    signing_in?: boolean; // its own sign-in, started here, is under way (the page looks every two seconds meanwhile)
    plan_name?: string; // verified by the sign-in check
    job_plan_name?: string; // reported by the last native job, which may have used another sign-in
    line?: string; // how much is left, as its own Worker jobs last reported it, with its time; absent until then
    accounts: Added[]; // the other accounts you added for it (xPerfect's Connections), each its own sign-in
    email?: string; // the address this Mac's own sign-in is signed in with, where it can be told
    removed?: boolean; // this Mac's own sign-in removed from the page: not used, not shown; Add account offers it back
    order?: string[]; // their order of its sign-ins ("" this Mac's own, else an added account's id): the top one first
    stays?: string; // why this Mac's own cannot go, only while it is her Workers' last way to run
    brings?: string[]; // as an added account's
  };
  // The conscious mind on your subscription: a sign-in Viventium makes itself (in your browser, kept in its Keychain
  // item), apart from the Workers' own. setup: where to approve it and your one-time code, while one waits for you;
  // last: how the last one ended when it did not ("denied", "expired", "failed", "ended")
  mind?: {
    id: string;
    on: boolean;
    use: boolean;
    state: string;
    setup?: { url: string; code: string };
    last?: string;
    checking?: boolean; // the Keychain has not said yet (the page never waits on it; it shows what it last knew)
    account?: string;
    email?: string;
    name?: string; // whose it is, as its provider said at the sign-in (Grok)
    pending?: boolean;
    usage?: string;
    transport?: string;
    plan?: string;
    reset?: number;
    privacy?: string;
    registrations?: { account: string; email?: string; workspace?: string }[];
    reconnect?: string; // the registration Reconnect starts from: "" (a new one) once it was revoked or refused
  };
  // OpenAI's monthly API credit, only where one of your ChatGPT plans has it: that plan, and OpenAI's own page to claim it
  credit?: { plan: string; url: string };
};
export type Added = {
  advice?: string;
  id: string;
  label: string;
  status: string; // "ready" once its sign-in is done
  use: boolean;
  state: string;
  stays?: string; // why it cannot go, only while it is her Workers' last way to run
  setup?: { url: string; code: string; input: boolean; again?: boolean }; // again: its sign-in ended unfinished
  checking?: boolean; // a run marked it to sign in again: its own status check has not answered yet
  same?: string; // signed in as the same account as this one ("yours", or another you added): no backup
  plan_name?: string; // its plan, where its own Worker jobs reported one (Codex does; Claude does not)
  line?: string; // how much is left, as its jobs last reported it, with its time; absent until then
  email?: string; // the address it is signed in with, where it can be told
  brings?: string[]; // the connections of the account itself, once a job has asked its program; absent until then
};
export type MediaKind = 'photos' | 'videos';

export type Settings = {
  companion?: boolean;
  profile: string;
  profiles: {
    id: string;
    name: string;
    line: string;
    resources: { memory_gb: number; setup_gb: number; model_gb: number };
  }[];
  mix: boolean;
  voice_available?: boolean;
  choices: { listen: One; talk: One; mind: One; manager: One; hands: Many };
  parts: Record<PartId, Part>;
  ask: string;
  backup: string; // what answers when the chosen mind cannot, in order, as named ("" for nothing)
  backup_answers?: string; // the first of them that can answer now
  backup_now: string; // the backup answers for the mind right now, and why ("key", "limited", "sign_in", "refused", "down"); "" when not
  backup_of?: string; // the mind choice backup_now is about (never another, painted before the answer comes)
  backup_seen?: number; // when its account was last found so (epoch seconds)
  mind_chosen_at?: number;
  last_mind?: { provider?: string; model?: string; seen?: number };
  paused?: boolean; // the mind runs on your subscription, turned off or not signed in, with no backup: replies pause
  accounts: Account[];
  usage_status?: 'available' | 'partial' | 'unsupported' | 'unavailable';
  media: {
    parts: Record<MediaKind, { name: string; hint: string; options: Option[] }>;
    choices: Record<MediaKind, string>;
  };
  where: Record<Where, { name: string; facts: string[]; hint?: string }>;
  speed: Record<string, string>;
  smart: Record<string, string>;
  effort_names: Record<string, string>;
  workers_note: string;
  call_mode: string;
  call_modes: { id: string; name: string; hint: string }[];
  gif_replies?: boolean;
  palette: Palette;
  // Both views are built in. Only the enabled face loads its renderer.
  presence: {
    chosen: 'dots' | 'soulface';
    shown: 'dots' | 'soulface';
    face: string; // one for the Mac and its phones; '': not chosen yet
    art: string; // the name the Mac keeps your own picture under; '': none
    soulface: { here: boolean; can?: boolean; install?: Install | null; entry?: string | null };
  };
  channels: {
    // voice: the voice switch, a voice message gets a voice reply (off: text only; chat/telegram.py)
    telegram: {
      on: boolean;
      connected: boolean;
      bot: string;
      id: string;
      voice: boolean;
      approvals: boolean;
      paired: boolean;
      enrol?: boolean; // on a phone alone: it is to be paired once more on the Mac
    };
    web: { on: boolean; address: string; port: string };
    // calling from the phone on the same Wi-Fi: on or off, where the phone opens it, whether this Mac is on a network
    // a phone could reach it on, whether this Mac was renamed since it was turned on, whether it is on another network
    // than the one it was turned on in (the doors stay shut there), and the fingerprint of the certificate the phone
    // trusts, to check on the phone once
    phone: {
      on: boolean;
      page: string;
      network: boolean;
      moved: boolean;
      elsewhere?: boolean;
      fingerprint?: string;
      renewed?: boolean; // (Viventium's root made new: a paired phone needs it, once)
      home?: string; // (the address on this Wi-Fi: the home backup once calling from away is ready)
      // calling from away, through Tailscale (components/away.tsx): on or off, the one step left as Tailscale says it
      // is, and the address the phone opens once this Mac has its tailnet name
      away?: {
        on: boolean;
        step?:
          | 'app'
          | 'open'
          | 'sign_in'
          | 'connect'
          | 'wait'
          | 'magicdns'
          | 'opening'
          | 'phone'
          | 'ready';
        page?: string;
      };
    };
  };
  character: {
    on: boolean;
    nature: string;
    manner: string; // the personality whose way of speaking is kept, also after a resting point is moved by hand
    natures: Nature[];
    bands: Band[];
    inner: { text: string; at: string } | null;
    as_of: string;
    module: boolean;
    tune: boolean; // the engine keeps your thresholds and your words for a level (else they are as shipped)
  };
  // blocked: macOS is not letting it start by itself yet
  system: {
    login: boolean;
    menubar: boolean;
    update_count?: boolean;
    blocked: boolean;
    refused?: { id: string; asking: boolean }[]; // what macOS was told no to, and whether it asks again now
    update?: { version: string; reason: string };
  };
  // the files you sent, kept on this Mac (settings/files.py): newest first, each with the day it goes ("" past its days,
  // still in use by a job or your notes)
  files: {
    files: { id: string; name: string; size: string; came: string; goes: string }[];
    count: number;
    size: string;
    days: number;
  };
  applying: {
    state: 'idle' | 'waiting' | 'restarting' | 'failed';
    for?: string;
    mind?: boolean; // another model answers until then
    now?: boolean;
    why?: string;
  };
  installing: boolean; // something is being installed: the page keeps looking
};

export type Change = Partial<{
  account: {
    id: string;
    line: 'plan' | 'key' | 'account' | 'mind';
    use: boolean;
    account?: string;
  };
  add_account: { id: string };
  remove_account: { id: string; account: string }; // account "": this Mac's own sign-in (Viventium stops using it)
  add_back: { id: string }; // this Mac's own sign-in, removed before, used again
  retry_plan: string;
  accounts_order: { id: string; order: string[] };
  account_input: { account: string; value: string };
  account_signin: { id: string; account: string };
  profile: string;
  listen: One;
  talk: One & { voice?: string };
  mind: One;
  manager: One;
  hands: Many;
  had: string[]; // the Workers this page showed when they were pressed: one that has joined since is not an untick
  fast: { part: 'mind' | 'hands'; id: string; on: boolean }; // faster replies on that model's plan, where it has them
  media: { kind: MediaKind; id: string };
  telegram: boolean;
  telegram_voice: boolean;
  telegram_approvals: boolean;
  telegram_token: string;
  telegram_revoke: boolean;
  telegram_disconnect: boolean;
  gif_replies: boolean;
  palette: Palette;
  feelings: boolean;
  nature: string;
  band: { id: string; rest?: number; on?: boolean; now?: number; pace?: number };
  words: { band: string; level: number; text: string };
  bounds: { band: string; at: number[] };
  says: { band: string; level: number; text: string };
  reset_feelings: boolean;
  call_mode: string;
  presence: 'dots' | 'soulface';
  face: string;
  art: string; // your own picture, as the page drew it (lib/soul-art.ts); '': taken away
  older: true; // (that picture is from before the Mac kept one: it never replaces one it has)
  workers_note: string;
  login: boolean;
  menubar: boolean;
  update_count: boolean;
  key: { name: string; value: string };
  sign_in: string;
  chatgpt: {
    action: 'connect' | 'again' | 'cancel' | 'disconnect'; // again: its page was closed or lost, and opens anew
    account?: string;
  };
  grok: { action: 'disconnect' }; // her chat's own Grok sign-in ended from its row's Remove
  sign_in_for: string; // the voice or hearing row it was pressed in: chosen once it is there (OpenRouter)
  sign_in_cancel: string; // a sign-in of Viventium's own that waits: ended, nothing kept from it
  show: string; // 'privacy': where macOS lists what may read your folders
  allow: string; // a folder or the calendar macOS was told no to: it asks again
  remove_file: string; // one file you sent, by its day and name
  phone: boolean; // calling from the phone on the same Wi-Fi, on or off
  forget_phones: boolean; // every paired phone unpaired
  away: boolean; // calling from away, through Tailscale, on or off
  away_step: 'get' | 'open'; // Tailscale's page in the App Store, or the Tailscale app, opened again
  install: string;
}>;

export type Saved = {
  ok: boolean;
  why?: string;
  state?: Settings;
  telegram_approval_link?: string;
};

// The Worker row that stands for this one's program (Option.instead).
export const program = (settings: Settings, id: string) =>
  settings.parts.hands.options.find((o) => o.id === id)?.instead ?? id;

// The settings, and how long ago they were looked at (ms). The server answers at once from its last look while nothing
// it read has changed; fresh: a new look, waited for (app/api/settings/route.ts).
export async function look(
  fresh = false,
  phone = false
): Promise<{ settings: Settings; age: number; changed: boolean }> {
  // (?now=1: its last look at once even after a change, told so; this page then asks afresh at once)
  const reply = await fetch(
    (phone ? '/api/token/settings' : '/api/settings') + (fresh ? '?fresh=1' : '?now=1'),
    { cache: 'no-store' }
  );
  if (!reply.ok) throw new Error('The settings could not be read.', { cause: unpaired(reply) });
  return {
    settings: await reply.json(),
    age: Number(reply.headers.get('x-settings-age') ?? 0),
    changed: reply.headers.get('x-settings-changed') === '1', // (shown at once; a newer look is under way)
  };
}

/** Told by the Mac's own settings, in their form: this phone is not one of its own any more. Its door refuses a network it
 * does not know with plain words (call/phone.py _refuse), and that is over once the phone is back. */
export const unpaired = (reply: Response) =>
  reply.status === 403 && !!reply.headers.get('content-type')?.includes('json');

export async function show(fresh = false, phone = false): Promise<Settings> {
  return (await look(fresh, phone)).settings;
}

// A page of its own (Memory, Scheduling, ...): read, or one change of it. Each has its route on the Mac; a paired phone
// asks for all of them by its one (app/api/token/settings), which says no to what stays on the Mac.
export const pageAt = (page: string, phone: boolean) =>
  phone
    ? `/api/token/settings?page=${page}`
    : page === 'brain'
      ? '/api/brain'
      : `/api/settings/${page}`;
export const askPage = (page: string, phone: boolean, change?: unknown): Promise<Response> =>
  fetch(pageAt(page, phone), {
    cache: 'no-store',
    ...(change !== undefined && {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(phone ? { change } : change),
    }),
  });

export async function save(change: Change, phone = false): Promise<Saved> {
  try {
    const reply = await fetch(phone ? '/api/token/settings' : '/api/settings', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(phone ? { change } : change),
    });
    if (!reply.ok) return { ok: false, why: 'That could not be saved.' };
    return await reply.json();
  } catch {
    return { ok: false, why: 'That could not be saved.' };
  }
}
