/**
 * The State slot (why). Typed, plain inputs a host supplies: activity, Feelings, a brief reaction,
 * participation, audio levels and workload. Pure: no DOM, no WebGL. In the lab a control box writes
 * these; in Light the call agent will publish them as LiveKit participant attributes.
 */

/** Light's nine Feelings bands (brain/feelings_kernel.py): poles, level words, Nature and colour; values 0–100. */
export const BANDS = [
  {
    id: 'energy',
    name: 'Energy',
    low: 'tired',
    high: 'energetic',
    nature: 56,
    color: '#e7b14a',
    words: ['depleted', 'subdued', 'steady', 'energized', 'electric'],
  },
  {
    id: 'mood',
    name: 'Mood',
    low: 'sad',
    high: 'happy',
    nature: 58,
    color: '#d889c4',
    words: ['deeply sad', 'low', 'okay', 'happy', 'radiant'],
  },
  {
    id: 'drive',
    name: 'Drive',
    low: 'unmotivated',
    high: 'determined',
    nature: 62,
    color: '#7397e8',
    words: ['disengaged', 'unhurried', 'purposeful', 'driven', 'fiercely determined'],
  },
  {
    id: 'curiosity',
    name: 'Curiosity',
    low: 'uninterested',
    high: 'absorbed',
    nature: 66,
    color: '#58b9c9',
    words: ['uninterested', 'open', 'curious', 'fascinated', 'absorbed'],
  },
  {
    id: 'vigilance',
    name: 'Vigilance',
    low: 'at ease',
    high: 'highly alert',
    nature: 68,
    color: '#8b7bd3',
    words: ['at ease', 'aware', 'watchful', 'on guard', 'highly alert'],
  },
  {
    id: 'care',
    name: 'Care',
    low: 'detached',
    high: 'deeply caring',
    nature: 74,
    color: '#d47c8f',
    words: ['detached', 'receptive', 'caring', 'deeply caring', 'intensely caring'],
  },
  {
    id: 'connection',
    name: 'Connection',
    low: 'self-contained',
    high: 'wanting closeness',
    nature: 52,
    color: '#4eb394',
    words: [
      'self-contained',
      'open',
      'drawn to connection',
      'wanting closeness',
      'strongly drawn to connection',
    ],
  },
  {
    id: 'openness',
    name: 'Openness',
    low: 'guarded',
    high: 'fully expressive',
    nature: 55,
    color: '#ef8e68',
    words: ['closed off', 'guarded', 'contained', 'emotionally open', 'fully expressive'],
  },
  {
    id: 'play',
    name: 'Play',
    low: 'serious',
    high: 'playful',
    nature: 48,
    color: '#91bd52',
    words: ['serious', 'light', 'playful', 'mischievous', 'exuberant'],
  },
];

/** Light's level: 0-19, 20-39, 40-59, 60-79, 80-100 -> 0..4. */
export const level = (value) => Math.min(4, Math.max(0, Math.floor(value / 20)));

export const NATURE = Object.fromEntries(BANDS.map((b) => [b.id, b.nature]));

const preset = (energy, mood, drive, curiosity, vigilance, care, connection, openness, play) => ({
  energy,
  mood,
  drive,
  curiosity,
  vigilance,
  care,
  connection,
  openness,
  play,
});

/** Feeling presets for rehearsal only; a host sends real bands. "naughty" is one example. */
export const FEELINGS = {
  nature: { ...NATURE },
  calm: preset(34, 66, 46, 50, 16, 64, 50, 60, 36),
  laugh: preset(84, 93, 64, 66, 22, 72, 78, 88, 94),
  happy: preset(76, 88, 66, 64, 30, 72, 70, 80, 70),
  sad: preset(24, 14, 30, 30, 42, 62, 40, 28, 12),
  angry: preset(86, 12, 78, 30, 90, 30, 20, 44, 8),
  stressed: preset(74, 28, 64, 40, 94, 56, 34, 26, 10),
  curious: preset(62, 66, 60, 96, 44, 60, 56, 72, 54),
  mischievous: preset(74, 76, 54, 72, 34, 50, 62, 82, 98),
  naughty: preset(88, 64, 70, 66, 52, 32, 48, 92, 100),
  caring: preset(52, 68, 52, 52, 28, 98, 94, 70, 40),
  // the added feelings: love, tired, energy
  love: preset(62, 88, 52, 56, 18, 100, 100, 88, 58),
  tired: preset(8, 42, 22, 30, 24, 55, 45, 40, 14),
  energized: preset(98, 78, 88, 72, 44, 55, 60, 76, 72),
};

/** Communication activity. `word` is the one transient word that briefly replaces "viventium". */
export const ACTIVITIES = [
  { id: 'present', word: 'here' },
  { id: 'listening', word: 'listening' },
  { id: 'thinking', word: 'thinking' },
  { id: 'searching', word: 'searching' },
  { id: 'gathering', word: 'gathering' },
  { id: 'speaking', word: 'speaking' },
  { id: 'working', word: 'working' },
  { id: 'remembering', word: 'remembering' },
  { id: 'reflecting', word: 'reflecting' },
  { id: 'observing', word: 'watching' },
  { id: 'waiting', word: 'waiting' },
  { id: 'resting', word: 'resting' },
  { id: 'limited', word: 'limited' },
];
export const ACTIVITY_IDS = ACTIVITIES.map((a) => a.id);

/** Brief reactions to something that happened: a result, a surprise, an acknowledgement. */
export const REACTIONS = ['surprise', 'success', 'failure', 'partial', 'acknowledge'];

/**
 * Participation, in the user's words: talk, wing, listen only. It lives at the voice control,
 * never on the Voice page, and it shows in the soul: `hush` quiets the presence and zips the mouth.
 */
export const PARTICIPATION = [
  // turn: it keeps turning; drift: it floats in place; inner: energy flows inside it (wing stops turning and floats
  // in its place very slowly; listening only stays still, like a fly on the wall, with energy flowing within so it
  // is never a frozen picture)
  {
    id: 'talk',
    label: 'Talk',
    word: 'talking',
    speaks: true,
    hush: 0,
    turn: 1,
    drift: 0,
    inner: 0,
  },
  {
    id: 'wing',
    label: 'Wing',
    word: 'wing',
    speaks: true,
    hush: 0.35,
    turn: 0,
    drift: 1,
    inner: 0.35,
  },
  {
    id: 'listen',
    label: 'Listen only',
    word: 'listening only',
    speaks: false,
    hush: 1,
    turn: 0,
    drift: 0,
    inner: 1,
  },
];

export const MOTIONS = ['fluid', 'spring', 'cartoon', 'alien'];
export const WORLDS = ['water', 'sky'];

export function createState(overrides = {}) {
  return {
    activity: 'present',
    bands: { ...NATURE },
    participation: 'talk',
    audio: { in: 0, out: 0 },
    workload: 0,
    attention: { x: 0, y: 0, strength: 0 },
    body: 'field',
    motion: 'fluid',
    world: 'water',
    ...overrides,
  };
}

/** A tiny store: set() merges, subscribers see the next state and what changed. */
export function createStore(initial = createState()) {
  let state = initial;
  const subs = new Set();
  return {
    get: () => state,
    set(patch) {
      const prev = state;
      state = { ...state, ...patch };
      const changed = Object.keys(patch).filter((k) => prev[k] !== state[k]);
      if (changed.length) for (const fn of subs) fn(state, changed, prev);
      return state;
    },
    subscribe(fn) {
      subs.add(fn);
      return () => subs.delete(fn);
    },
  };
}

/**
 * Rehearsals: short authored moments that drive the same inputs a host would.
 * Each step: at (ms from start), and any of activity, feelings (preset id), react, speak (ms), workload.
 */
export const REHEARSALS = {
  conversation: [
    { at: 0, activity: 'listening' },
    { at: 2400, activity: 'thinking', react: 'acknowledge' },
    { at: 4600, activity: 'speaking', speak: 3400 },
    { at: 8200, react: 'success' },
    { at: 9200, activity: 'present' },
  ],
  'long task': [
    { at: 0, react: 'acknowledge', activity: 'present' },
    { at: 700, activity: 'working', workload: 0.85 },
    { at: 4200, activity: 'gathering' },
    { at: 6800, activity: 'thinking' },
    { at: 9000, react: 'success', workload: 0 },
    { at: 10200, activity: 'present' },
  ],
  'bad news': [
    { at: 0, activity: 'listening' },
    { at: 2200, activity: 'thinking', feelings: 'sad' },
    { at: 4800, activity: 'speaking', speak: 3200 },
    { at: 8400, activity: 'present', feelings: 'caring' },
  ],
  surprise: [
    { at: 0, activity: 'present' },
    { at: 600, react: 'surprise', feelings: 'curious' },
    { at: 1500, activity: 'observing' },
    { at: 5200, activity: 'present', feelings: 'nature' },
  ],
  love: [
    { at: 0, activity: 'listening', feelings: 'caring' },
    { at: 1800, activity: 'present', feelings: 'love' },
    { at: 11500, feelings: 'caring' },
    { at: 14000, feelings: 'nature' },
  ],
  tired: [
    { at: 0, activity: 'working', feelings: 'calm', workload: 0.4 },
    { at: 2200, activity: 'present', feelings: 'tired', workload: 0 },
    { at: 8600, activity: 'resting' },
    { at: 13000, activity: 'present', feelings: 'nature' },
  ],
  energized: [
    { at: 0, activity: 'present', feelings: 'happy' },
    { at: 1200, feelings: 'energized' },
    { at: 4400, activity: 'speaking', speak: 2600 },
    { at: 7600, activity: 'present', feelings: 'nature' },
  ],
  stress: [
    { at: 0, activity: 'working', feelings: 'stressed', workload: 0.6 },
    { at: 3600, react: 'failure' },
    { at: 4400, activity: 'limited' },
    { at: 7200, activity: 'resting', feelings: 'calm', workload: 0 },
    { at: 11200, activity: 'present', feelings: 'nature' },
  ],
};
