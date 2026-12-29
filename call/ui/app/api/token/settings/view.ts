import { savedArt } from '../../../../lib/soul/art-format.js';
import type { Account, One, Option, Settings } from '../../../settings/lib/api';
import { reason } from './reason.js';

// The settings owner validates every catalog id and its availability. Accept one
// typed edit. Never forward extra operations: a sign-in, a key, an install, a removal, what macOS asks.
const object = (x: unknown): x is Record<string, unknown> =>
  !!x && typeof x === 'object' && !Array.isArray(x);
const id = (x: unknown): x is string => typeof x === 'string' && x.length > 0 && x.length <= 128;
const whole = (x: unknown, from: number, to: number) =>
  Number.isInteger(x) && (x as number) >= from && (x as number) <= to;
const keys = (x: Record<string, unknown>, ...names: string[]) =>
  Object.keys(x).every((k) => names.includes(k));
export function permitted(change: unknown): boolean {
  if (!object(change)) return false;
  // (the Workers the page showed go with the list pressed there, and with nothing else)
  const { had, ...asked } = change;
  if ('had' in change && !('hands' in asked && Array.isArray(had) && had.every(id))) return false;
  if (Object.keys(asked).length !== 1) return false;
  const [[kind, x]] = Object.entries(asked);
  switch (kind) {
    case 'profile':
    case 'nature':
      return id(x);
    case 'gif_replies':
    case 'feelings':
    case 'telegram':
    case 'telegram_voice':
      return typeof x === 'boolean';
    case 'reset_feelings':
      return x === true;
    case 'workers_note':
      return typeof x === 'string' && x.length <= 600;
    // (one line of an account used or not: nothing is signed out by it; and which of its sign-ins comes first)
    case 'account':
      return (
        object(x) &&
        keys(x, 'id', 'line', 'use', ...(x.line === 'account' ? ['account'] : [])) &&
        id(x.id) &&
        typeof x.use === 'boolean' &&
        (x.line === 'account'
          ? id(x.account)
          : typeof x.line === 'string' && ['plan', 'mind', 'key'].includes(x.line))
      );
    case 'accounts_order':
      return (
        object(x) &&
        keys(x, 'id', 'order') &&
        id(x.id) &&
        Array.isArray(x.order) &&
        x.order.length <= 32 &&
        x.order.every((one) => one === '' || id(one))
      );
    // (faster replies of a model, beside its price)
    case 'fast':
      return (
        object(x) &&
        keys(x, 'part', 'id', 'on') &&
        (x.part === 'mind' || x.part === 'hands') &&
        id(x.id) &&
        typeof x.on === 'boolean'
      );
    // (one level of one feeling, in your own words or what it says; and where the levels begin)
    case 'words':
    case 'says':
      return (
        object(x) &&
        keys(x, 'band', 'level', 'text') &&
        id(x.band) &&
        whole(x.level, 0, 4) &&
        typeof x.text === 'string' &&
        x.text.length <= (kind === 'words' ? 600 : 1200)
      );
    case 'bounds':
      return (
        object(x) &&
        keys(x, 'band', 'at') &&
        id(x.band) &&
        Array.isArray(x.at) &&
        x.at.length === 4 &&
        x.at.every((n) => whole(n, 0, 100))
      );
    case 'call_mode':
      return x === 'talk' || x === 'wing' || x === 'listen';
    case 'palette':
      return x === 'sand' || x === 'mono' || x === 'ginger';
    case 'presence':
      return x === 'dots' || x === 'soulface';
    case 'face':
      return id(x);
    case 'art':
      return x === '' || (typeof x === 'string' && !!savedArt(x));
    case 'talk':
      return (
        object(x) &&
        keys(x, 'id', 'effort', 'voice') &&
        id(x.id) &&
        (!('effort' in x) || id(x.effort)) &&
        (!('voice' in x) || id(x.voice))
      );
    case 'listen':
    case 'mind':
    case 'manager':
      return object(x) && keys(x, 'id', 'effort') && id(x.id) && (!('effort' in x) || id(x.effort));
    case 'hands':
      return (
        object(x) &&
        keys(x, 'use', 'effort') &&
        Array.isArray(x.use) &&
        x.use.length > 0 &&
        x.use.every(id) &&
        object(x.effort) &&
        Object.entries(x.effort).every(([k, v]) => id(k) && id(v))
      );
    case 'media':
      return (
        object(x) &&
        keys(x, 'kind', 'id') &&
        (x.kind === 'photos' || x.kind === 'videos') &&
        id(x.id)
      );
    case 'band':
      return (
        object(x) &&
        id(x.id) &&
        Object.keys(x).length > 1 &&
        Object.entries(x).every(([key, value]) => {
          if (key === 'id') return true;
          if (key === 'on') return typeof value === 'boolean';
          if (key === 'pace') return whole(value, 5, 10080); // (minutes)
          return (key === 'rest' || key === 'now') && whole(value, 0, 100);
        })
      );
    default:
      return false;
  }
}

function pick<T extends object, K extends keyof T>(row: T, ...names: K[]): Pick<T, K> {
  return Object.fromEntries(names.map((name) => [name, row[name]])) as Pick<T, K>;
}
// Only the recordings bundled with the page. The Mac makes other voices on demand.
export const sample = (name: unknown) =>
  typeof name === 'string' && /^(?:alloy|chatterbox|eve|phonon(?:-[\w-]{16})?)$/.test(name)
    ? name
    : undefined;

const option = (o: Option) => ({
  ...pick(
    o,
    'id',
    'provider',
    'model',
    'title',
    'detail',
    'mark',
    'where',
    'words',
    'cannot',
    'speed',
    'smart',
    'timed',
    'efforts',
    'effort',
    'backup_name',
    'alone',
    'pick',
    'instead',
    'more',
    'unlisted',
    'said',
    'decides',
    'tried',
    'needs',
    'needs_name',
    'connection',
    'account'
  ),
  ...(o.fast && { fast: pick(o.fast, 'name', 'on', 'price') }),
  sample: sample(o.sample),
  ...(o.voices && {
    voice: o.voice,
    voices: o.voices.map((v) => ({
      ...pick(v, 'id', 'name', 'says', 'more', 'failed'),
      sample: sample(v.sample),
    })),
  }),
  companion: true,
});
const one = (o: One) => pick(o, 'id', 'effort');
// (how each sign-in is and how much is left of it; never whose it is, a link to sign in, or a code)
const account = (a: Account) => ({
  companion: true,
  ...pick(a, 'id', 'name', 'product', 'mark'),
  key: { ...pick(a.key, 'on', 'use', 'state', 'by'), ...(a.key.browser && { browser: {} }) },
  ...(a.mind && {
    mind: {
      ...pick(a.mind, 'id', 'on', 'use', 'state', 'checking', 'last', 'plan', 'transport', 'reset'),
      pending: !!(a.mind.pending || a.mind.setup),
    },
  }),
  ...(a.plan && {
    plan: {
      ...pick(
        a.plan,
        'id',
        'on',
        'use',
        'state',
        'installed',
        'checking',
        'needed',
        'signing_in',
        'removed',
        'order',
        'stays',
        'plan_name',
        'job_plan_name',
        'line'
      ),
      accounts: a.plan.accounts.map((x) => ({
        ...pick(
          x,
          'id',
          'label',
          'status',
          'use',
          'state',
          'checking',
          'same',
          'stays',
          'plan_name',
          'line'
        ),
        ...(x.setup?.again && { setup: { url: '', code: '', input: false, again: true } }),
      })),
    },
  }),
});

// What a phone's conversation follows (settings/service.py presence).
const palette = (x: unknown) => (x === 'mono' || x === 'ginger' ? x : 'sand');
export const soul = (saved: {
  presence?: unknown;
  face?: unknown;
  art?: unknown;
  palette?: unknown;
}) => ({
  palette: palette(saved.palette),
  shown: saved.presence === 'dots' ? 'dots' : 'soulface',
  face: typeof saved.face === 'string' ? saved.face : '',
  art: typeof saved.art === 'string' ? saved.art : '',
});

// Project both reads and save replies here. Whose an account is, setup links and codes,
// file paths, runtime notices and watch lists stay on the Mac.
export function companion(s: Settings) {
  const c = s.character,
    ch = s.choices;
  return {
    companion: true,
    ...pick(
      s,
      'profile',
      'mix',
      'voice_available',
      'backup',
      'backup_now',
      'backup_of',
      'backup_answers',
      'backup_seen',
      'paused',
      'ask',
      'workers_note',
      'call_mode',
      'installing',
      'where',
      'speed',
      'smart',
      'effort_names'
    ),
    ...(s.last_mind && { last_mind: pick(s.last_mind, 'provider', 'model') }),
    profiles: s.profiles.map((p) => pick(p, 'id', 'name', 'line')),
    choices: {
      listen: one(ch.listen),
      talk: one(ch.talk),
      mind: one(ch.mind),
      manager: one(ch.manager),
      hands: pick(ch.hands, 'use', 'effort'),
    },
    parts: Object.fromEntries(
      Object.entries(s.parts).map(([k, p]) => [
        k,
        { ...pick(p, 'name', 'region', 'many', 'absent', 'hint'), options: p.options.map(option) },
      ])
    ),
    media: {
      choices: pick(s.media.choices, 'photos', 'videos'),
      parts: Object.fromEntries(
        Object.entries(s.media.parts).map(([k, p]) => [
          k,
          { ...pick(p, 'name', 'hint'), options: p.options.map(option) },
        ])
      ),
    },
    accounts: s.accounts.map(account),
    call_modes: s.call_modes.map((m) => pick(m, 'id', 'name', 'hint')),
    character: {
      ...pick(c, 'on', 'nature', 'manner', 'inner', 'module', 'tune', 'as_of'),
      natures: c.natures.map((n) => pick(n, 'id', 'name', 'sign', 'line', 'rests')),
      bands: c.bands.map((b) => ({
        ...pick(
          b,
          'id',
          'name',
          'low',
          'high',
          'color',
          'word',
          'now',
          'rest',
          'on',
          'pace',
          'bounds'
        ),
        trail: b.trail.map((t) => pick(t, 't', 'from', 'to')),
        levels: b.levels.map((l) => pick(l, 'word', 'text', 'original', 'yours', 'inUse')),
      })),
    },
    gif_replies: s.gif_replies === true,
    palette: palette(s.palette),
    presence: {
      ...pick(s.presence, 'shown', 'chosen', 'face', 'art'),
      soulface: pick(s.presence.soulface, 'can', 'here'),
    },
    channels: {
      phone: pick(s.channels.phone, 'on'),
      web: pick(s.channels.web, 'on'),
      telegram: {
        ...pick(s.channels.telegram, 'on', 'connected', 'bot', 'paired', 'voice'),
        // (known from a first contact, and to be paired once on the Mac: the bot's own number stays there)
        enrol:
          !!s.channels.telegram.id && s.channels.telegram.paired && !s.channels.telegram.approvals,
      },
    },
    system: pick(s.system, 'login', 'menubar'),
    applying: {
      ...pick(s.applying, 'state', 'for', 'mind', 'now'),
      ...(s.applying.why && { why: reason(s.applying.why) }),
    },
  };
}

// Why this Mac did not take a change from a phone: what its own page says of it.
export const refused = (why?: unknown) =>
  why ? reason(String(why)) : 'Couldn’t save this choice. Check availability on your Mac.';
