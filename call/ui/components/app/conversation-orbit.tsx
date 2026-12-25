'use client';

import {
  type ButtonHTMLAttributes,
  type ReactNode,
  createContext,
  useContext,
  useEffect,
  useId,
  useRef,
  useState,
} from 'react';
import { createPortal } from 'react-dom';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { ChevronDown, ChevronLeft, ChevronRight, Orbit, Scaling } from 'lucide-react';
import { useSessionContext } from '@livekit/components-react';
import { save } from '@/app/settings/lib/api';
import { Filaments } from '@/components/app/filaments';
import { watchWork } from '@/hooks/use-soul-work';
import { nativePair } from '@/lib/native-call';
import { SOUL_BODIES, type SoulBody, useSoulBody } from '@/lib/soul-choice';
import { catalog } from '@/lib/soul/bodies/catalog.js';
import { type FaceSize, faceSize } from './conversation-state';
import { onThisMac } from './earlier';
import './soul.css';

// Keep the original destinations available after the current items.
const topics = {
  Viventium: [
    ['Soulface', '/settings#soulface'],
    ['Personality', '/settings#personalities'],
    ['Feelings', '/settings#feelings'],
    ['Voice', '/settings#voice'],
    ['Brain', '/settings#brain'],
  ],
  Work: [
    ['Coordinator & workers', '/settings#brain'],
    ['Scheduled work', '/settings/scheduling'],
  ],
  Life: [
    ['Reminders', '/settings/scheduling'],
    ['What I remember', '/settings/memory'],
  ],
  Active: [
    ['Live activity', '/settings/subconscious/live'],
    ['Working Memory', '/settings/subconscious#working-memory'],
  ],
} as const;

type Topic = keyof typeof topics;
// The product's name is said whole; its key stays the short one (the style sheet's data-topic).
const shown = (topic: Topic) => (topic === 'Viventium' ? 'Viventium AI' : topic);

const hint = {
  Viventium: 'Face, voice and mind',
  Work: 'Decisions and results',
  Life: 'Priorities and reminders',
  Active: 'Work in flight',
};
const empty = {
  Work: 'No recent work',
  Life: 'No priorities or reminders yet',
  Active: 'Nothing in flight',
};

type Card = {
  id: string;
  label?: string;
  title: string;
  detail?: string;
  at?: number;
  source?: 'memory' | 'scheduling' | 'active';
};

// No background timer. Refresh an open place on a change of work or return to the app.
function useItems(topic: Topic | undefined, workers: number) {
  const here = usePathname() === '/';
  const { room } = useSessionContext();
  const [snapshot, setSnapshot] = useState<{ topic: Topic; items: Card[] | null }>();
  useEffect(() => {
    if (!here || !topic || topic === 'Viventium') {
      setSnapshot(undefined);
      return;
    }
    let pending: AbortController | undefined;
    function read() {
      pending?.abort();
      if (document.hidden) {
        setSnapshot(undefined);
        return;
      }
      const request = new AbortController();
      pending = request;
      fetch('/api/settings/orbit?topic=' + topic, { cache: 'no-store', signal: request.signal })
        .then((reply) => (reply.ok ? reply.json() : null))
        .catch(() => null)
        .then((items) => {
          if (!request.signal.aborted && topic) setSnapshot({ topic, items });
        });
    }
    read();
    document.addEventListener('visibilitychange', read);
    const stop = topic !== 'Life' && room ? watchWork(room, read) : undefined;
    return () => {
      pending?.abort();
      document.removeEventListener('visibilitychange', read);
      stop?.();
    };
  }, [here, topic, workers, room]);
  return snapshot && snapshot.topic === topic ? snapshot.items : undefined;
}

type Report = { activity: string; workload: number } | null;
const OrbitReport = createContext<(next: Report) => void>(() => undefined);
export const useOrbitReport = () => useContext(OrbitReport);

function Status({ activity }: { activity?: string }) {
  const [word, setWord] = useState('');
  useEffect(() => {
    // (a wait is said above the message box, once it has become one)
    if (!activity || ['present', 'resting', 'waiting'].includes(activity)) {
      setWord('');
      return;
    }
    setWord(activity);
    const timer = window.setTimeout(() => setWord(''), 1800);
    return () => window.clearTimeout(timer);
  }, [activity]);
  return (
    <span className="vx-soul-label">
      <span key={word} data-brief={!!word}>
        {word || 'Viventium AI'}
      </span>
    </span>
  );
}

function WorkerCount({ count }: { count: number }) {
  const label = count === 1 ? '1 active task' : count + ' active tasks';
  return (
    <span className="vx-worker-count" aria-label={label}>
      {count}
    </span>
  );
}

function FaceTap({
  onClick,
  onHold,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { onHold?: () => void }) {
  const down = useRef<{ x: number; y: number; at: number; moved: boolean } | null>(null);
  return (
    <button
      {...props}
      onPointerDown={(e) => {
        if (e.isPrimary && e.button === 0)
          down.current = { x: e.clientX, y: e.clientY, at: e.timeStamp, moved: false };
      }}
      onPointerMove={(e) => {
        // A circle can end exactly where it began. Only a tap should open shortcuts.
        const start = down.current;
        if (e.isPrimary && start && Math.hypot(start.x - e.clientX, start.y - e.clientY) > 9)
          start.moved = true;
      }}
      onPointerLeave={(e) => {
        // Touch releases implicit capture before dispatching a click.
        if (e.isPrimary && e.buttons && down.current) down.current.moved = true;
      }}
      onPointerCancel={() => {
        down.current = null;
      }}
      onClick={(e) => {
        const start = down.current;
        down.current = null;
        if (e.detail && start) {
          if (start.moved || Math.hypot(start.x - e.clientX, start.y - e.clientY) > 9) return;
          if (onHold && e.timeStamp - start.at >= 520) {
            onHold?.();
            return;
          }
        }
        onClick?.(e);
      }}
    />
  );
}

function Destinations({ report }: { report: Report }) {
  const [open, setOpen] = useState<Topic>();
  const [item, select] = useState<string>();
  const items = useItems(open, open === 'Life' ? 0 : (report?.workload ?? 0));
  const detail = items?.find((entry) => entry.id === item);
  const panel = useId();
  const backButton = useRef<HTMLButtonElement>(null);
  const current = useRef<HTMLButtonElement | null>(null);
  const active = useRef<HTMLButtonElement>(null);
  const source = { memory: topics.Life[1], scheduling: topics.Life[0], active: topics.Active[0] };
  const [name, href] = source[detail?.source ?? 'active'];
  function inspect(entry: Card) {
    if (entry.source === 'active') {
      current.current = active.current;
      current.current?.focus();
      go('Active');
    } else select(entry.id);
  }
  function go(topic?: Topic) {
    select(undefined);
    setOpen(topic);
  }
  function back() {
    if (detail) select(undefined);
    else go();
    current.current?.focus();
  }
  useEffect(() => backButton.current?.focus({ preventScroll: true }), [item]);
  return (
    <nav
      className="vx-orbit"
      aria-label="Explore Viventium AI"
      onKeyDown={(event) => {
        if (open && event.key === 'Escape') {
          event.stopPropagation();
          back();
        }
      }}
    >
      {report && (
        <FaceTap
          type="button"
          className="vx-soul-touch"
          aria-label={
            detail ? 'Return one level' : open ? 'Close shortcuts' : 'Open Viventium AI shortcuts'
          }
          title="Hold to go home"
          aria-expanded={!!open}
          aria-controls={open ? panel : undefined}
          onHold={() => go()}
          onClick={(e) => {
            if (open) back();
            else {
              current.current = e.currentTarget;
              go('Viventium');
            }
          }}
        />
      )}
      {(Object.keys(topics) as Topic[]).map((topic) => (
        <button
          type="button"
          key={topic}
          data-topic={topic}
          ref={topic === 'Active' ? active : undefined}
          aria-describedby={panel + topic}
          aria-expanded={open === topic}
          aria-controls={open === topic ? panel : undefined}
          onClick={(event) => {
            current.current = event.currentTarget;
            go(open === topic ? undefined : topic);
          }}
        >
          <i aria-hidden />
          {shown(topic)}
          <span className="vx-dot-hint" id={panel + topic} aria-hidden>
            {hint[topic]}
          </span>
          {topic === 'Active' && !!report?.workload && <WorkerCount count={report.workload} />}
        </button>
      ))}
      {open && (
        <div className="vx-topics" key={open} id={panel} role="group" aria-label={shown(open)}>
          {detail ? (
            <div className="vx-topic-detail">
              <button
                type="button"
                ref={backButton}
                aria-label={'Back to ' + shown(open)}
                onClick={back}
              >
                <ChevronLeft size={17} />
              </button>
              <div tabIndex={0}>
                <strong>{detail.label}</strong>{' '}
                {detail.at && (
                  <time>
                    {new Date(detail.at * 1000).toLocaleString([], {
                      dateStyle: 'medium',
                      timeStyle: 'short',
                    })}
                  </time>
                )}
                <p>{detail.title}</p>
                {detail.detail && <p>{detail.detail}</p>}
              </div>
              <Link href={href} prefetch={false} onClick={() => go()}>
                {name}
                <ChevronRight aria-hidden size={13} />
              </Link>
            </div>
          ) : (
            <>
              {open !== 'Viventium' &&
                (items?.length ? (
                  items.map((entry) => (
                    <button key={entry.id} type="button" onClick={() => inspect(entry)}>
                      {entry.label && <small>{entry.label}</small>}
                      <span>{entry.title}</span>
                    </button>
                  ))
                ) : (
                  <span role="status">
                    {items === undefined
                      ? 'Looking…'
                      : items === null
                        ? 'Could not read ' + open
                        : empty[open]}
                  </span>
                ))}
              {topics[open].map(([label, href]) => (
                <Link key={href} href={href} prefetch={false} onClick={() => go()}>
                  {label}
                  <ChevronRight aria-hidden size={13} />
                </Link>
              ))}
            </>
          )}
        </div>
      )}
    </nav>
  );
}

function PhoneBody() {
  const [body, choose, art] = useSoulBody();
  return (
    <label className="vx-thread-size vx-phone-body">
      <Orbit aria-hidden size={16} />
      <select
        aria-label="Soulface"
        value={body}
        onChange={(e) => {
          const face = e.currentTarget.value as SoulBody;
          choose(face);
          void save({ face }, true);
        }}
      >
        {SOUL_BODIES.filter((id) => id !== 'art' || art).map((id) => (
          <option key={id} value={id}>
            {catalog[id].name}
          </option>
        ))}
      </select>
      <ChevronDown aria-hidden size={13} />
    </label>
  );
}

export function ConversationOrbit({
  toolbar,
  inline = false,
  children,
  hasSettings,
  compact,
  size,
  onSize,
}: {
  children: ReactNode;
  hasSettings: boolean;
  compact: boolean;
  size: FaceSize;
  toolbar?: HTMLElement | null;
  inline?: boolean;
  onSize: (size: FaceSize) => void;
}) {
  const [report, setReport] = useState<Report>(null);
  // (their phone's: in the app's toolbar, or beside the face in the phone's own browser, which has neither that nor Settings.
  // On the Mac the size is chosen in Settings, under Soulface)
  const phoneBrowser = !nativePair() && !onThisMac();
  const sizeMenu = (
    <label className="vx-thread-size" title="Choose a size to keep while chatting">
      <Scaling aria-hidden size={15} />
      <select
        aria-label="Soulface size"
        value={size}
        onChange={(e) => onSize(faceSize(e.currentTarget.value))}
      >
        <option value="auto">Auto</option>
        <option value="large">Large</option>
        <option value="small">Small</option>
      </select>
      <ChevronDown aria-hidden size={13} />
    </label>
  );
  return (
    <div className="vx-stage">
      <Filaments compact />
      <div className="vx-locus">
        <OrbitReport.Provider value={setReport}>{children}</OrbitReport.Provider>
        {hasSettings && !compact && <Destinations report={report} />}
        {!compact && <Status activity={report?.activity} />}
        {compact && !!report?.workload && (
          <span className="vx-active-work">
            <WorkerCount count={report.workload} />
            {report.workload === 1 ? 'task' : 'tasks'}
          </span>
        )}
        {!inline && compact && report && (
          <FaceTap
            className="vx-compact-touch"
            type="button"
            onClick={() => onSize('large')}
            aria-label="Keep Soulface large"
            title="Keep Soulface large"
          />
        )}
      </div>
      {!inline &&
        toolbar &&
        createPortal(
          <div className="vx-phone-faces" role="group" aria-label="Soulface controls">
            <PhoneBody />
            {sizeMenu}
          </div>,
          toolbar
        )}
      {phoneBrowser && !hasSettings && sizeMenu}
    </div>
  );
}
