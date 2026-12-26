import { NextResponse } from 'next/server';
import { execFile } from 'node:child_process';
import { createHash } from 'node:crypto';
import { promises as fs } from 'node:fs';
import path from 'node:path';
import { dataPath } from '../../../lib/paths';
import { ROOT, headers } from '../settings/carry';

// What her brain did, turn by turn, read only from what Viventium AI records: logs/turns.jsonl (each turn's hearing, the
// one-word gate, memory, the mind, her voice, Workers, heartbeats) and her Feelings' trail. Nothing is made up: a part
// switched off is never drawn as running (the Live view of the Subconscious page). Who may ask: ./route.ts, and a paired
// phone's app/api/token/settings.

// Where Viventium AI keeps them: its state (VX_STATE, as the rest of it reads it) and logs/ in its root (VX_LOGS: a
// test's own folder).
const STATE = dataPath('state', ROOT);
const LOGS = process.env.VX_LOGS ?? dataPath('logs', ROOT);
const TURNS = process.env.VX_TURNS || path.join(LOGS, 'turns.jsonl');
const FEELINGS = path.join(STATE, 'feelings', 'feelings.json');
const CHANGES = path.join(STATE, 'core', 'memory-changes.jsonl'); // what they corrected or asked to forget

// Check both inputs before reading. A concurrent write is picked up on the next poll.
// Retain no messages on the server and expose no file metadata to the browser.
async function stamp(file: string) {
  try {
    const stat = await fs.stat(file, { bigint: true });
    return [stat.ino, stat.size, stat.mtimeNs, stat.ctimeNs].join('.');
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === 'ENOENT') return '-';
    throw error;
  }
}

// The log keeps every turn as it was. One with a message they asked to forget is not shown at all, nor any word that it
// was (core/last_lines.py forgotten): asked again only when the list of changes has changed.
type Gone = { items: Set<string>; rows: Set<number> }; // (the messages by their own ids, and by their rows in her record)
const nothing = (): Gone => ({ items: new Set(), rows: new Set() });
let left: { at: string; ids: Promise<Gone> } | null = null;
function forgotten(at: string): Promise<Gone> {
  if (at === '-') return Promise.resolve(nothing());
  if (left?.at === at) return left.ids;
  const ids = new Promise<string>((resolve, reject) => {
    execFile(
      path.join(ROOT, '.venv', 'bin', 'python'),
      ['-m', 'core.last_lines', 'forgotten'],
      { cwd: ROOT, timeout: 10_000, maxBuffer: 8_000_000 },
      (error, said) => (error ? reject(error) : resolve(said))
    );
  }).then((said) => {
    const { items, rows } = JSON.parse(said) as { items: string[]; rows: number[] };
    return { items: new Set(items), rows: new Set(rows) };
  });
  const asked = (left = { at, ids });
  ids.catch(() => left === asked && (left = null));
  return ids;
}

type Step = {
  region: string; // ears | gate | memory | feelings | mind | voice | hands | clock | subconscious | cortex:<id>
  at: number; // seconds since the epoch
  took?: number; // milliseconds, when it was measured
  what: string;
  detail?: string; // metadata expanded within its existing turn row
  state: 'ok' | 'act' | 'quiet' | 'warn' | 'error';
  band?: string; // a Feelings step: the band that moved (the page colours it with the band's own colour)
  full?: string; // what it said, whole as recorded, when `what` shows only its start (a cortex's thought)
  where?: string; // what it ran on, as recorded (a cortex, the coordinator)
  late?: boolean; // arrived after a later turn in the same room had begun
};
type Trace = {
  id: string;
  channel: 'call' | 'typed' | 'telegram' | 'unknown';
  start: number;
  end: number;
  words: string; // what they said, or what woke her (a heartbeat, a reminder, a Worker's result)
  by: 'you' | 'her'; // who began it: their words, or something that woke her
  kind: 'words' | 'beat' | 'reminder' | 'greeting' | 'worker' | 'unknown';
  reply: string;
  steps: Step[];
};

type Row = { t: number; kind: string; room?: string; [k: string]: unknown };
type Felt = { t: number; what: string; band: string };

const s = (v: unknown, n = 140) =>
  String(v ?? '')
    .replace(/\s+/g, ' ')
    .trim()
    .slice(0, n);
const n = (v: unknown) => (typeof v === 'number' && Number.isFinite(v) ? v : undefined);
const ms = (v: unknown) => (n(v) !== undefined ? Math.round(n(v)! * 1000) : undefined);
const cap = (v: string) => v.charAt(0).toUpperCase() + v.slice(1);
// A model's own id written as a name, as settings/models.py writes one (claude-opus-5-6: Claude Opus 5.6).
const model = (id: unknown) =>
  s(id, 60)
    .replace(/:latest$|-\d{8}$/, '')
    .replace(/(\d)-(?=\d)/g, '$1.')
    .replace(/^([a-z]+)(?=\d)/i, '$1 ')
    .split(/[-: ]/)
    .map(cap)
    .join(' ')
    .replace(/^Gpt /, 'GPT-');

const TAIL = 3 * 1024 * 1024; // (the log only grows: read its end, a few thousand lines, not all of it)

async function tail(file: string, lines: number): Promise<Row[]> {
  try {
    const handle = await fs.open(file, 'r');
    let text = '';
    try {
      const { size } = await handle.stat();
      const start = Math.max(0, size - TAIL);
      const buffer = Buffer.alloc(size - start);
      await handle.read(buffer, 0, buffer.length, start);
      text = buffer.toString('utf8');
      if (start > 0) text = text.slice(text.indexOf('\n') + 1); // (the first line read may be cut)
    } finally {
      await handle.close();
    }
    const out: Row[] = [];
    for (const line of text.split('\n').slice(-lines)) {
      try {
        const row = JSON.parse(line);
        if (row && typeof row.t === 'number' && typeof row.kind === 'string') out.push(row);
      } catch {
        /* (a line still being written) */
      }
    }
    if (!out.length && text.trim()) throw new Error('No readable turn records');
    return out;
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === 'ENOENT') return [];
    throw error;
  }
}

// This optional trail can be replaced independently of the turn log. Keep every
// intact record, never invent a movement for a bad entry, and never send file errors.
async function feelings(): Promise<{ events: Felt[]; issue?: 'incomplete' | 'unavailable' }> {
  const events: Felt[] = [];
  try {
    const state = JSON.parse(await fs.readFile(FEELINGS, 'utf8'));
    if (
      !state ||
      typeof state !== 'object' ||
      Array.isArray(state) ||
      (state.trail !== undefined && !Array.isArray(state.trail))
    )
      return { events, issue: 'incomplete' };
    let issue: 'incomplete' | undefined;
    for (const entry of state.trail ?? []) {
      if (entry?.sourceType === 'manual') continue;
      const t = typeof entry?.timestamp === 'string' ? Date.parse(entry.timestamp) / 1000 : NaN;
      const band = typeof entry?.band === 'string' && s(entry.band, 20);
      if (!Number.isFinite(t) || !band || !['up', 'down'].includes(entry.direction)) {
        issue = 'incomplete';
        continue;
      }
      const strength =
        typeof entry.strength === 'string' && entry.strength ? `, ${s(entry.strength, 12)}` : '';
      events.push({ t, band, what: `${cap(band)} ${entry.direction}${strength}` });
    }
    return { events, issue };
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === 'ENOENT') return { events };
    return { events, issue: error instanceof SyntaxError ? 'incomplete' : 'unavailable' };
  }
}

// (by the turn's own channel where it says one, since one room can be typed and spoken; older rows by their room)
function channel(room: string, said?: unknown): Trace['channel'] {
  if (said === 'telegram' || said === 'typed' || said === 'call') return said;
  return room === 'telegram' ? 'telegram' : room.startsWith('typed_chat_room') ? 'typed' : 'call';
}

function worker(r: Row): Step {
  const event = s(r.event, 30);
  const what: Record<string, string> = {
    started: `Worker started${r.harness ? ` (${s(r.harness, 20)})` : ''}`,
    done: `Worker done${r.ran_on ? ` on ${s(r.ran_on, 30)}` : ''}`,
    fallback: `switched to its backup${r.to ? `: ${s(r.to, 30)}` : ''}`,
    failed: 'Worker failed',
    cancelled: 'Worker stopped',
    steered: 'Worker told more',
    'told late': 'Worker told more',
    resumed: 'Worker resumed',
    'message in': 'your request arrived',
    waiting: 'Worker waits for a free place',
    room: 'Worker has its place',
    asks: 'Worker asks you something',
    answered: 'Worker got its answer',
    stopping: 'Worker is being stopped',
    joined: 'went to work already running',
    joined_after_told: 'went on from finished work',
    unreachable: 'Worker cannot be reached',
  };
  const state = event === 'failed' ? 'error' : event === 'fallback' ? 'warn' : 'ok';
  const said = what[event] ?? `Worker ${event.replace(/_/g, ' ')}`;
  return { region: 'hands', at: r.t, what: said, state };
}

// A cortex's own region: the two every turn has are drawn as Feelings and memory; the others by their own id.
const EVERY_TURN: Record<string, string> = {
  'emotional-reaction': 'feelings',
  'deep-memory': 'memory',
};
const named = (id: unknown) => cap(s(id, 40).replace(/-/g, ' '));

// Why a part of the Subconscious gave nothing, by the reason brain/rounds.py records.
const WHY: Record<string, string> = {
  too_slow: 'took too long',
  timeout: 'took too long',
  not_here_yet: 'waits for its download',
  she_kept_talking: 'gave way to the conversation',
  foreground_turn: 'gave way to the conversation',
  your_work: 'gave way to your work',
  place_busy: 'had no free place',
  no_room: 'had no free place',
  provider_auth_missing: 'needs a sign-in',
};

// What the Subconscious did after her answer (brain/rounds.py, Queen._continue): one step each.
function subconscious(r: Row, gone: Gone): Step | null {
  const how = s(r.how, 40);
  const not = WHY[how.split(':')[0]];
  switch (r.event) {
    case 'round':
      return {
        region: 'subconscious',
        at: r.t,
        what: 'went on thinking after the answer',
        state: 'ok',
      };
    case 'coordinator': {
      const picked = Array.isArray(r.picked) ? r.picked.map(named) : [];
      const where = s(r.where, 40);
      return {
        region: 'subconscious',
        at: r.t,
        took: n(r.ms),
        what: picked.length
          ? `picked ${picked.join(', ')}`
          : how && how !== 'ok'
            ? (not ?? 'could not decide')
            : 'picked none',
        state: picked.length ? 'act' : how && how !== 'ok' ? 'warn' : 'quiet',
        ...(where ? { where } : {}),
      };
    }
    case 'cortex': {
      const id = s(r.id, 40);
      const state = s(r.state, 20);
      // (its words go with any message it was made from: brain/rounds.py made_of; one from before that was kept, with any)
      const made = Array.isArray(r.made_of) ? r.made_of : [...gone.rows];
      const kept = made.some((row) => gone.rows.has(Number(row))) ? undefined : r.words;
      const words = s(kept, 90);
      const whole = s(kept, 600); // (its thought as recorded: shown whole when its card is opened)
      const why = s(r.why, 120);
      const where = s(r.where, 40);
      return {
        region: EVERY_TURN[id] ?? `cortex:${id}`,
        at: r.t,
        took: n(r.ms),
        what:
          state === 'thought'
            ? `a thought${words ? `: “${words}”` : ''}`
            : state === 'feelings'
              ? 'passed this on to Feelings'
              : state === 'failed'
                ? (not ?? `could not run${!how && why ? ` (${why})` : ''}`)
                : `nothing to add${why ? ` (${why})` : ''}`,
        state:
          state === 'thought'
            ? 'act'
            : state === 'failed'
              ? 'warn'
              : state === 'nothing'
                ? 'quiet'
                : 'ok',
        ...(state === 'thought' && whole.length > words.length ? { full: whole } : {}),
        ...(where ? { where } : {}),
      };
    }
    case 'late':
      return {
        region: 'subconscious',
        at: r.t,
        what: 'the linked thoughts went without the slow ones',
        state: 'warn',
      };
    case 'surfaced':
      return {
        region: 'mind',
        at: r.t,
        what:
          how === 'said'
            ? 'continued its thought to you'
            : how === 'rode'
              ? 'kept its thoughts for your next words'
              : how === 'no answer'
                ? 'could not decide: kept its thoughts'
                : 'kept its thoughts in mind',
        state: how === 'said' ? 'act' : how === 'no answer' ? 'warn' : 'quiet',
      };
    case 'failed':
      return { region: 'subconscious', at: r.t, what: 'the round failed', state: 'error' };
    default:
      return null;
  }
}

const NOT_ASKED = new Set(['hung_before', 'not_authorized', 'key_unavailable']);
// Who answered, and after how long; before that whoever was asked too and did not. (Its size, the provider's own fault
// and the rest of a try are for a builder: they stay in the log.)
function minds(r: Row): string {
  const answered: string[] = [];
  const not = ['primary', 'fresh', 'sibling', 'sibling2', 'backup'].flatMap((slot) => {
    const it = (r[slot] ?? {}) as Record<string, unknown>;
    const first = n(it.first_token_seconds);
    const wait = n(it.wait_seconds);
    const error = (it.error ?? {}) as Record<string, unknown>;
    if (!it.model || !it.outcome || it.outcome === 'not_attempted') return [];
    if (first !== undefined) {
      answered.push(`${model(it.model)} began to answer after ${first.toFixed(1)} s`);
      return [];
    }
    const did =
      it.outcome === 'timeout'
        ? `did not answer${wait === undefined ? '' : ` in ${wait} s`}`
        : it.outcome === 'provider_error'
          ? error.status === 429
            ? 'had reached its limit'
            : 'could not answer'
          : it.outcome === 'cancelled'
            ? 'was stopped before it answered'
            : NOT_ASKED.has(String(it.outcome))
              ? 'was not asked'
              : 'gave no answer';
    return [`${model(it.model)} ${did}`];
  });
  return [...not, ...answered].join(', then ') || 'no answer';
}

// What the hand-off check made of their words (brain/modes/hands_gate.md, brain/greeting.py).
const CHECKED: Record<string, string> = {
  act: 'this needs a Worker',
  change: 'this changes running work',
  later: 'this is for later',
  mode: 'this is about the mode',
  guide: 'this is about Viventium AI itself',
  answer: 'this only needs an answer',
  more: 'you want to see more',
  own: 'you want something of your own',
  'no answer': 'gave no answer',
};
// What the mind asked for, by the tool's name. One that is not here says its own name.
const ASKED: Record<string, string> = {
  hand_off_to: 'asked for a Worker',
  update_worker: 'sent more to a Worker',
  cancel_job: 'asked to stop a Worker',
  recall: 'looked in its memory',
  read_file: 'opened a file',
  read_viventium_guide: 'opened its own guide',
  switch_mode: 'asked for another mode',
  no_reply: 'chose to say nothing',
  told: 'noted that you were told',
  schedule: 'opened its schedule',
  feelings_settings: 'opened Feelings',
};

function traces(rows: Row[], felt: Felt[], gone = nothing()): Trace[] {
  const out: Trace[] = [];
  const turns = new Map<string, Trace>();
  const records = new Map<Row, Trace>();
  const replies = new Map<string, string>();
  const nextTurn = new Map<Trace, number>();
  const said = new Map<string, string>(); // a reply's own speech id, never the room's latest voice
  const gates = new Map<string, Trace>(); // a beat whose one word is recorded, waiting for what came of it
  const key = (room: string, id: unknown) => `${room}:${String(id)}`;
  const begin = (room: string, r: Row, words: string, kind: Trace['kind']) => {
    const id = key(room, r.id || `${kind}:${r.t}`);
    const existing = turns.get(id);
    if (existing) {
      records.set(r, existing);
      return existing;
    }
    const by = kind === 'words' ? 'you' : 'her';
    const trace: Trace = {
      id,
      channel: channel(room, r.channel),
      start: r.t,
      end: r.t,
      words,
      by,
      kind,
      reply: '',
      steps: [],
    };
    turns.set(id, trace);
    records.set(r, trace);
    out.push(trace);
    return trace;
  };
  // Index identities first: a reply or a round may finish after another question, or be recorded before its source.
  for (const r of rows) {
    const room = String(r.room ?? '');
    if (!room) continue;
    if (r.kind === 'turn' && r.role === 'user') begin(room, r, s(r.text, 400), 'words');
    if (r.kind === 'reply_source' && r.speech && r.turn_id)
      replies.set(key(room, r.speech), String(r.turn_id));
  }
  const rooms = new Map<string, Set<Trace>>();
  for (const r of rows) {
    if (r.kind !== 'turn' || r.role !== 'user' || !r.room) continue;
    const list = rooms.get(r.room) ?? new Set<Trace>();
    list.add(records.get(r)!);
    rooms.set(r.room, list);
  }
  for (const room of rooms.values()) {
    const list = [...room].sort((a, b) => a.start - b.start);
    list.slice(0, -1).forEach((trace, i) => nextTurn.set(trace, list[i + 1].start));
  }
  const cause = (r: Row): Trace | undefined => {
    const room = String(r.room ?? '');
    const id = r.turn_id || (r.speech && replies.get(key(room, r.speech)));
    return records.get(r) ?? (id ? turns.get(key(room, id)) : undefined);
  };
  const unknown = (r: Row): Trace => {
    const room = String(r.room ?? '');
    const id = key(
      room,
      `unknown:${String(r.turn_id || r.speech || (r.kind === 'turn' && r.id) || '')}`
    );
    let trace = turns.get(id);
    if (!trace) {
      trace = {
        id,
        channel: room === 'feelings' ? 'unknown' : channel(room, r.channel),
        start: r.t,
        end: r.t,
        words: 'Not linked to a message',
        by: 'her',
        kind: 'unknown',
        reply: '',
        steps: [],
      };
      turns.set(id, trace);
      out.push(trace);
    }
    return trace;
  };
  const add = (r: Row, step: Step) => {
    const trace = cause(r) ?? unknown(r);
    if (r.t >= (nextTurn.get(trace) ?? Infinity)) step.late = true;
    trace.steps.push(step);
    trace.start = Math.min(trace.start, step.at);
    trace.end = Math.max(trace.end, step.at);
  };
  for (const r of rows) {
    const room = String(r.room ?? '');
    if (!room) continue;
    const m = (r.metrics ?? {}) as Record<string, unknown>;
    switch (r.kind) {
      // What begins a turn: their words, a heartbeat, a reminder, the start of a call, a Worker's result.
      case 'turn':
        if (r.role === 'user') {
          begin(room, r, s(r.text, 400), 'words');
          add(r, {
            region: 'ears',
            at: r.t,
            took: ms(m.transcription_delay),
            what:
              room === 'telegram'
                ? 'read your message'
                : channel(room, r.channel) === 'typed'
                  ? 'read what you typed'
                  : 'heard you',
            state: 'ok',
          });
        } else if (r.role === 'assistant') {
          const trace = cause(r) ?? unknown(r);
          trace.reply = s(r.text, 400);
          trace.start = Math.min(trace.start, r.t);
          trace.end = Math.max(trace.end, r.t);
          const where = channel(room, r.channel);
          const spoke = n(m.started_speaking_at);
          const first = n(m.llm_node_ttft);
          if (first !== undefined) {
            // TTFT is a duration, not a timestamp. Use the actual record time, never invent an earlier mind event.
            const meta = (m.llm_metadata ?? {}) as Record<string, unknown>;
            add(r, {
              region: 'mind',
              at: r.t,
              took: Math.round(first * 1000),
              what: meta.model_name ? `${model(meta.model_name)} answered` : 'answered',
              state: 'ok',
            });
          }
          if (where === 'call' && spoke !== undefined)
            add(r, {
              region: 'voice',
              at: spoke,
              took: ms(m.tts_node_ttfb),
              what: said.get(key(room, r.speech)) || s(r.text, 90),
              state: 'ok',
            });
          else if (where === 'typed')
            add(r, { region: 'voice', at: r.t, what: 'wrote back', state: 'ok' });
          said.delete(key(room, r.speech));
        }
        break;
      case 'beat': {
        // Continuous awareness (core/routines.beat) records two kinds of row. On this Mac's model it first asks its
        // one word (`choice`: quiet, speak, act; "no answer" when the model gave none). Every beat then records what
        // came of it (`how`, with `why`), at its end. On Hybrid there is no one word: the beat is a turn of her own
        // mind, and only that last row is written.
        const how = s(r.how, 20);
        const beat = r.beat_id ? key(room, r.beat_id) : undefined;
        if (!how) {
          const trace = begin(room, r, 'Continuous awareness', 'beat');
          if (beat) gates.set(beat, trace);
          const choice = s(r.choice, 40);
          add(r, {
            region: 'clock',
            at: r.t,
            what: ['quiet', 'speak', 'act'].includes(choice)
              ? `its one word: ${choice}`
              : choice === 'no answer'
                ? 'its one word gave no answer'
                : 'its one word was none of quiet, speak or act',
            state:
              choice === 'quiet'
                ? 'quiet'
                : choice === 'speak' || choice === 'act'
                  ? 'act'
                  : 'error',
          });
          break;
        }
        const gate = beat ? gates.get(beat) : undefined;
        if (beat) gates.delete(beat);
        const asked = gate !== undefined;
        if (asked) records.set(r, gate);
        if (!asked) {
          begin(room, r, 'Continuous awareness', 'beat');
          add(r, { region: 'clock', at: r.t, what: 'woke the mind', state: 'ok' });
        }
        const why = s(r.why, 160);
        const ended: Record<string, [string, Step['state']]> = {
          quiet: [`stayed quiet${why ? `: ${why}` : ''}`, 'quiet'],
          told: ['reached out', 'act'],
          work: [`started work${why ? `: ${why}` : ''}`, 'act'],
          act: [`chose to act; nothing started${why ? ` (${why})` : ''}`, 'quiet'],
          call: ['passed: a call was on', 'quiet'],
          passed: [`passed${why ? `: ${why}` : ''}`, 'quiet'],
          failed: [`failed${why ? `: ${why}` : ''}`, 'error'],
        };
        const [what, state] = ended[how] ?? [`ended (${how})`, 'ok'];
        // (her own turn decided it, so it is her mind's; after its one word, a quiet or failed beat stays the beat's)
        const region = !asked || how === 'told' ? 'mind' : how === 'work' ? 'hands' : 'clock';
        add(r, { region, at: r.t, what, state });
        break;
      }
      case 'woken':
        begin(room, r, 'A reminder came due', 'reminder');
        add(r, { region: 'clock', at: r.t, what: 'a reminder came due', state: 'act' });
        break;
      case 'greeting':
        // (laid on the page as they come back, never said aloud: no call has begun. One said in a call has its wait.)
        begin(
          room,
          r,
          r.on_page && r.waited === undefined ? 'You came back' : 'A call begins',
          'greeting'
        );
        add(r, {
          region: 'mind',
          at: r.t,
          what: r.ahead
            ? 'greeting written ahead'
            : r.said === false
              ? 'listened: too late to greet'
              : 'greeting written now',
          state: r.said === false ? 'quiet' : 'ok',
        });
        break;
      case 'worker':
        if (r.event === 'done' || r.event === 'failed')
          begin(room, r, r.event === 'done' ? 'A Worker finished' : 'A Worker failed', 'worker');
        add(r, worker(r));
        break;
      // What happens inside a turn.
      case 'eot':
        add(r, {
          region: 'ears',
          at: r.t,
          took: ms(r.delay),
          what: 'you finished speaking',
          state: 'ok',
        });
        break;
      case 'hands':
        if (r.started)
          add(r, {
            region: 'hands',
            at: r.t,
            took: ms(r.waited),
            what: 'handed off at once',
            state: 'act',
          });
        else if (r.said !== undefined) {
          // (the check's own row. The others of this kind say what came of its word: read as a word, each was "no answer")
          const said = s(r.said, 20) || 'no answer';
          add(r, {
            region: 'gate',
            at: r.t,
            what: CHECKED[said] ?? `said “${said}”`,
            state: said === 'act' ? 'act' : said === 'no answer' ? 'warn' : 'ok',
          });
        }
        break;
      case 'wing':
        add(r, {
          region: 'gate',
          at: r.t,
          what: r.spoken_to === 'no' ? 'not spoken to' : 'spoken to',
          state: r.spoken_to === 'no' ? 'quiet' : 'act',
        });
        break;
      case 'listened':
        add(r, { region: 'mind', at: r.t, what: 'listened, said nothing', state: 'quiet' });
        break;
      case 'mind_attempt': {
        const { outcome } = (r.primary ?? {}) as Record<string, unknown>;
        const what = minds(r);
        add(r, {
          region: 'mind',
          at: r.t,
          what,
          detail: what, // (its line is never cut short)
          state: outcome === 'timeout' || outcome === 'provider_error' ? 'warn' : 'ok',
        });
        break;
      }
      case 'deep_memory': {
        const found = Array.isArray(r.found) ? r.found.length : Number(r.found) || 0;
        add(r, {
          region: 'memory',
          at: r.t,
          took: n(r.ms),
          what: found
            ? `Deep memory found ${found}${r.say ? ', for the mind' : ''}`
            : 'Deep memory: nothing new',
          state: found ? (r.say ? 'act' : 'ok') : 'quiet',
        });
        break;
      }
      case 'remembered': {
        const files = Array.isArray(r.files) ? r.files.length : 0;
        add(r, {
          region: 'memory',
          at: r.t,
          what: files ? `remembered ${files} ${files === 1 ? 'note' : 'notes'}` : 'remembered',
          state: 'ok',
        });
        break;
      }
      case 'tool': {
        const name = s(r.name, 30);
        const steps = cause(r)?.steps ?? [];
        if (
          name === 'hand_off_to' &&
          steps.some((x) => x.what === 'handed off at once' && r.t - x.at < 5)
        )
          break; // (the hand-off made in the gate's place, already shown)
        const region = ['hand_off_to', 'update_worker', 'cancel_job'].includes(name)
          ? 'hands'
          : ['recall', 'read_file'].includes(name)
            ? 'memory'
            : 'mind';
        add(r, { region, at: r.t, what: ASKED[name] ?? name.replace(/_/g, ' '), state: 'act' });
        break;
      }
      case 'spoken': // (her voice's step comes with the reply's record: when she began to speak)
        if (r.speech) said.set(key(room, r.speech), s(r.text, 90));
        break;
      case 'sent':
        add(r, {
          region: 'voice',
          at: r.t,
          what: r.voice ? 'sent a voice note' : 'sent a message',
          state: 'ok',
        });
        break;
      case 'shown':
        add(r, { region: 'voice', at: r.t, what: 'showed a link', state: 'ok' });
        break;
      case 'subconscious': {
        const step = subconscious(r, gone);
        if (step) add(r, step);
        break;
      }
    }
  }
  const hidden = new Set(
    rows
      .filter((r) => r.kind === 'turn' && gone.items.has(String(r.id)))
      .map((r) => cause(r) ?? unknown(r))
  );
  // Older Feelings trails have no source identity. Keep the real change, without guessing a turn from its time.
  for (const f of felt) {
    add(
      { t: f.t, kind: 'feeling', room: 'feelings' },
      { region: 'feelings', at: f.t, what: f.what, state: 'ok', band: f.band }
    );
  }
  for (const trace of out) trace.steps.sort((a, b) => a.at - b.at);
  // A real reply needs no measured step. Keep traces by latest activity, including a late event on an old turn.
  return out
    .filter((t) => (t.steps.length || t.reply) && !hidden.has(t))
    .sort((a, b) => a.end - b.end || a.start - b.start);
}

// (as: what of it leaves this Mac, for a paired phone)
export async function brain(req: Request, as: (seen: object) => object = (seen) => seen) {
  try {
    const stamps = await Promise.all([
      stamp(TURNS),
      stamp(FEELINGS).catch(() => null),
      stamp(CHANGES),
    ]);
    const revision = createHash('sha256').update(stamps.join('/')).digest('hex');
    if (req.headers.get('X-Brain-Revision') === revision)
      return new NextResponse(null, { status: 204, headers });
    const [rows, felt, gone] = await Promise.all([
      tail(TURNS, 6000),
      stamps[1] === null ? { events: [], issue: 'unavailable' as const } : feelings(),
      forgotten(stamps[2]),
    ]);
    return NextResponse.json(
      as({
        traces: traces(rows, felt.events, gone).slice(-40),
        feelingsIssue: felt.issue,
        now: Date.now() / 1000,
        revision: felt.issue === 'unavailable' ? null : revision,
      }),
      { headers }
    );
  } catch {
    return new NextResponse('Could not read the recorded activity.', { status: 503, headers });
  }
}
