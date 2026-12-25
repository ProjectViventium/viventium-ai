'use client';

import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { useTheme } from 'next-themes';
import {
  AudioLines,
  Check,
  ChevronDown,
  CloudRain,
  Ear,
  Flame,
  Heart,
  Laugh,
  Moon,
  Orbit,
  Plus,
  Square,
  Sun,
  Zap,
} from 'lucide-react';
import { type FaceSize, readFaceSize, saveFaceSize } from '@/components/app/conversation-state';
import { prepareArt } from '@/lib/soul-art';
import { SOUL_BODIES, type SoulBody, holdFace, takeAway, useSoulBody } from '@/lib/soul-choice';
import { soulView } from '@/lib/soul-signals';
import { isSheet } from '@/lib/soul/art-format.js';
import { catalog } from '@/lib/soul/bodies/catalog.js';
import type { Settings } from '../lib/api';
import type { Save } from './choices';
import { Segmented } from './glass';
import './soul-choice.css';

type Standing = HTMLCanvasElement & {
  portrait?: (into: HTMLCanvasElement, body: SoulBody, art?: string) => boolean;
};
type Preview = Awaited<ReturnType<typeof import('@/lib/soul/presence').mount>>;
const feelings = [
  ['love', 'Love', Heart],
  ['laugh', 'Laugh', Laugh],
  ['surprise', 'Surprise', Orbit],
  ['energized', 'Energy', Sun],
  ['sad', 'Sad', CloudRain],
  ['angry', 'Anger', Flame],
  ['stressed', 'Stress', Zap],
  ['tired', 'Tired', Moon],
] as const;
const samples = [
  ['listening', 'Listening', Ear],
  ['speaking', 'Talking', AudioLines],
  ...feelings,
] as const;
type Sample = (typeof samples)[number][0];

// A silhouette for each choice. Only the large preview needs a graphics context.
function Shape({ body }: { body: SoulBody }) {
  const entry: { path?: string; name: string } = catalog[body];
  return (
    <svg
      viewBox="-24 -24 48 48"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.3"
      strokeLinecap="round"
      aria-hidden
    >
      {entry.path && <path d={entry.path} strokeLinejoin="round" />}
      {body === 'field' &&
        Array.from({ length: 8 }, (_, n) => (
          <ellipse
            key={n}
            rx="19"
            ry="11"
            transform={'rotate(' + n * 22.5 + ')'}
            strokeDasharray="0.6 2.7"
          />
        ))}
      {body === 'filament' &&
        Array.from({ length: 4 }, (_, n) => (
          <g key={n} transform={'translate(' + (n * 3 - 4.5) + ' 0)'} strokeWidth=".85">
            <path d="M0 -19C-19 -1 19 1 0 19M0 -19C19 -1 -19 1 0 19" />
            {n === 2 && <circle cx="-5.4" cy="-10" r="1.6" fill="currentColor" />}
          </g>
        ))}
      {body === 'dot' && (
        <>
          <circle r="15" strokeWidth=".8" opacity=".4" />
          <circle r="10" fill="currentColor" />
          <path d="M-5 -3q1-3 5-3" stroke="var(--select-ink)" opacity=".8" />
        </>
      )}
      {body === 'face' && (
        <>
          <rect x="-17" y="-14" width="34" height="28" rx="13" />
          <path d="M-6 -4v5m12-5v5" strokeWidth="3.5" />
          <path d="M-4 6Q0 9 4 6" />
        </>
      )}
      {body === 'brain' && (
        <g>
          <path d="M-16 8C-22 6-19-2-15-6C-11-13-7-12-3-15C4-17 13-13 17-7C22 0 18 3 13 3C10 8 3 9-3 6C-8 4-12 7-16 8Z" />
          <path d="M-15 8C-14 15-7 15-3 9L-2 7M-12 11L-6 8M-3 11L-4 16L-1 17L3 8M-11 2C-9-4-2-2 2-5C7-8 11-6 14-4M-5-3Q-1-11 6-10M-5-3Q2 1 6 0Q10-1 13 3" />
          <path d="M-13-1L-10-6L-4-9" strokeDasharray="0.5 2.5" />
          <circle cx="-5" cy="-3" r="1.5" fill="currentColor" stroke="none" />
          <circle cx="6" cy="0" r="1.4" fill="currentColor" stroke="none" />
        </g>
      )}
      {body === 'tree' && (
        <>
          <path d="M-9 18Q0 16 0 7V-15M9 18Q0 16 0 7M0 1L-11-11M0 5L13-10M0-6L7-14M-6-6l-1-8M6-2l9-1M0 8l-13-9" />
          <path
            d="M-18 1Q-21-8-13-11Q-10-18-1-18Q8-20 12-13Q20-10 18 0Q14 7 7 6M-17 3l6 3"
            strokeDasharray=".5 3"
            strokeWidth="2.6"
          />
        </>
      )}
    </svg>
  );
}

// How much of the conversation's window the face takes. This window keeps it, as the conversation's own page does.
export function SoulSize() {
  const [size, setSize] = useState<FaceSize>(readFaceSize);
  return (
    <div className="vs-soul-size">
      <span>Size in the conversation</span>
      <Segmented<FaceSize>
        label="Size in the conversation"
        size="sm"
        value={size}
        options={[
          { id: 'auto', name: 'Auto' },
          { id: 'large', name: 'Large' },
          { id: 'small', name: 'Small' },
        ]}
        onChange={(next) => {
          setSize(next);
          saveFaceSize(next);
        }}
      />
    </div>
  );
}

export function SoulChoice({ settings, save }: { settings: Settings; save: Save }) {
  const [body, choose, art] = useSoulBody();
  const picker = useRef<HTMLInputElement>(null);
  const [error, setError] = useState('');
  const [guide, setGuide] = useState(false);
  const [busy, setBusy] = useState(false);
  const request = useRef(0);
  useEffect(
    () => () => {
      request.current++;
    },
    [body, art]
  );

  async function changeArt(file?: File) {
    const id = ++request.current;
    setError('');
    setBusy(true);
    try {
      const pixels = file ? await prepareArt(file) : '';
      if (request.current !== id || !(await save({ art: pixels }))) return;
      if (!pixels) takeAway();
      setGuide(false);
      setFailed(false);
    } catch (e) {
      if (request.current === id) setError(e instanceof Error ? e.message : 'Try another image.');
    } finally {
      setBusy(false);
    }
  }

  const { resolvedTheme } = useTheme();
  const theme = resolvedTheme === 'light' ? 'light' : 'dark';
  const name = useId();
  const host = useRef<HTMLDivElement>(null);
  const ready = useRef<ReturnType<Preview['setBody']> | undefined>(undefined);
  const [view, setView] = useState<Preview>();
  const [failed, setFailed] = useState(false);
  const [take, play] = useState<{ id: Sample }>();
  const playing = take?.id;
  const latest = useRef({ body, theme, art, bands: soulView(settings).bands });
  latest.current = { body, theme, art, bands: soulView(settings).bands };
  const still = useRef<HTMLCanvasElement>(null);
  // Her picture at once, as she stands in the conversation behind this page. Her own face here takes its place.
  useLayoutEffect(() => {
    const { body, art } = latest.current;
    const talk = document.querySelector<Standing>('.vx-room canvas[data-body]');
    if (talk?.portrait?.(still.current!, body, art)) still.current!.dataset.there = '';
  }, []);

  useEffect(() => {
    if (failed) return;
    const box = host.current!;
    let gone = false;
    const lifetime = new AbortController();
    const fail = () => {
      if (gone) return;
      play(undefined);
      setView(undefined);
      setFailed(true);
    };
    // The face loads once it is in view, after the settings are drawn: a visit straight to Voice or Accounts needs none.
    const observer = new IntersectionObserver((entries) => {
      if (!entries[entries.length - 1].isIntersecting) return;
      observer.disconnect();
      import('@/lib/soul/presence')
        .then(async ({ mount }) => {
          if (gone) return;
          const face = await mount(box, {
            ...latest.current,
            signal: lifetime.signal,
            onFailed: fail,
          });
          if (gone || !face.ok) return face.destroy();
          setView(face);
        })
        .catch(fail);
    });
    observer.observe(box);
    return () => {
      gone = true;
      observer.disconnect();
      lifetime.abort();
    };
  }, [failed]);

  useEffect(() => {
    ready.current = view?.setBody(body, art);
  }, [view, body, art]);
  useEffect(() => {
    view?.setTheme(theme);
  }, [view, theme]);
  useEffect(() => {
    if (!take || !view) return;
    // Start the clock once the chosen face can draw, even on a cold asset load.
    let cancelled = false;
    let stop: (() => void) | undefined;
    let timer: number | undefined;
    void ready.current?.then(() => {
      if (cancelled || !view.ok) return;
      stop = view.rehearse(take.id, body);
      timer = window.setTimeout(() => play(undefined), view.durationOf(take.id) * 1000);
    });
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
      stop?.();
    };
  }, [take, view, body, art]);
  useEffect(() => {
    if (!playing) view?.update({ bands: soulView(settings).bands });
  }, [view, playing, settings]);

  return (
    <div className="vs-soul-choice">
      <div
        className="vs-soul-stage"
        role={failed ? 'status' : 'img'}
        aria-label={
          failed
            ? undefined
            : catalog[body].name +
              (playing ? ', previewing ' + samples.find(([id]) => id === playing)?.[1] : ' preview')
        }
        ref={host}
      >
        {failed ? (
          'Preview unavailable.'
        ) : (
          <canvas ref={still} className="vs-soul-still" aria-hidden />
        )}
      </div>
      <div className="vs-soul-controls">
        <input
          hidden
          ref={picker}
          type="file"
          accept="image/png,image/jpeg,image/webp"
          onChange={(event) => {
            const file = event.currentTarget.files?.[0];
            event.currentTarget.value = '';
            if (file) void changeArt(file);
          }}
        />
        <div className="vs-soul-forms">
          <div role="radiogroup" aria-label="Soulface">
            {SOUL_BODIES.filter((id) => id !== 'art' || art).map((id) => (
              <label key={id}>
                <input
                  type="radio"
                  name={name}
                  checked={id === body}
                  onChange={() => {
                    setError('');
                    delete still.current?.dataset.there; // (another face was chosen: the picture of the old one goes)
                    choose(id);
                    holdFace(
                      save({ face: id }, (s) => ({
                        ...s,
                        presence: { ...s.presence, face: id },
                      }))
                    );
                    setFailed(false);
                  }}
                />
                {id === 'art' ? (
                  <span
                    className="vs-soul-art"
                    data-sheet={art && isSheet(art)}
                    aria-hidden
                    style={{ backgroundImage: `url("${art}")` }}
                  />
                ) : (
                  <Shape body={id} />
                )}
                {catalog[id].name}
                {id === body && <Check aria-hidden size={14} strokeWidth={2.4} />}
              </label>
            ))}
          </div>
          {!art && (
            <button
              className="vs-soul-add"
              type="button"
              disabled={busy}
              onClick={() => picker.current?.click()}
              title="PNG, JPEG, WebP or a nine-pose .soul.png · Kept on your Mac"
            >
              <Plus aria-hidden strokeWidth={1.2} />
              {busy ? 'Opening…' : 'Add art'}
            </button>
          )}
        </div>
        {body === 'art' && (
          <div className="vs-soul-manage">
            <span>{art && isSheet(art) ? '9 poses · On your Mac' : 'On your Mac'}</span>
            <button type="button" disabled={busy} onClick={() => picker.current?.click()}>
              Replace art
            </button>
            <button type="button" disabled={busy} onClick={() => void changeArt()}>
              Remove art
            </button>
          </div>
        )}
        {error && (
          <div role="alert" className="vs-soul-error">
            {error}
          </div>
        )}
        {!failed && (
          <div className="vs-soul-rehearsal" role="group" aria-label="Preview animations">
            <div className="vs-soul-preview-row">
              <span className="vs-sub">
                {playing === 'listening' || playing === 'speaking'
                  ? 'Silent preview'
                  : playing
                    ? 'Tap again to replay'
                    : 'Preview animations'}
              </span>
              {!playing ? (
                <button type="button" aria-expanded={guide} onClick={() => setGuide(!guide)}>
                  Art guide <ChevronDown size={14} aria-hidden />
                </button>
              ) : (
                <button type="button" onClick={() => play(undefined)} aria-label="Stop preview">
                  <Square size={11} fill="currentColor" aria-hidden />
                  Stop
                </button>
              )}
            </div>
            {guide && !playing && (
              <div className="vs-soul-guide">
                <div>
                  Choose a PNG, JPEG or WebP to make it move. Your art stays on your Mac and its
                  paired phones.
                </div>
                <div>
                  For changing expressions, draw nine poses in a square grid. Save as{' '}
                  <strong>friend.soul.png</strong>.
                </div>
                <ol>
                  <li>Rest</li>
                  {feelings.map(([id, label]) => (
                    <li key={id}>{label}</li>
                  ))}
                </ol>
                <span>Up to 30 MB and 8192 pixels per side.</span>
              </div>
            )}
            {samples.map(([id, label, Icon]) => (
              <button
                key={id}
                type="button"
                data-voice={id === 'listening' || id === 'speaking' || undefined}
                aria-pressed={id === playing}
                onClick={() => {
                  setGuide(false);
                  play({ id });
                }}
                title={id === playing ? 'Play again' : undefined}
              >
                <Icon aria-hidden size={15} />
                {label}
              </button>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
