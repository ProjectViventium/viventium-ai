import { savedArt } from '../../../../lib/soul/art-format.js';
import type { One, Option, Settings } from '../../../settings/lib/api';

// The settings owner validates every catalog id and its availability. Accept one
// typed edit. Never forward extra operations (including setup or account actions).
const object = (x: unknown): x is Record<string, unknown> =>
  !!x && typeof x === 'object' && !Array.isArray(x);
const id = (x: unknown): x is string => typeof x === 'string' && x.length > 0 && x.length <= 128;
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
    case 'feelings':
      return typeof x === 'boolean';
    case 'call_mode':
      return x === 'talk' || x === 'wing' || x === 'listen';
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
          return (
            (key === 'rest' || key === 'now') &&
            typeof value === 'number' &&
            Number.isInteger(value) &&
            value >= 0 &&
            value <= 100
          );
        })
      );
    default:
      return false;
  }
}

function pick<T extends object, K extends keyof T>(row: T, ...names: K[]): Pick<T, K> {
  return Object.fromEntries(names.map((name) => [name, row[name]])) as Pick<T, K>;
}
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
  ...(o.voices && {
    voice: o.voice,
    voices: o.voices.map((v) => pick(v, 'id', 'name', 'says', 'more')),
  }),
  companion: true,
});
const one = (o: One) => pick(o, 'id', 'effort');
const state = (r?: { on?: boolean; use?: boolean; state?: string }) =>
  r && pick(r, 'on', 'use', 'state');

// What a phone's conversation follows (settings/service.py presence).
export const soul = (saved: { presence?: unknown; face?: unknown; art?: unknown }) => ({
  shown: saved.presence === 'dots' ? 'dots' : 'soulface',
  face: typeof saved.face === 'string' ? saved.face : '',
  art: typeof saved.art === 'string' ? saved.art : '',
});

// Project both reads and save replies here. Desktop-only identities, setup links,
// memories, custom text, file paths, runtime notices and watch lists stay on Mac.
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
      'paused',
      'call_mode',
      'installing',
      'where',
      'speed',
      'smart',
      'effort_names'
    ),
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
    accounts: s.accounts.map((a) => ({
      ...pick(a, 'id', 'name', 'product', 'mark'),
      key: state(a.key),
      mind: state(a.mind),
      plan: state(a.plan),
    })),
    call_modes: s.call_modes.map((m) => pick(m, 'id', 'name', 'hint')),
    character: {
      ...pick(c, 'on', 'nature', 'manner', 'module', 'as_of'),
      natures: c.natures.map((n) => pick(n, 'id', 'name', 'sign', 'line', 'rests')),
      bands: c.bands.map((b) => ({
        ...pick(b, 'id', 'name', 'low', 'high', 'color', 'now', 'rest', 'on', 'pace'),
        word: '',
        trail: [],
      })),
    },
    presence: {
      ...pick(s.presence, 'shown', 'chosen', 'face', 'art'),
      soulface: pick(s.presence.soulface, 'can', 'here'),
    },
    channels: {
      phone: pick(s.channels.phone, 'on'),
      web: pick(s.channels.web, 'on'),
      telegram: pick(s.channels.telegram, 'on', 'connected'),
    },
    system: pick(s.system, 'login', 'menubar'),
    applying: pick(s.applying, 'state', 'for'),
  };
}
