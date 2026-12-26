// The Live view's map of her brain: each region, where it sits (top to bottom, the way a turn travels), its colour,
// and the wires between them. Regions are what Light really has; the cortices come from the Subconscious page, and
// every cortex that is on runs (brain/rounds.py): after her answer the Subconscious coordinator picks, the cortices
// think, and their thoughts go back to the mind. A cortex switched off is drawn dark, and never lit.

export type Step = {
  region: string;
  at: number;
  took?: number;
  what: string;
  detail?: string; // metadata expanded within its existing turn row
  state: 'ok' | 'act' | 'quiet' | 'warn' | 'error';
  workerDone?: true;
  band?: string; // a Feelings step: the band that moved
  full?: string; // what it said, whole as recorded, when `what` shows only its start (a cortex's thought)
  where?: string; // what it ran on, as recorded
  late?: boolean; // recorded after a later turn began
};
export type Trace = {
  id: string;
  channel: 'call' | 'typed' | 'telegram' | 'unknown';
  start: number;
  end: number;
  words: string;
  by: 'you' | 'her'; // who began it: their words, or a heartbeat, a reminder, a Worker's result
  kind: 'words' | 'beat' | 'reminder' | 'greeting' | 'worker' | 'unknown';
  reply: string;
  voiceOutcome?: 'interrupted' | 'lost';
  replyMarkdown?: string;
  replyTrace?: string;
  steps: Step[];
};
// (hands_back 'working_memory': Working Memory writes itself, never in a round, so Live leaves it out)
export type Cortex = {
  id: string;
  name: string;
  region: string;
  on: boolean;
  group: string;
  hands_back?: string;
};

export type Region = {
  id: string;
  name: string;
  part: string; // the brain region it stands for
  at: [number, number, number];
  color: string;
  size: number;
  runs: boolean; // false: shown, never lit (a cortex switched off)
};

// Cool hues only (the settings page's design language: no warm fills), white for the mind.
export const COLORS: Record<string, string> = {
  ears: '#7dd3fc',
  gate: '#e2e8f0',
  memory: '#5eead4',
  feelings: '#c4b5fd',
  mind: '#ffffff',
  voice: '#67e8f9',
  hands: '#a5b4fc',
  clock: '#cbd5e1',
  subconscious: '#b8c4d6',
  cortex: '#93a4bd',
  warn: '#f0abfc',
  error: '#ed9187', // (the settings page's own "low" colour)
};

export const CORE: Region[] = [
  {
    id: 'ears',
    name: 'Hearing',
    part: 'Auditory cortex',
    at: [0, 3.45, 0],
    color: COLORS.ears,
    size: 0.28,
    runs: true,
  },
  {
    id: 'gate',
    name: 'One word',
    part: 'Thalamus · the gate',
    at: [0, 2.25, 0.2],
    color: COLORS.gate,
    size: 0.22,
    runs: true,
  },
  {
    id: 'mind',
    name: 'Conscious mind',
    part: 'Prefrontal cortex',
    at: [0, -0.55, 0.5],
    color: COLORS.mind,
    size: 0.42,
    runs: true,
  },
  {
    id: 'voice',
    name: 'Voice',
    part: "Broca's area",
    at: [0, -2.15, 0.2],
    color: COLORS.voice,
    size: 0.28,
    runs: true,
  },
  {
    id: 'hands',
    name: 'Workers',
    part: 'Hands',
    at: [3.25, -1.25, 0.1],
    color: COLORS.hands,
    size: 0.3,
    runs: true,
  },
  {
    id: 'clock',
    name: 'Continuous awareness',
    part: 'Brainstem',
    at: [-3.25, 2.85, -0.4],
    color: COLORS.clock,
    size: 0.2,
    runs: true,
  },
  {
    id: 'subconscious',
    name: 'Coordinator',
    part: 'Subconscious · its own copy',
    at: [0, 0.72, -1.1],
    color: COLORS.subconscious,
    size: 0.2,
    runs: true,
  },
];

// The two cortices that come running on every turn, by the region the live record names for them (Feelings' own
// trail, Deep memory's finds).
export const EVERY_TURN: Record<string, string> = {
  'emotional-reaction': 'feelings',
  'deep-memory': 'memory',
};

// The cortices behind the mind. The two every turn has stand out on either side, at the height of the limbic system
// (Emotional reaction left, Deep memory right), just under the other cortices' names; the others stand behind the
// coordinator in two staggered rows, in the Subconscious page's order left to right. Their places grow outward from
// the middle and never stand on it: the middle is the path every turn takes (One word, the coordinator), and a cortex
// there sat on the coordinator (the ninth card). On an arc the outer ones met; one row apart, no two names do.
const FLANKS: Record<string, [number, number, number]> = {
  feelings: [-2.15, 0.3, 0.15],
  memory: [2.15, 0.3, 0.15],
};
const STEP = 0.875; // (between neighbours; the same row is two steps apart, room for the longest name)
const GAP = 0.1; // (and a little more either side of the middle: One word's name is there)
const ROWS = [1.86, 1.18]; // (upper, lower)

export function cortexRegions(cortices: Cortex[]): Region[] {
  const resting = cortices.filter((c) => !EVERY_TURN[c.id]);
  // Places by distance from the middle, right first: step 1 either side (upper row), step 2 (lower), and so on.
  const places: number[] = [];
  for (let k = 1; places.length < resting.length; k++) places.push(GAP + k * STEP, -GAP - k * STEP);
  places.length = resting.length;
  places.sort((a, b) => a - b);
  const reach = Math.max(STEP, ...places.map(Math.abs));
  const behind = (x: number): [number, number, number] => [
    x,
    ROWS[Math.round((Math.abs(x) - GAP) / STEP) % 2 ? 0 : 1], // (odd steps the upper row, even ones the lower)
    -1.65 - 0.45 * (1 - (x / reach) ** 2), // (the middle a little deeper)
  ];
  return cortices.map((c) => {
    const flank = EVERY_TURN[c.id];
    const at = flank ? FLANKS[flank] : behind(places[resting.indexOf(c)]);
    return {
      id: flank ?? `cortex:${c.id}`,
      name: c.name,
      part: c.region,
      at,
      color: flank ? COLORS[flank] : COLORS.cortex,
      size: flank ? 0.26 : 0.16,
      runs: c.on, // (switched off on the Subconscious page: drawn dark, never lit)
    };
  });
}

// How far out the drawing reaches either side: the camera and the flat drawing step back to keep it all in view.
export function reach(regions: Region[]): number {
  return Math.max(3.5, ...regions.map((r) => Math.abs(r.at[0])));
}

// Where a name stands across the stage: under its region, but never past the stage's edge (a region near the side,
// a narrow window: "Continuous awareness" ran off the left edge on a phone).
export function inside(x: number, width: number, stage: number): number {
  const half = width / 2 + 6;
  return stage > 2 * half ? Math.min(Math.max(x, half), stage - half) : stage / 2;
}

// A name as drawn: its box (centre, width, height) under its region's sphere (centre, radius), in the stage's pixels.
export type Placed = {
  id: string;
  x: number;
  y: number;
  w: number;
  h: number;
  ball: [number, number, number];
};

// Whether the names, every one shown, would meet each other or cover another region's sphere: the drawing is too small
// for them (a narrow window). Then only the parts every turn takes keep their names, and a cortex's shows when you
// point at it (names over each other said nothing). A touch of a pixel is not a meeting (the page test's measure);
// `room`: pixels to spare besides, so it does not flicker at the edge.
export function crowded(placed: Placed[], room = 0): boolean {
  const near = room - 2;
  for (const a of placed)
    for (const b of placed) {
      if (a === b) continue;
      if (
        a.id < b.id &&
        2 * Math.abs(a.x - b.x) < a.w + b.w + near &&
        2 * Math.abs(a.y - b.y) < a.h + b.h + near
      )
        return true;
      const [cx, cy, r] = b.ball;
      const nx = Math.max(a.x - a.w / 2, Math.min(cx, a.x + a.w / 2));
      const ny = Math.max(a.y - a.h / 2, Math.min(cy, a.y + a.h / 2));
      if ((nx - cx) ** 2 + (ny - cy) ** 2 < Math.max(0, r + near / 2) ** 2) return true;
    }
  return false;
}

// The wires a turn can travel: hearing to the gate, the gate to the mind, the mind to her voice and her Workers, the
// gate to the Workers (a hand-off made in her place), the heartbeat to the mind; after her answer the mind to the
// Subconscious coordinator, the coordinator to every cortex, and every cortex back to the mind.
export function wires(regions: Region[]): [string, string][] {
  const ids = new Set(regions.map((r) => r.id));
  const out: [string, string][] = [
    ['ears', 'gate'],
    ['gate', 'mind'],
    ['gate', 'hands'],
    ['mind', 'voice'],
    ['hands', 'voice'], // a job's own recorded delivery, when the receipt links it
    ['mind', 'hands'],
    ['clock', 'mind'],
    ['mind', 'subconscious'],
  ];
  for (const r of regions)
    if (!CORE.some((c) => c.id === r.id)) out.push(['subconscious', r.id], [r.id, 'mind']);
  return out.filter(([a, b]) => ids.has(a) && ids.has(b));
}

// Shared timing keeps the glow, label and both renderers in phase.
export const PULSE = 0.5;
export const GLOW = 1.8;

export type Signal = { from: string[]; to: string; color: string };

// Both renderers and the accessible path label must use the very same edges.
// An unlinked result may light its own region, but has no inferred path.
export function inferredSources(
  trace: Trace,
  index: number,
  byId: ReadonlyMap<string, Region>,
  wired: ReadonlySet<string>
): string[] {
  const step = trace.steps[index];
  if (!step || trace.kind === 'unknown' || !byId.get(step.region)?.runs) return [];
  if (step.region === 'voice' && step.state === 'error') return [];
  const earlier = trace.steps.slice(0, index);
  const from = sources(step.region, earlier);
  const last = earlier.at(-1);
  if (
    step.region === 'voice' &&
    trace.kind === 'worker' &&
    trace.replyTrace &&
    !from.length &&
    last?.region === 'hands' &&
    last.workerDone &&
    last.state === 'ok'
  )
    from.push('hands');
  return from.filter((id) => byId.get(id)?.runs && wired.has(id + '>' + step.region));
}

// Where the signals to a step come from: the wires it lights, given what this turn did before it. Hearing and the
// heartbeat start a turn; the gate hears what was heard; the coordinator is reached by the mind once it answered; a
// cortex by the coordinator; the mind by the gate (or the heartbeat) the first time, and by every cortex and Worker
// that finished since it last spoke; her voice by the mind; a Worker by the gate when the gate itself said "act",
// else by the mind.
export function sources(region: string, earlier: Step[]): string[] {
  const did = (r: string) => earlier.some((s) => s.region === r);
  const last = earlier[earlier.length - 1];
  const core = new Set(CORE.map((c) => c.id));
  switch (region) {
    case 'ears':
    case 'clock':
      return [];
    case 'gate':
      return did('ears') ? ['ears'] : [];
    case 'subconscious':
      return did('mind') ? ['mind'] : [];
    case 'voice':
      return did('mind') ? ['mind'] : [];
    case 'hands':
      return last?.region === 'gate' && last.state === 'act'
        ? ['gate']
        : did('mind')
          ? ['mind']
          : [];
    case 'mind': {
      const spoke = earlier.map((s) => s.region).lastIndexOf('mind');
      const since = earlier
        .slice(spoke + 1)
        .filter((s) => s.state === 'ok' || s.state === 'act')
        .map((s) => s.region);
      const thoughts = [
        ...new Set(since.filter((r) => (!core.has(r) || r === 'hands') && r !== 'subconscious')),
      ];
      const first = spoke < 0 ? (did('clock') ? ['clock'] : did('gate') ? ['gate'] : []) : [];
      return [...first, ...thoughts];
    }
    default: // a cortex: picked by the coordinator, or started with the round
      return did('subconscious') ? ['subconscious'] : did('mind') ? ['mind'] : [];
  }
}

// A paused replay must not reveal a later result or attribute the newest turn's answer to an older one.
export function resultAt(trace: Trace, region: string, upto: number) {
  for (let i = Math.min(upto, trace.steps.length - 1); i >= 0; i--) {
    const step = trace.steps[i];
    if (step.region === region) return { ...step, index: i, trace: trace.id, words: trace.words };
  }
}

// While Live follows, what stands on show is a message, a check-in or work that came back. A step no message is known for
// lights its region and stays in the list, and never takes that place.
export const linked = (trace: Trace) => trace.kind !== 'unknown';

// First look is a snapshot, even after returning from replay. Only a new step may light the live scene.
// Count equal steps separately (two identical results at the same timestamp can both be real).
export type Seen = { counts: Map<string, Map<string, number>>; oldest: number };
export function arrivals(traces: Trace[], previous: Seen | null) {
  // The API returns only 40 active turns. Keep a bounded history of step identities for
  // a late answer on an older turn. Evicted turns must not re-light when they reappear.
  const counts = new Map(previous?.counts);
  // The first response may already be full. When a late result brings a previously unseen
  // turn back, steps older than the preceding 40th turn belong to the earlier snapshot.
  const oldest =
    traces.length < 40
      ? -Infinity
      : Math.min(...traces.map((t) => t.end ?? t.steps[t.steps.length - 1]?.at ?? -Infinity));
  const fresh: { trace: Trace; i: number }[] = [];
  for (const trace of traces) {
    const had = previous?.counts.get(trace.id);
    // A receipt can attach an already visible reply to its job between polls.
    const detached = trace.replyTrace ? previous?.counts.get(trace.replyTrace) : undefined;
    const steps = new Map<string, number>();
    trace.steps.forEach((step, i) => {
      const key = JSON.stringify([step.at, step.region, step.what, step.band]);
      const n = (steps.get(key) ?? 0) + 1;
      const seen = had?.get(key) ?? detached?.get(key) ?? 0;
      if (previous && (had || step.at >= previous.oldest) && n > seen) {
        fresh.push({ trace, i });
      }
      steps.set(key, n);
    });
    counts.delete(trace.id);
    counts.set(trace.id, steps);
  }
  for (const id of counts.keys()) {
    if (counts.size <= 160) break;
    counts.delete(id);
  }
  fresh.sort((a, b) => a.trace.steps[a.i].at - b.trace.steps[b.i].at);
  return { seen: { counts, oldest }, fresh };
}

// What a replay may go on showing: nothing is added to it or moved in it, but what they asked to forget meanwhile goes from
// it as well. A turn the newer answer no longer has, though it reaches back that far; and the words of a thought.
export function stillTold(held: Trace[], now: Trace[]): Trace[] {
  const ended = (t: Trace) => t.end ?? t.steps[t.steps.length - 1]?.at ?? -Infinity;
  const oldest = now.length < 40 ? -Infinity : Math.min(...now.map(ended)); // (the API returns the last 40)
  let same = true;
  const left = held.flatMap((trace) => {
    const its = now.find((t) => t.id === trace.id);
    if (!its) {
      if (ended(trace) < oldest || now.some((t) => t.replyTrace === trace.id)) return [trace];
      same = false;
      return [];
    }
    let told = true;
    const steps = trace.steps.map((step) => {
      const there = its.steps.filter((s) => s.at === step.at && s.region === step.region);
      if (!there.length || there.some((s) => s.what === step.what)) return step;
      told = false;
      return { ...step, what: there[0].what, full: there[0].full };
    });
    if (told) return [trace];
    same = false;
    return [{ ...trace, steps }];
  });
  return same ? held : left;
}

// A turn's steps, replayed in their own order with their real gaps, made to fit a few seconds.
export function schedule(trace: Trace | undefined, total = 4.2): { step: Step; at: number }[] {
  if (!trace || !trace.steps.length) return [];
  const start = trace.steps[0].at;
  const span = Math.max(0.001, trace.steps[trace.steps.length - 1].at - start);
  const scale = Math.min(1, total / span);
  let last = -1;
  return trace.steps.map((step) => {
    const at = Math.max(last + 0.28, (step.at - start) * scale);
    last = at;
    return { step, at };
  });
}

// Use the device's local clock, including seconds to distinguish adjacent events.
const clockFormat: Intl.DateTimeFormatOptions = {
  month: 'short',
  day: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
  hourCycle: 'h23',
};
const dateTime = new Intl.DateTimeFormat(undefined, clockFormat);
const eventTime = new Intl.DateTimeFormat(undefined, { ...clockFormat, fractionalSecondDigits: 3 });

export function activityLabel(trace: Trace) {
  const source =
    trace.kind === 'unknown'
      ? 'Other activity'
      : trace.kind === 'worker'
        ? 'Background work'
        : trace.kind === 'words'
          ? 'You'
          : 'What woke it';
  // (one row gathers what no message is known for, for as long as it comes: its time is the latest, not its first)
  const at = Math.round((linked(trace) ? trace.start : trace.end) * 1000);
  const when = dateTime.format(at);
  // Distinct notices sometimes land milliseconds apart. Keep the row compact.
  const exact = trace.kind === 'unknown' && at % 1000 ? eventTime.format(at) : when;
  const count = trace.steps.length;
  const action = count ? `${count} recorded ${count === 1 ? 'step' : 'steps'}` : 'Reply only';
  return { source, when, title: `${source} · ${trace.words} · ${exact} · ${action}` };
}

export function ago(seconds: number): string {
  const s = Math.max(0, Math.round(seconds));
  return s < 60
    ? `${s} s ago`
    : s < 3600
      ? `${Math.round(s / 60)} min ago`
      : `${Math.round(s / 3600)} h ago`;
}
