'use client';

// Live: her brain, turn by turn, as it really ran. Each turn Light recorded (a call, Chat, Telegram, a heartbeat, a
// Worker's result) is replayed through the regions it went through, in recorded order, with long gaps compressed.
// New records are followed, including a late step of an earlier turn. Hover, click or tap a region for its
// recent results. Nothing here is simulated: a light is a recorded step, and a cortex switched off is never lit.
//
// It starts reliably or says why not: drawn in 3D where the browser can, else (no WebGL 2, a frame that came out black
// even without the glow, a 3D view that did not start, a lost context that did not come back) the same brain flat,
// with a line saying so.
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import dynamic from 'next/dynamic';
import Link from 'next/link';
import {
  ArrowLeft,
  Clock3,
  MessageSquare,
  Phone,
  RotateCcw,
  Send,
  Workflow,
  X,
} from 'lucide-react';
import { Block, defaultRemarkPlugins } from 'streamdown';
import { useOnPhone } from '../../components/on-phone';
import { askPage, pageAt } from '../../lib/api';
import { OLD, letGo, recall, remember } from '../../lib/last';
import {
  COLORS,
  CORE,
  type Cortex,
  GLOW,
  PULSE,
  type Placed,
  type Region,
  type Seen,
  type Signal,
  type Step,
  type Trace,
  activityLabel,
  ago,
  arrivals,
  cortexRegions,
  crowded,
  inferredSources,
  inside,
  linked,
  resultAt,
  schedule,
  stillTold,
  wires as wiresOf,
} from './brain';
import Flat, { flatPlace } from './flat';
import './live.css';
import type { Health, Live } from './scene';

const Scene = dynamic(() => import('./scene'), { ssr: false });

const LOOK = 650; // delay after a successful, visible follow request
const START = 8000; // ms of the tab being seen that the 3D view may take to draw its first frame
const RETURN = 3000; // ms a lost WebGL context may take to come back before the view starts afresh

type Showing = { id: string; upto: number }; // the turn on show, and its last step shown so far
type Why = 'none' | 'black' | 'start' | 'lost';

// Why the plain view is shown, in plain words.
const PLAIN: Record<Why, string> = {
  none: 'This browser cannot draw in 3D, so this is the plain view.',
  black: 'The 3D view could not draw here, so this is the plain view.',
  start: 'The 3D view did not start, so this is the plain view.',
  lost: 'The 3D view stopped, so this is the plain view.',
};

function canDraw(): boolean {
  try {
    const gl = document.createElement('canvas').getContext('webgl2');
    gl?.getExtension('WEBGL_lose_context')?.loseContext(); // (a question only: its context is given back at once)
    return Boolean(gl);
  } catch {
    return false;
  }
}

function median(values: number[]): number {
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[mid] : Math.round((sorted[mid - 1] + sorted[mid]) / 2);
}

function took(ms?: number): string {
  if (ms === undefined) return '';
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(ms < 10000 ? 1 : 0)} s`;
}

function Channel({ trace }: { trace: Trace }) {
  if (trace.kind === 'unknown') return <Workflow />;
  if (trace.kind === 'worker') return <Workflow />;
  if (trace.kind === 'beat' || trace.kind === 'reminder') return <Clock3 />;
  return trace.channel === 'telegram' ? (
    <Send />
  ) : trace.channel === 'typed' ? (
    <MessageSquare />
  ) : (
    <Phone />
  );
}

// Use Chat's Markdown parser, but emit one text node. A recorded reply must never
// load an image, open a link or put a second control inside a turn button.
type Part = { type: string; value?: string; alt?: string; children?: Part[] };
function textOnly() {
  const text = (node: Part): string => {
    if (node.type === 'break') return ' ';
    const block = ['root', 'list', 'listItem', 'blockquote', 'table', 'tableRow'].includes(
      node.type
    );
    return node.value ?? node.alt ?? (node.children ?? []).map(text).join(block ? ' ' : '');
  };
  return (tree: Part) => {
    tree.children = [{ type: 'text', value: text(tree) }];
  };
}

const previewPlugins = [defaultRemarkPlugins.gfm, textOnly];
function ReplyPreview({ source }: { source: string }) {
  return (
    <Block
      content={source}
      index={0}
      shouldParseIncompleteMarkdown={false}
      remarkPlugins={previewPlugins}
      rehypePlugins={[]}
    />
  );
}

type FeelingsIssue = 'incomplete' | 'unavailable';
type Bands = Record<string, { name: string; color: string }>;
const bandsOf = (
  s: { character?: { bands?: { id: string; name: string; color: string }[] } } | null
) => Object.fromEntries((s?.character?.bands ?? []).map((b) => [b.id, b])) as Bands;
const parts = (s: { cortices: Cortex[] } | null) =>
  (s?.cortices ?? []).filter((c) => c.hands_back !== 'working_memory');

export default function LivePage() {
  const phone = useOnPhone();
  const away = !!phone;
  const macAway = !!phone?.offline; // (its Mac does not answer: known before this page's own look gives up)
  // (at once what was read a moment ago, also ahead on a phone; never older: they may have asked to forget it since)
  const read = recall<{ traces: Trace[]; now: number }>('brain');
  const age = read ? Math.abs(Date.now() - read.now * 1000) : OLD;
  const confirmed = useRef(read ? Date.now() - age : 0);
  const [traces, setTraces] = useState(read && age < OLD ? read.traces : null);
  const [heard, setHeard] = useState(false); // (an answer came since this page opened)
  const [skew, setSkew] = useState(0); // the server's clock minus this one, in seconds
  const [failed, setFailed] = useState(false);
  const [feelingsIssue, setFeelingsIssue] = useState<FeelingsIssue>();
  const [cortices, setCortices] = useState(() => parts(recall('subconscious')));
  const [bands, setBands] = useState(() => bandsOf(recall('settings')));
  const [following, setFollowing] = useState(true);
  const [playback, setPlayback] = useState<'step' | 'playing' | 'complete'>('complete');
  const [showing, setShowing] = useState<Showing | null>(null);
  const [hovered, setHovered] = useState<string | null>(null);
  const [picked, setPicked] = useState<string | null>(null);
  const focus = picked ?? hovered;
  const card = useRef<HTMLElement>(null);
  const [draw, setDraw] = useState<'3d' | 'flat' | null>(null);
  const [why, setWhy] = useState<Why | null>(null); // why it is drawn flat
  const [bloom, setBloom] = useState(true);
  const [drawn, setDrawn] = useState(false); // the 3D view's first frames came out right
  const [paused, setPaused] = useState(false); // its WebGL context is lost: the plain view stands in
  const [round, setRound] = useState(0); // a fresh start of the 3D view (a new canvas)
  const [still, setStill] = useState(false);
  const [version, setVersion] = useState(0);
  const [, setTick] = useState(0); // (keeps "2 min ago" true)
  const [flatLit, setFlatLit] = useState<Record<string, { state: string; n: number }>>({});
  const [sparks, setSparks] = useState<{ id: string; from: string; to: string; color: string }[]>(
    []
  );

  // The same interactive map covers a cold start and every retry until the GPU proves it can draw.
  const flat = draw !== '3d' || paused || !drawn;
  const display = useRef({ flat, still });
  const live = useRef<Live>({ lit: new Map(), pulses: [] });
  const labels = useRef<Map<string, HTMLElement>>(new Map());
  const stage = useRef<HTMLDivElement>(null);
  const timers = useRef(new Set<number>());
  const glows = useRef<Map<string, { on: number[]; off: number[] }>>(new Map()); // each name's own lights, on and off
  const queueEnd = useRef(0);
  const played = useRef<Seen | null>(null);
  const losses = useRef<number[]>([]);
  const waiting = useRef<number | null>(null);

  // How it can be drawn here: in 3D (WebGL 2), or flat, still when reduced motion is asked for.
  useEffect(() => {
    const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
    const set = () => setStill(motion.matches);
    set();
    motion.addEventListener('change', set);
    if (canDraw()) setDraw('3d');
    else {
      setDraw('flat');
      setWhy('none');
    }
    return () => motion.removeEventListener('change', set);
  }, []);

  // The 3D view must draw its first frames while the tab is seen; else the plain view, saying so. (A hidden tab draws
  // nothing at all, so only the time it is seen counts.)
  useEffect(() => {
    if (draw !== '3d' || drawn || paused) return;
    let seen = 0;
    let here = false; // (what it is drawn with has arrived, or cannot: a slow way to the Mac is no fault of the view)
    void import('./scene').catch(() => null).then(() => (here = true));
    const watch = setInterval(() => {
      if (document.hidden || !here) return;
      seen += 250;
      if (seen >= START) {
        setDraw('flat');
        setWhy('start');
      }
    }, 250);
    return () => clearInterval(watch);
  }, [draw, drawn, paused, round, bloom]);

  const health = useCallback(
    (said: Health) => {
      if (said === 'drawn') setDrawn(true);
      else if (said === 'black') {
        setDrawn(false);
        if (bloom)
          setBloom(false); // (drawn again without the glow; black again, and it is the plain view)
        else {
          setDraw('flat');
          setWhy('black');
        }
      } else if (said === 'lost') {
        const t = Date.now();
        losses.current = [...losses.current.filter((at) => t - at < 120000), t];
        setPaused(true);
        setDrawn(false);
        if (losses.current.length >= 3) {
          setDraw('flat');
          setWhy('lost');
          return;
        }
        if (waiting.current) clearTimeout(waiting.current);
        waiting.current = window.setTimeout(() => {
          // (it did not come back by itself: a fresh canvas, a fresh context)
          setRound((r) => r + 1);
          setPaused(false);
        }, RETURN);
      } else if (said === 'restored') {
        if (waiting.current) clearTimeout(waiting.current);
        waiting.current = null;
        setRound((r) => r + 1); // (a fresh start: nothing of the lost context is trusted)
        setPaused(false);
      }
    },
    [bloom]
  );
  useEffect(
    () => () => {
      if (waiting.current) clearTimeout(waiting.current);
    },
    []
  );

  // The cortices as the Subconscious page has them, and Feelings' band colours: once.
  useEffect(() => {
    askPage('subconscious', away)
      .then((r) => (r.ok ? r.json() : null))
      .then((s) => s && setCortices(parts(s)))
      .catch(() => {});
    if (recall('settings')) return; // (their colours are here)
    fetch(away ? '/api/token/settings' : '/api/settings', { cache: 'no-store' })
      .then((r) => (r.ok ? r.json() : null))
      .then((s) => setBands(bandsOf(s)))
      .catch(() => {});
  }, [away]);

  // Keep at most one request in flight. A replay is a fixed snapshot: it asks on, not as often, only
  // for what they asked to forget meanwhile (stillTold). The first check after returning to the
  // window is immediate, with no background polling while the view is hidden.
  useEffect(() => {
    let revision: string | null = null;
    let snapshot = true;
    let current: AbortController | null = null;
    let next: number;
    let expiry: number;
    const expire = () => {
      clearTimeout(expiry);
      if (!confirmed.current) return;
      const left = OLD - Math.abs(Date.now() - confirmed.current);
      if (left > 0) {
        expiry = window.setTimeout(expire, left);
        return;
      }
      confirmed.current = 0;
      revision = null; // The next answer must include the words again.
      snapshot = true;
      letGo('brain');
      setTraces(null);
      setHeard(false);
      setFailed(true);
    };
    const confirm = () => {
      confirmed.current = Date.now();
      expire();
    };
    const look = async () => {
      if (document.hidden || current) return;
      const controller = new AbortController();
      current = controller;
      const timeout = window.setTimeout(() => controller.abort(), away ? 20000 : 5000);
      let delay = away || !following ? 2000 : LOOK; // (on a phone's way, not as often)
      try {
        const reply = await fetch(pageAt('brain', away), {
          cache: 'no-store',
          signal: controller.signal,
          headers: revision ? { 'X-Brain-Revision': revision } : undefined,
        });
        if (!reply.ok) throw new Error();
        if (reply.status === 204 && !revision) return;
        if (reply.status !== 204) {
          const data = (await reply.json()) as {
            traces: Trace[];
            feelingsIssue?: FeelingsIssue;
            now: number;
            revision: string | null;
          };
          if (current !== controller) return;
          if (!following) {
            revision = data.revision;
            remember('brain', data);
            setTraces((held) => held && stillTold(held, data.traces));
            confirm();
            return;
          }
          if (snapshot) played.current = null;
          snapshot = false;
          revision = data.revision;
          setFeelingsIssue(data.feelingsIssue);
          if (data.feelingsIssue === 'unavailable') delay = 2200;
          setTraces(data.traces);
          remember('brain', data);
          setSkew(data.now - Date.now() / 1000);
        }
        if (current === controller) {
          confirm();
          setFailed(false);
          setHeard(true);
        }
      } catch {
        if (current === controller && following) setFailed(true);
        delay = 2200;
      } finally {
        clearTimeout(timeout);
        if (current === controller) {
          current = null;
          next = window.setTimeout(look, delay);
        }
      }
    };
    const cancel = () => {
      clearTimeout(next);
      current?.abort();
      current = null;
    };
    const visibility = () => {
      cancel();
      expire();
      if (!document.hidden) {
        snapshot = true;
        revision = null;
        void look();
      }
    };
    document.addEventListener('visibilitychange', visibility);
    expire();
    void look();
    return () => {
      cancel();
      clearTimeout(expiry);
      document.removeEventListener('visibilitychange', visibility);
    };
  }, [following, away]);

  const regions: Region[] = useMemo(() => [...CORE, ...cortexRegions(cortices)], [cortices]);
  const byId = useMemo(() => new Map(regions.map((r) => [r.id, r])), [regions]);
  const wires = useMemo(() => wiresOf(regions), [regions]);
  const wired = useMemo(
    () => new Set(wires.flatMap(([a, b]) => [`${a}>${b}`, `${b}>${a}`])),
    [wires]
  );

  const tint = useCallback(
    (step: Step) =>
      step.state === 'error'
        ? COLORS.error
        : step.state === 'warn'
          ? COLORS.warn
          : (step.band && bands[step.band]?.color) || byId.get(step.region)?.color || COLORS.cortex,
    [bands, byId]
  );

  // A region's name lights with it (and goes back), so a light is read in words too.
  // A light of this region still to come stays: only the end of the one before moves. When the steps' timers run
  // late and together (a busy computer), a region's second light would otherwise cancel its first before it shows.
  const glow = useCallback((id: string, state: string, after: number) => {
    const el = labels.current.get(id);
    if (!el) return;
    const had = glows.current.get(id) ?? { on: [], off: [] };
    for (const t of had.off) clearTimeout(t);
    glows.current.set(id, {
      on: [...had.on.slice(-8), window.setTimeout(() => (el.dataset.lit = state), after)],
      off: [
        window.setTimeout(
          () => {
            delete el.dataset.lit;
            // One reset instead of a continuous frame loop in reduced motion.
            if (display.current.still && !display.current.flat) {
              live.current.lit.delete(id);
              setVersion((v) => v + 1);
            }
          },
          after + GLOW * 1000
        ),
      ],
    });
  }, []);

  // Timers can outlive a renderer switch. Send each new step only to the active surface and
  // never restart old flights when the GPU or the motion preference changes.
  useEffect(() => {
    display.current = { flat, still };
    live.current.lit.clear();
    live.current.pulses = [];
    setSparks([]);
    setFlatLit({});
  }, [flat, still]);

  // One step shown: its signals run along their wires, and the region lights as they arrive. A region switched off
  // is never lit, and no signal runs into it. aside: what stands on show stays.
  const fire = useCallback(
    (trace: Trace, i: number, aside = false) => {
      const step = trace.steps[i];
      if (!step) return;
      const t = performance.now() / 1000;
      const color = tint(step);
      const { flat, still } = display.current;
      const region = byId.get(step.region);
      const runs = Boolean(region?.runs);
      const from = still ? [] : inferredSources(trace, i, byId, wired);
      if (!flat)
        for (const s of from)
          live.current.pulses.push({ from: s, to: step.region, start: t, color });
      if (runs) {
        if (!flat)
          live.current.lit.set(step.region, {
            at: from.length ? t + PULSE : t,
            state: step.state,
            pending: !still && !document.hidden,
          });
        glow(step.region, step.state, from.length ? PULSE * 1000 : 0);
      }
      if (!aside) setShowing({ id: trace.id, upto: i });
      setVersion((v) => v + 1);
      if (runs && flat)
        setFlatLit((had) => ({
          ...(still ? {} : had),
          [step.region]: { state: step.state, n: (had[step.region]?.n ?? 0) + 1 },
        }));
      if (flat && from.length) {
        const made = from.map((s) => ({
          id: `${trace.id}:${i}:${s}`,
          from: s,
          to: step.region,
          color,
        }));
        setSparks((had) => [...had.slice(-24), ...made]);
      }
    },
    [byId, tint, wired, glow]
  );

  const stop = useCallback(() => {
    for (const t of timers.current) clearTimeout(t);
    timers.current.clear();
    queueEnd.current = 0;
  }, []);

  // Steps first..last of a turn, after whatever is still to be shown, in recorded order with adjusted timing.
  const enqueue = useCallback(
    (trace: Trace, first: number, last: number, total: number, aside = false) => {
      const plan = schedule({ ...trace, steps: trace.steps.slice(first, last) }, total);
      const base = Math.max(performance.now(), queueEnd.current + 280);
      plan.forEach(({ at }, k) => {
        const when = base + at * 1000;
        const timer = window.setTimeout(() => {
          timers.current.delete(timer);
          fire(trace, first + k, aside);
        }, when - performance.now());
        timers.current.add(timer);
        queueEnd.current = when;
      });
    },
    [fire]
  );

  // A change of playback mode cannot leave delayed signals or labels on another record.
  const clear = useCallback(() => {
    stop();
    live.current.lit.clear();
    live.current.pulses = [];
    for (const { on, off } of glows.current.values())
      for (const t of [...on, ...off]) clearTimeout(t);
    glows.current.clear();
    for (const el of labels.current.values()) delete el.dataset.lit;
    setFlatLit({});
    setSparks([]);
    setVersion((v) => v + 1);
  }, [stop]);

  useEffect(() => {
    const hide = () => {
      if (!document.hidden) return;
      if (following) clear();
      // Keep the selected replay step, but never revive a flight that finished off screen.
      else for (const light of live.current.lit.values()) light.pending = false;
    };
    document.addEventListener('visibilitychange', hide);
    return () => document.removeEventListener('visibilitychange', hide);
  }, [following, clear]);

  const follow = useCallback(() => {
    clear();
    played.current = null;
    setFollowing(true);
  }, [clear]);

  const replay = useCallback(
    (trace: Trace, index?: number) => {
      clear();
      setFollowing(false);
      setPlayback(index !== undefined ? 'step' : trace.steps.length ? 'playing' : 'complete');
      if (index !== undefined) fire(trace, index);
      else {
        setShowing({ id: trace.id, upto: -1 });
        enqueue(trace, 0, trace.steps.length, 4.2);
      }
    },
    [clear, enqueue, fire]
  );

  // Track step identities across all turns. A late result must be shown on its source, even after a newer turn; a step
  // with no known source lights its region alone.
  useEffect(() => {
    if (!following || !traces) return;
    const { seen, fresh } = arrivals(traces, played.current);
    const first = played.current === null;
    played.current = seen;
    const newest = traces.filter(linked).at(-1);
    if (first || (!fresh.length && !newest?.steps.length)) {
      setShowing(newest ? { id: newest.id, upto: newest.steps.length - 1 } : null);
    } else {
      // Keep recorded gaps within each consecutive group. Flattening every batch to 280 ms can replace a region's
      // first light before it is drawn when that region occurs twice in the batch.
      for (let at = 0; at < fresh.length; ) {
        const { trace, i } = fresh[at];
        let end = at + 1;
        while (
          end < fresh.length &&
          fresh[end].trace === trace &&
          fresh[end].i === fresh[end - 1].i + 1
        )
          end++;
        enqueue(trace, i, fresh[end - 1].i + 1, 4.2, !linked(trace));
        at = end;
      }
    }
  }, [traces, following, enqueue]);

  useEffect(() => {
    const pending = glows.current;
    return () => {
      stop();
      for (const { on, off } of pending.values()) for (const t of [...on, ...off]) clearTimeout(t);
    };
  }, [stop]);

  // Position the interactive labels before the first paint and the WebGL capability check.
  useLayoutEffect(() => {
    if (!flat || !stage.current) return;
    const box = stage.current;
    const place = () => {
      const at = flatPlace(regions, box.clientWidth, box.clientHeight);
      const placed: Placed[] = [];
      let holder: HTMLElement | null = null;
      for (const [id, { label, ball }] of Object.entries(at)) {
        const el = labels.current.get(id);
        if (!el) continue;
        const x = inside(label[0], el.offsetWidth, box.clientWidth);
        el.style.transform = `translate(${x}px, ${label[1]}px)`;
        el.dataset.ball = ball.join(' ');
        placed.push({
          id,
          x,
          y: label[1] + 7 + el.offsetHeight / 2,
          w: el.offsetWidth,
          h: el.offsetHeight,
          ball,
        });
        holder = el.parentElement;
      }
      if (holder) holder.dataset.tight = String(crowded(placed)); // (as in 3D: too small for every name)
    };
    place();
    const watch = new ResizeObserver(place);
    watch.observe(box);
    return () => watch.disconnect();
  }, [flat, regions]);

  const dismiss = useCallback(() => {
    if (picked && card.current?.contains(document.activeElement))
      labels.current.get(picked)?.focus({ preventScroll: true });
    setPicked(null);
    setHovered(null);
  }, [picked]);

  useEffect(() => {
    if (!focus) return;
    const escape = (e: KeyboardEvent) => {
      if (e.key !== 'Escape' || e.isComposing) return;
      if (e.target !== document.body && !(e.target instanceof Element && e.target.closest('.vlx')))
        return;
      e.preventDefault(); // Dismiss the card before the Mac toolbar navigates away.
      dismiss();
    };
    const clock = setInterval(() => {
      if (!document.hidden) setTick((t) => t + 1);
    }, 10000);
    window.addEventListener('keydown', escape, true);
    return () => {
      clearInterval(clock);
      window.removeEventListener('keydown', escape, true);
    };
  }, [dismiss, focus]);

  function pick(id: string | null, keyboard = false) {
    if (!id || picked === id) return dismiss();
    setPicked(id);
    if (keyboard) requestAnimationFrame(() => card.current?.focus({ preventScroll: true }));
  }

  // A history entry points to an exact step. Never jump by label or by time.
  function inspect(id: string, index: number) {
    const trace = traces?.find((t) => t.id === id);
    if (!trace) return;
    replay(trace, index);
    const region = trace.steps[index].region;
    setPicked(byId.has(region) ? region : null);
    setHovered(null);
    if (card.current) card.current.scrollTop = 0;
  }

  // What a pointer or a finger is on, in 3D and flat alike, from where each region's sphere shows (its name says:
  // data-ball, centre and radius) and where its name is: inside a sphere, the nearest one; else on a name that is
  // shown; else the nearest sphere within 22 px (a 44 px target: a cortex is small on a phone). Names let the pointer
  // through (on a phone a name can lie over a small cortex behind it); a key opens them (they are buttons).
  const under = useCallback(
    (e: React.PointerEvent | React.MouseEvent): string | null | undefined => {
      if (!stage.current || (e.target as Element).closest('.vlx-card')) return undefined;
      const box = stage.current.getBoundingClientRect();
      const x = e.clientX - box.left;
      const y = e.clientY - box.top;
      let inside: string | null = null;
      let near: string | null = null;
      let named: string | null = null;
      let a = Infinity;
      let b = Infinity;
      for (const [id, el] of labels.current) {
        const [cx, cy, r] = (el.dataset.ball ?? '').split(' ').map(Number);
        const d = Math.hypot(x - cx, y - cy);
        if (d <= r && d < a) [inside, a] = [id, d];
        if (d <= Math.max(r * 1.25, 22) && d < b) [near, b] = [id, d];
        const name = el.querySelector('b')?.getBoundingClientRect();
        const style = getComputedStyle(el);
        if (name && style.visibility !== 'hidden' && style.opacity !== '0') {
          const [l, t] = [name.left - box.left, name.top - box.top];
          if (x >= l - 4 && x <= l + name.width + 4 && y >= t - 3 && y <= t + name.height + 3)
            named = id;
        }
      }
      return inside ?? named ?? near;
    },
    []
  );
  const shownTrace =
    showing && traces?.find((t) => t.id === showing.id || t.replyTrace === showing.id);
  const shownLabel = shownTrace && activityLabel(shownTrace);
  useEffect(() => {
    if (!following && showing && !shownTrace) follow(); // (it was forgotten meanwhile)
  }, [following, showing, shownTrace, follow]);
  const upto =
    shownTrace && showing?.id !== shownTrace.id
      ? shownTrace.steps.length - 1
      : (showing?.upto ?? -1);
  const cursor = Math.max(0, Math.min(upto, (shownTrace?.steps.length ?? 0) - 1));
  // A scrubbed or finished step stays readable after the one-shot light settles.
  // Opening Live or returning from a hidden window never lights old activity.
  const selection = useMemo<Signal | null>(() => {
    const step = shownTrace?.steps[upto];
    if (following || !shownTrace || !step || !byId.get(step.region)?.runs) return null;
    return {
      from: inferredSources(shownTrace, upto, byId, wired),
      to: step.region,
      color: tint(step),
    };
  }, [following, shownTrace, upto, byId, wired, tint]);
  const pathLabel = selection?.from.length
    ? selection.from.map((id) => byId.get(id)?.name).join(' + ') +
      ' → ' +
      byId.get(selection.to)?.name
    : null;
  useEffect(() => {
    if (following || playback !== 'playing' || !shownTrace || upto < shownTrace.steps.length - 1)
      return;
    const settled = window.setTimeout(() => setPlayback('complete'), (GLOW + PULSE) * 1000);
    return () => window.clearTimeout(settled);
  }, [following, playback, shownTrace, upto]);

  const spoke = shownTrace ? shownTrace.steps.findIndex((s) => s.region === 'voice') : -1;
  const now = Date.now() / 1000 + skew;

  // A region's recent history, across every turn this page has: newest last.
  const history = useMemo(() => {
    const out = new Map<string, (Step & { trace: string; words: string; index: number })[]>();
    for (const trace of traces ?? []) {
      for (const [index, step] of trace.steps.entries()) {
        const list = out.get(step.region) ?? [];
        list.push({ ...step, index, trace: trace.id, words: trace.words });
        out.set(step.region, list);
      }
    }
    for (const list of out.values()) list.sort((a, b) => a.at - b.at);
    return out;
  }, [traces]);

  const region = focus ? byId.get(focus) : undefined;
  const past = focus ? (history.get(focus) ?? []).slice(-24) : [];
  const latest = past[past.length - 1];
  const selected =
    !following && shownTrace && focus ? resultAt(shownTrace, focus, upto) : undefined;
  const results =
    selected && (selected.trace !== latest?.trace || selected.index !== latest.index)
      ? [selected, latest]
      : [latest];
  const timed = past.flatMap((s) => (s.took !== undefined ? [s.took] : [])); // (a bar's height: how long it took)
  const slowest = Math.max(1, ...timed);

  return (
    <div className="vlx">
      {phone && (
        <button type="button" className="vlx-back" data-phone="true" onClick={phone.back}>
          <ArrowLeft />
          {phone.from}
        </button>
      )}
      <header className="vlx-top">
        {!phone && (
          <Link href="/settings/subconscious" className="vlx-back">
            <ArrowLeft />
            Subconscious
          </Link>
        )}
        <div className="vlx-head">
          <h1 className="vlx-title">{following ? 'Live' : 'Replay'}</h1>
          <span
            className="vlx-state"
            role="status"
            data-on={following && !failed && !macAway && heard}
          >
            <i aria-hidden="true" />
            {following
              ? failed || macAway
                ? 'Reconnecting'
                : heard
                  ? 'Following recorded turns'
                  : ''
              : playback === 'step'
                ? 'Inspecting a recorded step'
                : playback === 'complete'
                  ? 'Replay complete'
                  : 'Replaying a turn'}
          </span>
          {pathLabel && (
            <span
              className="vlx-path"
              title={pathLabel}
              style={{
                flex: '1 1 0',
                minWidth: 0,
                overflow: 'hidden',
                textOverflow: 'ellipsis',
                whiteSpace: 'nowrap',
                color: 'var(--vlx-soft)',
                fontSize: 13.5,
              }}
            >
              Inferred · {pathLabel}
            </span>
          )}
        </div>
        <p className="vlx-lede">Choose a region or a step to inspect it.</p>
      </header>

      <div className="vlx-body">
        <section
          ref={stage}
          className="vlx-stage"
          aria-label="Viventium AI's brain, region by region"
          data-draw={flat ? 'flat' : (draw ?? '')}
          data-drawn={drawn && !flat}
          data-bloom={bloom}
          data-pointing={Boolean(hovered)}
          onPointerLeave={() => setHovered(null)}
          onPointerMove={(e) => {
            if (e.pointerType === 'touch') return; // (a finger has no hover: a tap left one behind, over the next tap)
            const id = under(e);
            if (id !== undefined) setHovered((had) => (had === id ? had : id));
          }}
          onClick={(e) => {
            const id = under(e);
            if (id !== undefined) pick(id);
          }}
        >
          {draw === '3d' && (
            <Scene
              key={round}
              regions={regions}
              wires={wires}
              selection={selection}
              live={live}
              labels={flat ? null : labels}
              version={version}
              hovered={hovered}
              picked={picked}
              still={still}
              bloom={bloom}
              onHealth={health}
            />
          )}
          {flat && (
            <div className="vlx-plain" data-over={draw === '3d'}>
              <Flat
                regions={regions}
                wires={wires}
                selection={selection}
                lit={flatLit}
                sparks={sparks}
                hovered={hovered}
                picked={picked}
                still={still}
              />
            </div>
          )}

          <div className="vlx-labels">
            {regions.map((r) => (
              <button
                type="button"
                key={r.id}
                ref={(el) => {
                  if (el) labels.current.set(r.id, el);
                  else labels.current.delete(r.id);
                }}
                className="vlx-label"
                data-core={CORE.some((c) => c.id === r.id)}
                data-runs={r.runs}
                data-focus={focus === r.id}
                aria-pressed={picked === r.id}
                aria-label={`${r.name} · ${r.part}${r.runs ? '' : ' · Off'}`}
                title={`${r.name} · ${r.runs ? 'Show history' : 'Off'}`}
                style={{ ['--glow' as string]: r.runs ? r.color : 'transparent' }}
                onClick={(e) => {
                  e.stopPropagation();
                  pick(r.id, e.detail === 0);
                }}
                onFocus={() => {
                  setPicked(null);
                  setHovered(r.id);
                }}
                onBlur={() => setHovered(null)}
              >
                <b style={{ color: r.runs ? undefined : 'var(--vlx-quiet)' }}>{r.name}</b>
                <small>{r.part}</small>
              </button>
            ))}
          </div>

          {shownTrace && (
            <div className="vlx-words" key={shownTrace.id}>
              <span className="vlx-who">{shownLabel?.source}</span>
              <p title={shownLabel?.title}>{shownTrace.words}</p>
            </div>
          )}
          {shownTrace &&
            (shownTrace.reply || shownTrace.voiceOutcome === 'lost') &&
            (spoke >= 0 ? upto >= spoke : upto >= shownTrace.steps.length - 1) && (
              <div className="vlx-reply" key={`${shownTrace.id}:reply`}>
                <span className="vlx-who">
                  {shownTrace.voiceOutcome === 'interrupted'
                    ? 'Voice · Interrupted'
                    : 'Viventium AI'}
                </span>
                <p>
                  {shownTrace.voiceOutcome === 'lost' ? (
                    'Interrupted before a reply was recorded'
                  ) : (
                    <ReplyPreview source={shownTrace.replyMarkdown ?? shownTrace.reply} />
                  )}
                </p>
              </div>
            )}

          {flat && why && <p className="vlx-plain-note">{PLAIN[why]}</p>}
          {paused && draw === '3d' && <p className="vlx-plain-note">{PLAIN.lost}</p>}

          {region && (
            <aside
              key={region.id}
              ref={card}
              className="vlx-card"
              data-left={region.at[0] > 0}
              data-upper={region.at[1] < 0}
              data-pinned={!!picked}
              tabIndex={-1}
              aria-label={region.name + ' history'}
              aria-live="polite"
            >
              {picked && (
                <button
                  type="button"
                  className="vlx-close"
                  aria-label="Close history"
                  onClick={dismiss}
                >
                  <X size={16} />
                </button>
              )}
              <span
                className="vlx-dot"
                style={{ background: region.runs ? region.color : 'var(--vlx-quiet)' }}
              />
              <h2>{region.name}</h2>
              <span className="vlx-part">{region.part}</span>
              {!region.runs ? (
                <p className="vlx-none">
                  Switched off on the Subconscious page: it does not run, and is never lit here.
                </p>
              ) : latest ? (
                <>
                  {!following && !selected && (
                    <p className="vlx-none">No step here yet in this replay.</p>
                  )}
                  {results.map((result, i) => (
                    <div key={i} data-replay={i === 0 && !!selected}>
                      <div className="vlx-cap">
                        {i === 0 && selected
                          ? 'This turn · step ' + (selected.index + 1)
                          : 'Latest · all turns'}
                      </div>
                      <p className="vlx-part">{result.words}</p>
                      <div className={result === latest ? 'vlx-last' : 'vlx-selected'}>
                        {result.full ? (
                          <blockquote className="vlx-full">{result.full}</blockquote>
                        ) : (
                          result.what
                        )}
                        <em>
                          {[
                            result.late && 'Late',
                            took(result.took),
                            result.where,
                            ago(now - result.at),
                          ]
                            .filter(Boolean)
                            .join(' · ')}
                        </em>
                      </div>
                    </div>
                  ))}
                  <span className="vlx-cap">
                    All turns · last {past.length}
                    {timed.length > 1 && ` · median ${took(median(timed))}`}
                  </span>
                  <div className="vlx-strip" data-timed={timed.length > 0}>
                    {past.map((s, i) => (
                      <i
                        key={`${s.trace}:${i}`}
                        title={`${s.what}${s.late ? ' · Late' : ''}${s.took !== undefined ? ` · ${took(s.took)}` : ''} · ${s.words} · ${ago(now - s.at)}`}
                        data-state={s.state}
                        style={{
                          background: s.state === 'quiet' ? undefined : tint(s),
                          height:
                            timed.length && s.took !== undefined
                              ? `${4 + 24 * Math.min(1, s.took / slowest)}px`
                              : undefined,
                        }}
                      />
                    ))}
                  </div>
                  <ol className="vlx-history">
                    {past
                      .slice(-5)
                      .reverse()
                      .map((s) => (
                        <li key={`${s.trace}:${s.index}`} data-state={s.state}>
                          <button
                            type="button"
                            tabIndex={picked ? 0 : -1}
                            title={s.full ?? s.what}
                            aria-current={
                              selected?.trace === s.trace && selected.index === s.index
                                ? 'step'
                                : undefined
                            }
                            onClick={() => inspect(s.trace, s.index)}
                          >
                            <i style={{ background: s.state === 'quiet' ? undefined : tint(s) }} />
                            <span>
                              {s.full ?? s.what}
                              <small>{s.words}</small>
                            </span>
                            <em>
                              {s.late && <b className="vlx-late">Late · </b>}
                              {s.took !== undefined ? `${took(s.took)} · ` : ''}
                              {ago(now - s.at)}
                            </em>
                          </button>
                        </li>
                      ))}
                  </ol>
                </>
              ) : (
                <p className="vlx-none">Nothing yet in the turns this page has.</p>
              )}
            </aside>
          )}

          <div className="vlx-legend" aria-hidden="true">
            <span>
              <i style={{ background: '#ffffff' }} />
              acted
            </span>
            <span>
              <i data-quiet="true" />
              quiet
            </span>
            <span>
              <i style={{ background: COLORS.warn }} />
              warning
            </span>
            <span>
              <i style={{ background: COLORS.error }} />
              failed
            </span>
          </div>
        </section>

        <section className="vlx-talk" aria-label="Turns">
          <div className="vlx-talk-head">
            <h2>Turns</h2>
            <div className="vlx-talk-do">
              {shownTrace && shownTrace.steps.length > 0 && (
                <button
                  type="button"
                  className="vlx-again"
                  title={`Replay · ${shownLabel?.title}`}
                  onClick={() => replay(shownTrace)}
                >
                  <RotateCcw aria-hidden="true" />
                  Replay
                </button>
              )}
              {!following && (
                <button
                  type="button"
                  className="vlx-follow"
                  title="Return to the latest recorded activity"
                  onClick={follow}
                >
                  Follow live
                </button>
              )}
            </div>
          </div>
          {shownTrace && shownTrace.steps.length > 1 && (
            <label className="vlx-seek">
              <span>
                {!following ? 'Step' : 'Recorded'} {Math.max(0, upto + 1)} /{' '}
                {shownTrace.steps.length}
              </span>
              <input
                type="range"
                min="1"
                max={shownTrace.steps.length}
                value={cursor + 1}
                aria-label="Inspect recorded step"
                title="Move through the recorded steps"
                aria-valuetext={`Step ${cursor + 1} of ${shownTrace.steps.length} · ${shownTrace.steps[cursor].what}`}
                onChange={(e) => replay(shownTrace, e.currentTarget.valueAsNumber - 1)}
              />
            </label>
          )}
          {failed && following && (
            <p className="vlx-none" role="status">
              {traces
                ? 'Showing the last saved view.'
                : 'It could not be read. Is Viventium AI running?'}
            </p>
          )}
          {!failed && feelingsIssue && (
            <p className="vlx-none" role="status">
              {feelingsIssue === 'incomplete'
                ? 'Some Feelings history could not be read.'
                : 'Feelings history is unavailable right now.'}
            </p>
          )}
          {traces && !failed && !feelingsIssue && !traces.length && (
            <p className="vlx-none">
              No activity yet. Send a message or start a call to see the recorded steps here.
            </p>
          )}
          <ol className="vlx-turns">
            {[...(traces ?? [])].reverse().map((trace, index) => {
              const on = trace.id === shownTrace?.id;
              const label = activityLabel(trace);
              const answer = trace.reply || trace.voiceOutcome ? `vlx-answer-${index}` : undefined;
              return (
                <li key={trace.id} data-on={on} data-kind={trace.kind}>
                  <button
                    type="button"
                    className="vlx-turn"
                    aria-label={label.title}
                    aria-describedby={answer}
                    title={label.title}
                    aria-pressed={on}
                    onClick={() => replay(trace)}
                  >
                    <span className="vlx-turn-head">
                      <Channel trace={trace} />
                      <span>{label.when}</span>
                      {(trace.kind === 'unknown' || trace.kind === 'worker') && (
                        <span>{label.source}</span>
                      )}
                    </span>
                    <span className="vlx-turn-words">{trace.words}</span>
                    {(trace.reply || trace.voiceOutcome) && (
                      <span id={answer} className="vlx-turn-reply" title={trace.reply || undefined}>
                        {trace.voiceOutcome === 'interrupted' && 'Interrupted · '}
                        {trace.voiceOutcome === 'lost' ? (
                          'Interrupted before a reply was recorded'
                        ) : (
                          <ReplyPreview source={trace.replyMarkdown ?? trace.reply} />
                        )}
                      </span>
                    )}
                  </button>
                  {on && (
                    <ol className="vlx-steps">
                      {trace.steps.map((step, i) => (
                        <li
                          key={i}
                          data-done={i <= upto}
                          data-now={i === upto}
                          data-late={Boolean(step.late)}
                        >
                          <button
                            type="button"
                            className="vlx-step"
                            onClick={() => inspect(trace.id, i)}
                            aria-current={i === upto ? 'step' : undefined}
                            title={step.full ?? step.what}
                          >
                            <i style={{ background: tint(step) }} data-state={step.state} />
                            <span className="vlx-step-where">
                              {byId.get(step.region)?.name ?? step.region}
                            </span>
                            <span
                              className="vlx-step-what"
                              data-detail={Boolean(step.detail)}
                              title={step.full ?? step.what}
                            >
                              {step.detail ?? step.what}
                            </span>
                            <span className="vlx-step-when">
                              {step.late && <b className="vlx-late">Late · </b>}+
                              {(step.at - trace.start).toFixed(1)} s
                              {step.took !== undefined && <small>took {took(step.took)}</small>}
                            </span>
                          </button>
                        </li>
                      ))}
                    </ol>
                  )}
                </li>
              );
            })}
          </ol>
        </section>
      </div>
    </div>
  );
}
