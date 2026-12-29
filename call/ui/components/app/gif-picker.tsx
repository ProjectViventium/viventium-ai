'use client';

import {
  type CSSProperties,
  type RefObject,
  memo,
  useCallback,
  useEffect,
  useImperativeHandle,
  useLayoutEffect,
  useRef,
  useState,
} from 'react';
import { LoaderCircle } from 'lucide-react';
import { type GifHit, fetchGif, isThumbnail, searchGifs, uniquePosters } from '@/lib/gif-search';
import { isGif, pickedGif } from '@/lib/outbox';
import { drawPoster, gifTitles, posterSampler, viewGif } from './attached-files';

export type FirstGif = { click(): void; focus(): void; cancel(): void; pending(): boolean };
type TileView = 'near' | 'visible' | undefined;
type Posters = (hit: GifHit, pixels: Uint8ClampedArray) => void;

async function reaction(hit: GifHit, blob: Blob) {
  if (blob instanceof File) return blob;
  const suffix = blob.type === 'image/webp' ? '.webp' : '.gif';
  const name = hit.title.replaceAll(/[^\p{L}\p{N} -]/gu, '').trim() || 'GIF';
  const tail = ' · ' + ['GifSnap', hit.source, hit.id].filter(Boolean).join(' ') + suffix;
  const title = Array.from(name)
    .slice(0, Math.min(45, 120 - tail.length))
    .join('');
  const file = new File([blob], title + tail, { type: blob.type });
  // Reject a still in the shared download so a retry can fetch a corrected original.
  await pickedGif(file);
  if (!isGif(file)) throw new Error('This GIF is unavailable. Choose another.');
  gifTitles.set(file, hit.title);
  return file;
}

// Keep the keyboard targets and their geometry. Only nearby tiles keep a canvas,
// image decoder or live download. The picker owns this short-lived cache.
function watchTiles() {
  let sample: ReturnType<typeof posterSampler> | undefined;
  // A reversal can outrun WebKit's next paint. Keep one proportional, motionless
  // frame under recent tiles (at most 512 KiB of pixels per open picker).
  let stills = new Map<HTMLElement, string>();
  // Reuse the tiny encoded frame only for the life of its cached thumbnail.
  const mini = new WeakMap<Blob, Blob>();
  const pending = new Set<HTMLElement>();
  let scratch: HTMLCanvasElement | undefined;
  let generation = 0;
  function drop(tile: HTMLElement) {
    const src = stills.get(tile);
    if (!src) return;
    URL.revokeObjectURL(src);
    tile.style.removeProperty('--poster');
    stills.delete(tile);
  }
  function pin(tile: HTMLElement, blob: Blob) {
    if (stills.size >= 128) drop(stills.keys().next().value!);
    const src = URL.createObjectURL(blob);
    stills.set(tile, src);
    tile.style.setProperty('--poster', `url("${src}")`);
  }
  async function remember(tile: HTMLElement, source: Blob | HTMLCanvasElement) {
    if (stills.has(tile) || pending.has(tile)) return;
    const hit = callbacks.get(tile)?.hit;
    const cached = hit && recent.get(hit);
    const saved = cached && mini.get(cached);
    if (saved) return pin(tile, saved);
    if (pending.size >= 12) return;
    const turn = generation;
    const current = () =>
      callbacks.has(tile) && (source instanceof HTMLCanvasElement || turn === generation);
    pending.add(tile);
    let bitmap: ImageBitmap | undefined;
    try {
      const image =
        source instanceof Blob
          ? (bitmap = await createImageBitmap(source, { resizeWidth: 32 }))
          : source;
      if (!current()) return;
      const canvas = (scratch ??= document.createElement('canvas'));
      const scale = 32 / Math.max(image.width, image.height);
      canvas.width = Math.max(1, Math.round(image.width * scale));
      canvas.height = Math.max(1, Math.round(image.height * scale));
      const ctx = canvas.getContext('2d');
      if (!ctx) return;
      ctx.drawImage(image, 0, 0, canvas.width, canvas.height);
      const blob = await new Promise<Blob | null>((done) => canvas.toBlob(done));
      if (!blob || !current()) return;
      if (cached) mini.set(cached, blob);
      pin(tile, blob);
    } catch {
      // No bitmap support or restricted canvas. The visible preview works independently.
    } finally {
      bitmap?.close();
      pending.delete(tile);
    }
  }
  async function draw(frame: HTMLCanvasElement, url: string, bytes: Blob) {
    const cover = await drawPoster(frame, url, bytes, (sample ??= posterSampler()));
    if (cover && !cover.blank && frame.parentElement) void remember(frame.parentElement, frame);
    return cover;
  }
  type Show = (view: TileView) => void;
  const callbacks = new WeakMap<Element, { hit: GifHit; show: Show }>();
  const recent = new Map<GifHit, Blob>();
  // A tap can follow a preview, or Return can arrive before the first tile paints.
  // Either way the draft takes ownership of the same download.
  type Original = { job: AbortController; data: Promise<File>; chosen: boolean };
  const originals = new WeakMap<GifHit, Original>();
  function original(hit: GifHit, view?: AbortSignal, saved?: Blob) {
    const pending = originals.get(hit);
    if (pending && !pending.job.signal.aborted) {
      if (!view) pending.chosen = true;
      return pending;
    }
    const job = new AbortController();
    const request: Original = {
      job,
      chosen: !view,
      data: (saved
        ? Promise.resolve(saved)
        : fetchGif(hit.gif, job.signal, () => request.chosen)
      ).then((blob) => reaction(hit, blob)),
    };
    originals.set(hit, request);
    function forget() {
      if (originals.get(hit) === request) originals.delete(hit);
    }
    view?.addEventListener(
      'abort',
      () => {
        if (!request.chosen) {
          forget();
          job.abort();
        }
      },
      { once: true }
    );
    void request.data.catch(forget);
    return request;
  }
  // A quick swipe outruns image delivery. Look ahead only for light thumbnails.
  // Keep the canvas window small, even on a long flick.
  const ahead = new Map<GifHit, { job: AbortController; data: Promise<Blob> }>();
  const tried = new WeakSet<GifHit>();
  const near = new Set<Element>();
  const phone = document.documentElement.hasAttribute('data-viv-phone');
  const saver = (navigator as Navigator & { connection?: { saveData?: boolean } }).connection
    ?.saveData;
  // A quick phone swipe can skip the first four rows before the observer runs.
  // Reserve one more screen of stills. Never preload the animated originals.
  const runway = phone && !saver ? 540 : 230;
  let refill = 0,
    back = false;
  let top = 0,
    lastMove = 0,
    lastFlick = -Infinity,
    reach = 20;
  function stop() {
    generation++;
    cancelAnimationFrame(refill);
    refill = 0;
    lastFlick = -Infinity;
    for (const { job } of ahead.values()) job.abort();
    ahead.clear();
  }
  function scroll(y: number) {
    const now = performance.now();
    if (y !== top && y < top !== back) {
      back = !back;
      stop();
      // Evict behind the finger. Never scatter empty tiles across a returning row.
      stills = new Map([...stills].reverse());
    }
    // About one screen in 250 ms, independent of the display refresh rate.
    const speed = (y - top) / Math.max(1, Math.min(64, now - lastMove));
    const fast = Math.abs(speed) > 1.5;
    if (fast) {
      // Three across can cross twice as many rows in a flick. Only run farther
      // ahead for small posters, and only after the person actually scrolls.
      const light = recent.size && bytes / recent.size < 16 * 1024;
      reach = phone && !saver && light && (Math.abs(speed) > 4 || now - lastFlick < 250) ? 60 : 20;
      lastFlick = now;
    }
    lastMove = now;
    top = y;
    // Use the previous edge so the closest posters start before more distant ones.
    if (fast) warm();
    return fast && !back;
  }
  function appended() {
    // Start the newly available posters before the next scroll or observer callback.
    if (performance.now() - lastFlick <= 440) warm();
  }
  function warm() {
    const toward = back ? Node.DOCUMENT_POSITION_PRECEDING : Node.DOCUMENT_POSITION_FOLLOWING;
    let edge: Element | undefined;
    for (const tile of near) {
      if (!edge || edge.compareDocumentPosition(tile) & toward) edge = tile;
    }
    const step = back ? 'previousElementSibling' : 'nextElementSibling';
    let tile = edge?.[step];
    for (let i = 0; tile && i < reach && ahead.size < 12; i++, tile = tile[step]) {
      const target = tile;
      const hit = callbacks.get(tile)?.hit;
      if (!hit) continue;
      const cached = recent.get(hit);
      if (cached && target instanceof HTMLElement) void remember(target, cached);
      if (back || cached || !isThumbnail(hit.still) || tried.has(hit)) continue;
      tried.add(hit);
      const job = new AbortController();
      const data = poster(hit, job.signal, true);
      ahead.set(hit, { job, data });
      const done = (blob?: Blob) => {
        if (ahead.get(hit)?.job !== job) return;
        ahead.delete(hit);
        if (blob && blob.size <= 96 * 1024 && target instanceof HTMLElement && !near.has(target))
          void remember(target, blob);
        if (reach > 20 && blob && !refill)
          refill = requestAnimationFrame(() => {
            refill = 0;
            appended();
          });
      };
      void data.then(done, () => done());
    }
  }
  let bytes = 0;
  async function poster(hit: GifHit, signal: AbortSignal, early = false): Promise<Blob> {
    const pending = ahead.get(hit);
    if (pending) {
      ahead.delete(hit);
      signal.addEventListener('abort', () => pending.job.abort(), { once: true });
      return pending.data;
    }
    const saved = recent.get(hit);
    const data =
      hit.still === hit.gif
        ? original(hit, signal, saved).data
        : (saved ?? fetchGif(hit.still, signal, early ? 'ahead' : 'preview'));
    if (saved) {
      recent.delete(hit);
      recent.set(hit, saved);
      return data;
    }
    const blob = await data;
    // Keep more small posters, within the same 3 MiB per search.
    if (!signal.aborted && (early || blob.size <= 96 * 1024)) {
      while (bytes + blob.size > 3 * 1024 * 1024 || recent.size >= 256) {
        const [key, oldest] = recent.entries().next().value!;
        recent.delete(key);
        bytes -= oldest.size;
      }
      recent.set(hit, blob);
      bytes += blob.size;
    }
    return blob;
  }
  let playing: ((active: boolean) => void) | undefined;
  function play(show: (active: boolean) => void) {
    if (playing === show) return;
    playing?.(false);
    playing = show;
    playing(true);
  }
  // Return follows the first readable tile, even while the keyboard stays in the field.
  // Watch the actual viewport separately from the larger prefetch area.
  const visible = new Map<Element, number>();
  let current: Element | undefined;
  let announce: number | undefined;
  function highlight(entries: IntersectionObserverEntry[]) {
    for (const { target, intersectionRatio } of entries) {
      if (!callbacks.has(target)) continue;
      if (intersectionRatio > 0) visible.set(target, Math.min(intersectionRatio, 0.6));
      else visible.delete(target);
      display(target);
    }
    let best: Element | undefined;
    let score = 0;
    for (const [tile, ratio] of visible) {
      if (ratio < score) continue;
      if (
        ratio === score &&
        best &&
        best.compareDocumentPosition(tile) & Node.DOCUMENT_POSITION_FOLLOWING
      )
        continue;
      score = ratio;
      best = tile;
    }
    if (best === current) return;
    const hint = (best ?? current)?.closest('.vx-catalog')?.querySelector('[aria-live="polite"]');
    current?.removeAttribute('data-first');
    current = best;
    current?.setAttribute('data-first', '');
    // Read the settled Return target once, without talking over a flick or moving focus.
    clearTimeout(announce);
    if (hint) hint.textContent = '';
    if (current && hint) {
      announce = window.setTimeout(() => {
        if (
          current?.matches(':enabled') &&
          document.activeElement?.matches('textarea, input[type="search"]')
        )
          hint.textContent = `Return picks ${current.getAttribute('aria-label')}.`;
      }, 240);
    }
  }
  let observer: IntersectionObserver;
  let viewport: IntersectionObserver;
  function display(target: Element) {
    const tile = callbacks.get(target);
    if (!tile) return;
    if (visible.has(target)) tile.show('visible');
    else tile.show(near.has(target) && isThumbnail(tile.hit.still) ? 'near' : undefined);
  }
  function observe(tile: HTMLElement, hit: GifHit, show: Show) {
    const root = tile.closest('.vx-catalog');
    observer ??= new IntersectionObserver(
      (entries) => {
        for (const { target, isIntersecting } of entries) {
          if (!callbacks.has(target)) continue;
          if (isIntersecting) near.add(target);
          else near.delete(target);
          display(target);
        }
        appended();
      },
      { root, rootMargin: `160px 0px ${runway}px` }
    );
    viewport ??= new IntersectionObserver(highlight, {
      root,
      threshold: [0, 0.01, 0.25, 0.5, 0.6],
    });
    callbacks.set(tile, { hit, show });
    observer.observe(tile);
    viewport.observe(tile);
    return () => {
      observer.unobserve(tile);
      viewport.unobserve(tile);
      callbacks.delete(tile);
      drop(tile);
      near.delete(tile);
      if (visible.delete(tile) && tile === current) highlight([]);
    };
  }
  return {
    observe,
    play,
    poster,
    draw,
    original,
    scroll,
    appended,
    stop,
    runway,
    lead: () => (reach > 20 ? 2160 : 1380),
  };
}

// Reserve each row before its images arrive. Tall and wide GIFs share one
// height, leaving the text inside the frame. Only the phone uses three across.
function rowShare(items: GifHit[], i: number) {
  const at = i - (i % 3);
  const ratio = (n: number) => items[n]?.aspect ?? 1;
  return ratio(i) / (ratio(at) + ratio(at + 1) + ratio(at + 2));
}

const Tile = memo(function Tile({
  watch,
  hit,
  share,
  posters,
  motion,
  loading,
  first,
  pick,
}: {
  watch: ReturnType<typeof watchTiles>;
  hit: GifHit;
  share: number;
  posters: RefObject<Posters | null>;
  motion: boolean;
  loading: string;
  first: boolean;
  pick: (hit: GifHit) => void;
}) {
  const ref = useRef<HTMLButtonElement>(null);
  const [view, show] = useState<TileView>();
  const [active, play] = useState(false);
  useLayoutEffect(() => {
    if (first) watch.play(play);
    return watch.observe(ref.current!, hit, show);
  }, [watch, first, hit]);
  const activate = () => motion && watch.play(play);
  return (
    <button
      ref={ref}
      className="vx-gif-hit"
      style={{ flexGrow: hit.aspect, aspectRatio: hit.aspect, '--share': share } as CSSProperties}
      type="button"
      disabled={!!loading}
      aria-label={hit.title}
      aria-busy={loading === hit.id}
      onPointerMove={(e) => {
        // Scrolling moves tiles under a stationary pointer. That isn't a request for motion.
        if (e.pointerType === 'mouse' && (e.movementX || e.movementY)) activate();
      }}
      onFocus={activate}
      onClick={() => pick(hit)}
    >
      {/* A selected tile owns its download even if the person scrolls away and back. */}
      {(view || loading === hit.id) && (
        <Preview
          hit={hit}
          active={active}
          motion={view === 'visible' && motion && (!loading || loading === hit.id)}
          posters={posters}
          watch={watch}
        />
      )}
      {loading === hit.id && (
        <LoaderCircle aria-label="Adding GIF" className="animate-spin motion-reduce:animate-none" />
      )}
    </button>
  );
});

// Show a tiny poster first. Only the active tile asks for motion. Some posters are animations themselves.
function Preview({
  hit,
  active,
  motion,
  posters,
  watch,
}: {
  hit: GifHit;
  active: boolean;
  motion: boolean;
  posters: RefObject<Posters | null>;
  watch: ReturnType<typeof watchTiles>;
}) {
  const image = useRef<HTMLImageElement>(null);
  const frame = useRef<HTMLCanvasElement>(null);
  const [lost, setLost] = useState(false);
  const [original, setOriginal] = useState('');
  useEffect(() => {
    const still = frame.current!;
    const job = new AbortController();
    let preview: ReturnType<typeof viewGif> | undefined;
    async function show() {
      const blob = await watch.poster(hit, job.signal);
      if (job.signal.aborted) return;
      preview = viewGif(blob);
      const { url } = preview;
      const cover = await watch.draw(still, url, blob);
      if (job.signal.aborted) return;
      if (hit.still === hit.gif) setOriginal(url);
      if (cover) {
        posters.current?.(hit, cover.pixels);
        if (cover.blank) setLost(true);
      }
    }
    void show().catch(() => {
      if (!job.signal.aborted) setLost(true);
    });
    return () => {
      job.abort();
      preview?.release();
    };
  }, [hit, posters, watch]);
  const playing = motion && (active || (lost && !!original));
  useEffect(() => {
    const el = image.current!;
    if (!playing || hit.still === hit.gif) return;
    const job = new AbortController();
    let animation: ReturnType<typeof viewGif> | undefined;
    const timer = setTimeout(
      () =>
        void watch
          .original(hit, job.signal)
          .data.then((blob) => {
            if (job.signal.aborted) return;
            animation = viewGif(blob);
            el.src = animation.url;
          })
          .catch(() => {}),
      140
    );
    return () => {
      clearTimeout(timer);
      job.abort();
      el.removeAttribute('src');
      animation?.release();
    };
  }, [playing, hit, watch]);
  return (
    <>
      <canvas ref={frame} aria-hidden />
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img alt="" ref={image} src={playing && original ? original : undefined} hidden={!playing} />
      {lost && <span>{hit.title}</span>}
    </>
  );
}

// Keyed by the explicit query. When a person closes, edits or starts a new search, drop all work for the old one.
export function GifPicker({
  query,
  motion,
  inline,
  first,
  choose,
  caption,
  back,
}: {
  query: string;
  motion: boolean;
  inline: boolean;
  first: RefObject<FirstGif | null>;
  choose: (file: File) => void;
  caption: (error?: string) => void;
  back: () => void;
}) {
  const [watch] = useState(watchTiles);
  const seen = useRef(new Set<string>());
  const continuation = useRef<number | null>(null);
  const [result, setResult] = useState<Awaited<ReturnType<typeof searchGifs>>>();
  const [error, setError] = useState('');
  const [failure, setFailure] = useState('');
  const [fetching, setFetching] = useState(false);
  const [loading, setLoading] = useState('');
  const posters = useRef<Posters | null>(null);
  const catalog = useRef<HTMLDivElement>(null);
  const end = useRef<HTMLDivElement>(null);
  const advance = useRef<(() => void) | null>(null);
  const follow = useRef(false);
  const retry = useRef<HTMLButtonElement>(null);
  const resume = useRef<number | null>(null);
  const top = () => {
    const box = catalog.current;
    return box?.querySelector<HTMLButtonElement>(
      box.scrollTop > 0 ? '.vx-gif-hit[data-first]' : '.vx-gif-hit'
    );
  };
  const queued = useRef(false);
  const choice = useRef<AbortController | null>(null);
  // Never move the grid under a finger or a keyboard selection.
  function freeze() {
    posters.current = null;
  }
  useImperativeHandle(first, () => ({
    click() {
      if (!result && !failure) {
        queued.current = true;
        caption();
      } else top()?.click();
    },
    focus() {
      top()?.focus();
    },
    pending() {
      return queued.current || !!choice.current;
    },
    cancel() {
      queued.current = false;
      choice.current?.abort();
      choice.current = null;
      setLoading('');
    },
  }));
  const next = result ? result.next : 0;
  useLayoutEffect(() => watch.appended(), [watch, result]);
  useLayoutEffect(() => {
    if (next === null || failure || loading) return;
    const work = new AbortController();
    const { signal } = work;
    async function more(offset: number) {
      try {
        const fetchAt = (at: number) => searchGifs(query, at, signal, seen.current);
        let batch = await fetchAt(continuation.current ?? offset);
        // Bound a repeating feed without declaring an end or refetching the same results.
        for (let n = 1; !batch.items.length && batch.next !== null; n++) {
          continuation.current = batch.next;
          if (n >= 6) throw new Error('Couldn’t load fresh GIFs.');
          batch = await fetchAt(batch.next);
        }
        if (signal.aborted) return;
        continuation.current = null;
        if (offset === 0) {
          const compare = uniquePosters(batch.items);
          posters.current = (hit, pixels) => {
            const items = compare(hit, pixels);
            if (items) setResult({ ...batch, items });
          };
          setResult(batch);
        } else {
          freeze();
          setResult((before) => {
            const at = before!.items.length;
            const items = before!.items.concat(batch.items);
            // Honour the space already reserved beside a tile under a finger.
            const columns = document.documentElement.hasAttribute('data-viv-phone') ? 3 : 2;
            for (let i = at; i % columns && i < items.length; ++i)
              items[i] = { ...items[i], aspect: undefined };
            return { items, next: batch.next };
          });
        }
      } catch (e) {
        if (!signal.aborted) setFailure((e as Error).message);
      } finally {
        if (!signal.aborted && offset) setFetching(false);
      }
    }
    if (next === 0) {
      const timer = setTimeout(() => void more(0), query || inline ? 160 : 0);
      return () => {
        clearTimeout(timer);
        work.abort();
      };
    }
    // Fetch metadata ahead of the thumbnails. Re-arm only after this batch settles.
    const load = () => {
      if (advance.current !== load) return;
      advance.current = null;
      observer.disconnect();
      setFetching(true);
      void more(next);
    };
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting) load();
      },
      { root: catalog.current, rootMargin: `0px 0px ${Math.max(320, watch.runway)}px` }
    );
    advance.current = load;
    observer.observe(end.current!);
    // One more small batch can be needed while the first is in flight. Bound
    // this to one continuation per flick, even if the service filters a page.
    if (follow.current) {
      follow.current = false;
      const box = catalog.current!;
      if (box.scrollHeight - box.clientHeight - box.scrollTop <= watch.lead()) load();
    }
    return () => {
      advance.current = null;
      observer.disconnect();
      work.abort();
    };
  }, [query, next, inline, failure, loading, watch]);
  useLayoutEffect(() => {
    return () => {
      freeze();
      watch.stop();
      queued.current = false;
      choice.current?.abort();
      choice.current = null;
    };
  }, [watch]);
  // A deliberate Return during the search consumes just this response, including failure or empty.
  useLayoutEffect(() => {
    const box = catalog.current!;
    if (resume.current !== null) {
      const target = box.querySelectorAll<HTMLButtonElement>('.vx-gif-hit')[resume.current];
      if (document.activeElement !== box) resume.current = null;
      else if (target || failure || result?.next === null) {
        resume.current = null;
        const to =
          target ?? retry.current ?? box.querySelector<HTMLButtonElement>('.vx-gif-hit:last-child');
        if (to) to.focus();
        else back();
      }
    }
    if (queued.current && (result || failure)) {
      queued.current = false;
      const button = top();
      if (button) button.click();
      else caption(failure || 'No matches. Try a different reaction.');
    }
  }, [result, failure, caption, back]);

  const pick = useCallback(
    async (hit: GifHit) => {
      if (choice.current) return;
      window.vivFeedback?.('snap');
      caption();
      freeze();
      watch.stop();
      const original = watch.original(hit);
      choice.current = original.job;
      const { signal } = choice.current;
      setError('');
      setFetching(false);
      setLoading(hit.id);
      try {
        const file = await original.data;
        if (!signal.aborted) choose(file);
      } catch (e) {
        if (!signal.aborted) {
          choice.current = null;
          setLoading('');
          setError((e as Error).message);
          caption((e as Error).message);
        }
      }
    },
    [caption, choose, watch]
  );
  return (
    <div
      className="vx-catalog"
      ref={catalog}
      tabIndex={-1}
      onScroll={(event) => {
        freeze();
        const box = event.currentTarget;
        if (loading || failure) return;
        const fast = watch.scroll(box.scrollTop);
        follow.current =
          fast && box.scrollHeight - box.clientHeight - box.scrollTop <= watch.lead();
        if (follow.current) advance.current?.();
      }}
      onPointerDownCapture={freeze}
      onFocusCapture={freeze}
    >
      {!loading && <span className="sr-only" aria-live="polite" aria-atomic="true" />}
      {error && (
        <p className="vx-gif-error" role="status">
          {error}
        </p>
      )}
      {!failure && !result && (
        <div role="status" aria-label="Searching GifSnap" className="vx-gif-grid">
          {[1, 2, 3, 4, 5, 6].map((i) => (
            <i key={i} />
          ))}
        </div>
      )}
      {result && !result.items.length && <p role="status">No matches. Try a different reaction.</p>}
      {result && (
        <div
          className="vx-gif-grid"
          onKeyDown={(e) => {
            const columns = document.documentElement.hasAttribute('data-viv-phone') ? 3 : 2;
            const step = { ArrowUp: -columns, ArrowDown: columns, ArrowLeft: -1, ArrowRight: 1 }[
              e.key
            ];
            if (!step || e.altKey || e.metaKey || e.ctrlKey) return;
            const buttons = [...e.currentTarget.querySelectorAll('button')];
            const at = buttons.indexOf(e.target as HTMLButtonElement);
            if (at < 0) return;
            e.preventDefault();
            if (step === -columns && at < columns) back();
            else if (buttons[at + step]) buttons[at + step].focus();
            else if (step > 0 && failure) retry.current?.focus();
            else if (step > 0 && next !== null) {
              resume.current = at + step;
              catalog.current?.focus({ preventScroll: true });
              end.current?.scrollIntoView({ block: 'nearest' });
            }
          }}
        >
          {result.items.map((hit, i) => (
            <Tile
              key={hit.id}
              watch={watch}
              hit={hit}
              share={rowShare(result.items, i)}
              first={i === 0}
              motion={motion}
              posters={posters}
              loading={loading}
              pick={pick}
            />
          ))}
        </div>
      )}
      {failure ? (
        <p role="status">
          {failure}
          <button
            ref={retry}
            type="button"
            disabled={!!loading}
            onClick={(e) => {
              if (!e.detail) {
                resume.current = result?.items.length ?? 0;
                catalog.current?.focus({ preventScroll: true });
              }
              setFailure('');
            }}
          >
            Try again
          </button>
        </p>
      ) : result && next !== null && !loading ? (
        <div className="vx-gif-tail" ref={end} role="status">
          {fetching && (
            <LoaderCircle
              aria-label="Loading more GIFs"
              size={17}
              className="animate-spin motion-reduce:animate-none"
            />
          )}
        </div>
      ) : null}
    </div>
  );
}
