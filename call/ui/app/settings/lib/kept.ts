'use client';

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useOnPhone } from '../components/on-phone';
import { type Option, askPage, unpaired } from './api';
import { OLD, chosenSince, letGo, recall, remember, sending, tell, toldAt } from './last';

// The two pages of their own (Subconscious, Scheduling): what each shows and the one small change it saves.
// Each page has its own module in the settings package and its own kept file; this is their one adapter.

export type Cortex = {
  id: string;
  name: string;
  group: string;
  region: string;
  does: string;
  sign: string;
  system: boolean; // comes with Viventium: switched on or off, never removed
  hands_back: 'thought' | 'feelings' | 'working_memory'; // working_memory: writes itself on this Mac, never in a round
  when: string; // empty: it runs every turn, and the coordinator is not asked
  then: string;
  runs_on: string;
  effort: string;
  linked: boolean; // its thought waits for the other linked ones
  on: boolean;
  place?: Place; // where it runs on the profile now (Local: this Mac, whatever it chose)
  last?: LastRun | null; // what it did last (brain/rounds.py keeps it)
  holds?: string | null; // Working Memory: what it holds now, as her mind reads it in every conversation
  written?: number | null; // Working Memory: when that was written (seconds since the epoch)
};
// Where a part runs now (brain/rounds.place): on a Worker harness, on this Mac's model, or on her quick helpers, at the
// effort it really thinks at; `note` says why that is not exactly what was chosen ("" when it is).
export type Place = {
  kind: 'worker' | 'mac' | 'helpers' | 'none';
  name: string;
  effort?: string;
  note?: string;
};
// One part's last outcome: a thought, nothing to add, Feelings moved, or could not run (`how` says why).
export type LastRun = {
  at: number; // seconds since the epoch
  state?: 'thought' | 'nothing' | 'feelings' | 'failed' | 'written';
  ms?: number;
  where?: string;
  how?: string;
  words?: string;
  why?: string;
  picked?: string[];
};
export type Subconscious = {
  running: boolean; // a round runs after every answer while the one switch is on
  status: string; // one true line under the title
  last_round?: LastRun | null;
  helpers: Option; // her quick helpers, as a choice for a card (they follow the profile)
  coordinator: {
    on: boolean;
    runs_on: string; // 'manager': whatever the Worker manager runs on
    effort: string;
    wait: number;
    before: string;
    after: string;
    place?: Place;
    last?: LastRun | null;
  };
  groups: { id: string; name: string; say: string }[];
  cortices: Cortex[];
  every_cortex: string;
  surfacing: string;
  merged: string; // the one prompt the coordinator reads
  always: string[];
  waits: number[];
  mac_efforts: string[]; // what a part on this Mac's model can take: thinking off, low, medium, high
};

// What happened when a moment came: told, quiet (it chose to say nothing), work (it started a Worker), owed (kept for
// your next call or chat), missed (found too late to be worth telling); for a beat also call (you were on a call, so
// it passed) and nochannel (no Telegram to reach you on). `by`: who rang it: xPerfect's clock, or
// Light itself because no notice came.
export type Run = {
  what: string;
  due: string; // as this Mac read it when the line was written
  due_at?: string; // the instant it is known by, with its offset (core/schedules)
  at: string;
  how: string;
  by: string;
  why?: string; // why it ended so: quiet, failed, passed, missed, stopped
  late?: string; // taken long after its time, and why ("this Mac was asleep")
  night?: string; // the evening a night run belongs to
  route?: string; // where a night run ran: a Worker type's route ("claude-code", "codex-cli@<account>")
  // what a night run wrote in your Life: its own files, how many others changed there meanwhile, what it named outside
  // your Life (never kept), and why nothing could be kept as one step
  life?: { wrote: string[]; count: number; others: number; outside?: string[]; no_commit?: string };
  span?: [string, string]; // the part of the day a night went through
  unread?: string; // lines of the record a night could not read (gone through again next night)
  limited?: string; // what a night left out, and why (a backlog of more than a week)
  said?: string; // the words a beat delivered
  note?: string; // what became of Dreaming's note at this beat: told, unverified, unknown, kept, refused, stale
  tokens?: { in?: number; out?: number; cached?: number }; // what a beat read and wrote, as its model counted it
  commit?: string; // the one step in your Life folder's history that holds what it wrote
  morning?: string; // what became of Dreaming's note: told, unverified, unknown, kept, stale
  morning_at?: string;
  result?: string; // what a night run (sleep, dreaming) handed back
};
export type Reminder = {
  id: string;
  what: string;
  when: string;
  repeat: string;
  paused: boolean;
  zone?: string; // kept in a named zone ("Europe/Paris"); none: it follows this Mac
  history: Run[];
};
export type Routine = {
  id: string;
  name: string;
  region: string;
  does: string;
  sign: string;
  on: boolean;
  runs_on: string; // 'mind': the conscious mind itself
  effort: string;
  prompt: string;
  every_minutes?: number;
  awake_from?: string;
  awake_to?: string;
  at?: string;
  running: boolean; // it runs: the heartbeat on its beat, sleep and dreaming every night (brain/night.py)
  next: string; // its next beat, when it runs and is on
  // a night routine this minute: waiting (and why), running (and where), or refused (its time is inside your day)
  // (held: a night held by a run Light cannot confirm; Clear asks both local xPerfect instances first, brain/night.py)
  now?: {
    state?: 'waiting' | 'running' | 'refused';
    why?: string;
    route?: string;
    since?: string;
    held?: boolean;
  };
  history: Run[]; // what its last beats did
};
export type Scheduling = {
  yours: Reminder[];
  earlier: Run[]; // moments that came once and are gone
  clock: 'xperfect' | 'light'; // who keeps the time now
  builtin: Routine[];
  zone?: string; // (on a phone: this Mac's own, whose hours the built-in ones keep)
  repeats: { id: string; name: string }[];
  every: number[];
};

type Answer<T> = { ok: boolean; why?: string; warning?: string; state?: T; added?: string };

type Told = { asked: number; state: unknown };
const underWay = new Map<string, { asked: number; told: Promise<Told> }>();
const SHARED = 2000; // ms
const UNREAD = 'It could not be read. Is Viventium AI running?';

function read(page: string, phone: boolean, before?: Promise<Told>, failed?: () => void) {
  const asked = Date.now();
  let waiting = true;
  const own = askPage(page, phone)
    .then((reply) => (reply.ok ? reply.json() : Promise.reject(new Error())))
    .then((state) => ({ asked, state }));
  const told: Promise<Told> = Promise.any(before ? [before, own] : [own]).finally(() => {
    waiting = false;
    if (underWay.get(page)?.told === told) underWay.delete(page);
  });
  if (before) for (const one of [before, own]) one.catch(() => waiting && failed?.());
  underWay.set(page, { asked, told });
  return told;
}

// A page opened while it is being read takes that read, never one begun before a choice of theirs. Once that one fails, or
// is no longer young, the page, still open, reads for itself. With both under way one that fails is said at once (failed),
// and the first good answer is shown all the same.
export function readOnce(
  page: string,
  phone: boolean,
  open: () => boolean,
  failed: () => void
): Promise<Told> {
  const now = underWay.get(page);
  if (!now || chosenSince(now.asked)) return read(page, phone);
  return new Promise((tell, fail) => {
    let before: Promise<Told> | undefined = now.told;
    const own = new Promise<void>((begin) => {
      const old = setTimeout(begin, Math.max(0, now.asked + SHARED - Date.now()));
      const over = () => {
        before = undefined;
        begin();
      };
      now.told.then(tell, over).then(() => clearTimeout(old));
    });
    own.then(() => (open() ? read(page, phone, before, failed) : now.told)).then(tell, fail);
  });
}

async function prepare(page: string) {
  if (recall(page) || underWay.has(page)) return;
  const told = await read(page, false).catch(() => null); // (the page reads for itself when it opens)
  if (told && !recall(page) && !chosenSince(told.asked)) remember(page, told.state);
}

export function readAhead() {
  return Promise.all(['prompts', 'memory', 'scheduling', 'subconscious'].map(prepare));
}

// (what was said, thought, held in mind or handed back; all else of a page is no words of theirs)
const THEIRS = ['words', 'said', 'holds', 'result'];
const withoutTheirs = <T>(state: T): T =>
  JSON.parse(JSON.stringify(state, (name, value) => (THEIRS.includes(name) ? null : value)));

// A page's state, live. A change shows at once, saves itself, and is put back with a plain reason if it
// cannot be kept. The page looks again now and then (a reminder may have come due meanwhile).
export function useKept<T>(
  page: 'subconscious' | 'scheduling' | 'memory' | 'prompts',
  follow?: (state: T) => string | undefined
) {
  const here = useOnPhone();
  const phone = !!here;
  const rests = !!here && (here.offline || here.covered); // (a phone's Mac does not answer, or another page is over it)
  const covered = !!here?.covered;
  const [state, setState] = useState<T | null>(() => recall<T>(page)); // (what it last showed, at once)
  const at = useRef(toldAt(page)); // (when the Mac told it)
  const offline = !!here?.offline;
  const [old, setOld] = useState(() => offline && Date.now() - at.current > OLD);
  useEffect(() => {
    if (!offline || old) return; // (once old, only what the Mac tells anew is drawn again)
    const timer = setTimeout(() => setOld(true), Math.max(0, at.current + OLD - Date.now()));
    return () => clearTimeout(timer);
  }, [offline, old]);
  const drawn = useMemo(() => (old && state ? withoutTheirs(state) : state), [old, state]);
  const [told, setTold] = useState<{ text: string; about?: string }>({ text: '' });
  const [saved, setSaved] = useState(0);
  const shown = useRef(state);
  const base = useRef(state); // (as it stood before the changes now on their way)
  useEffect(() => {
    shown.current = state;
    remember(page, state);
  }, [page, state]);
  const queue = useRef<Promise<unknown>>(Promise.resolve());
  const pending = useRef(0);
  // A poll started before a save can finish after it, including after a permission was revoked.
  const reading = useRef(false);
  const retry = useRef(false);
  const readSequence = useRef(0);
  const accepted = useRef(0);
  const again = useRef<ReturnType<typeof setTimeout> | null>(null);
  const open = useRef(true);

  useEffect(() => {
    if (!told.text || covered) return; // (said under another page: it stands until it could be read)
    const timer = setTimeout(() => setTold({ text: '' }), 7000);
    return () => clearTimeout(timer);
  }, [told, covered]);

  const look = useCallback(
    async function readPage() {
      if (pending.current || reading.current) return;
      reading.current = true;
      const read = ++readSequence.current;
      const failed = () => {
        reading.current = false; // (its next refresh asks again)
        // (what it last showed stays, but never as if current: nothing read since this page opened says so)
        if (!accepted.current) setTold({ text: UNREAD });
      };
      try {
        const { asked, state: answer } = await readOnce(page, phone, () => open.current, failed);
        const fresh = answer as T;
        if (!accepted.current && chosenSince(asked)) {
          // (a change from before this page was left and opened again is on its way: asked once more behind it)
          if (open.current) again.current = setTimeout(() => void readPage(), 1000);
          return;
        }
        if (read <= accepted.current) return;
        accepted.current = read;
        tell(page);
        at.current = toldAt(page);
        setOld(false);
        setState(fresh);
        setTold((was) => (was.text === UNREAD ? { text: '' } : was));
      } catch {
        failed();
      } finally {
        reading.current = false;
        if (retry.current) {
          retry.current = false;
          void readPage();
        }
      }
    },
    [page, phone]
  );

  const soon = useCallback(() => {
    if (reading.current) retry.current = true;
    else void look();
  }, [look]);
  useEffect(() => {
    open.current = true;
    void look();
    // Seen again (a phone's page is kept for hours): at once, not at the next beat below.
    const seen = () => {
      if (!document.hidden) soon();
    };
    document.addEventListener('visibilitychange', seen);
    return () => {
      open.current = false;
      document.removeEventListener('visibilitychange', seen);
      if (again.current) clearTimeout(again.current);
    };
  }, [look, soon]);
  const rested = useRef(false);
  useEffect(() => {
    if (!rests && rested.current) soon(); // (its Mac is back, or nothing stands over it any more)
    rested.current = rests;
  }, [rests, soon]);

  // Only Memory follows a short preparation. A long wait returns to the ordinary pace.
  const stage = state && follow?.(state);
  useEffect(() => {
    if (rests) return;
    const poll = () => {
      if (!document.hidden) return look();
    };
    let again = setInterval(poll, stage ? 2500 : 15000);
    const backoff =
      stage &&
      setTimeout(() => {
        clearInterval(again);
        again = setInterval(poll, 15000);
      }, 30000);
    return () => {
      clearInterval(again);
      if (backoff) clearTimeout(backoff);
    };
  }, [look, stage, rests]);

  const save = useCallback(
    (change: Record<string, unknown>, now?: (s: T) => T) => {
      accepted.current = ++readSequence.current;
      if (!pending.current) base.current = shown.current;
      pending.current += 1;
      const sent = sending();
      const left = recall<T>(page); // (this page may be left before the answer comes)
      if (now && left) remember(page, now(left));
      if (now) setState((had) => (had ? now(had) : had));
      const run = queue.current.then(async (): Promise<Answer<T>> => {
        let answer: Answer<T> = { ok: false };
        try {
          const reply = await askPage(page, phone, change);
          if (reply.ok) answer = await reply.json();
          // (refused, not unheard; a 403 in plain words is another network's door, over once the phone is back)
          else if (reply.status < 500 && (reply.status !== 403 || unpaired(reply)))
            answer.why = 'That could not be saved.';
        } catch {
          /* said below */
        }
        sent();
        pending.current -= 1;
        // (the correction or the reset a notice is about: done, it takes its own notice away and no other)
        const about =
          (change.correct as { passages?: string[] } | undefined)?.passages?.[0] ??
          (change.reset as { id?: string } | undefined)?.id;
        if (answer.ok && answer.state) {
          if (about) setTold((had) => (had.about === about ? { text: '' } : had));
          if (page === 'memory') letGo('brain');
          tell(page);
          at.current = toldAt(page);
          base.current = answer.state;
          if (!pending.current) {
            setOld(false);
            setState(remember(page, answer.state));
          }
          setSaved((n) => n + 1);
          return answer;
        }
        if (page === 'prompts' && change.reset && answer.state) base.current = answer.state;
        if (!change.keep)
          // (a text on Prompts says it in its own place)
          setTold({
            text: [answer.why || 'That could not be saved.', answer.warning]
              .filter(Boolean)
              .join(' '),
            about,
          });
        if (!pending.current) {
          // (never drawn as kept while its Mac cannot say how it stands)
          if (base.current) setState(remember(page, base.current));
          // A read older than this failed save cannot restore its original value.
          if (reading.current) retry.current = true;
          else await look();
        }
        return answer;
      });
      queue.current = run.catch(() => undefined);
      return run;
    },
    [page, phone, look]
  );

  // (old: Memory is their words from top to bottom, so all of it waits for the Mac, as it was left)
  return { state: drawn, old, save, notice: told.text, saved };
}
