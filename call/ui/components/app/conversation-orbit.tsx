'use client';

import {
  type ButtonHTMLAttributes,
  type ReactNode,
  type SyntheticEvent,
  createContext,
  useCallback,
  useContext,
  useEffect,
  useId,
  useRef,
  useState,
} from 'react';
import { createPortal } from 'react-dom';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import {
  AppWindow,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Globe,
  Monitor,
  MousePointerClick,
  Orbit,
  Scaling,
} from 'lucide-react';
import { useSessionContext } from '@livekit/components-react';
import { save } from '@/app/settings/lib/api';
import { watchWork } from '@/hooks/use-soul-work';
import { nativePair } from '@/lib/native-call';
import { SOUL_BODIES, type SoulBody, useSoulBody } from '@/lib/soul-choice';
import { catalog } from '@/lib/soul/bodies/catalog.js';
import { ACTIVITIES } from '@/lib/soul/state.js';
import { type FaceSize, faceSize, faceSizes } from './conversation-state';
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

const privacy = 'x-apple.systempreferences:com.apple.preference.security?Privacy_';
const access = {
  accessibility: [MousePointerClick, 'Accessibility', privacy + 'Accessibility'],
  screen: [Monitor, 'Screen Recording', privacy + 'ScreenCapture'],
  browser: [Globe, 'Add extension', 'https://chromewebstore.google.com/detail/'],
  desktop: [AppWindow, 'Get the app', 'https://chatgpt.com/download/'],
} as const;

type Card = {
  id: string;
  label?: string;
  title: string;
  detail?: string;
  at?: number;
  harness?: 'claude-code' | 'codex-cli';
  source?:
    | keyof typeof access
    | 'accounts-claude-code'
    | 'accounts-grok-build'
    | 'accounts-codex-cli'
    | 'memory'
    | 'scheduling'
    | 'active'
    | 'accounts'
    | 'workers'
    | 'connect';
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
  if (!word) return null;
  return (
    <span className="vx-soul-label">
      <span key={word} data-brief>
        {word}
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
  onPress,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  onHold?: () => void;
  onPress?: (face: HTMLButtonElement) => void;
}) {
  const down = useRef<{ x: number; y: number; at: number; used: boolean } | null>(null);
  const press = useRef<number | undefined>(undefined);
  const cancel = () => clearTimeout(press.current);
  const consume = () => {
    if (down.current) down.current.used = true;
  };
  const menu = onPress && !nativePair();
  const openMenu = (e: SyntheticEvent<HTMLButtonElement>) => {
    if (!onPress) return;
    e.preventDefault();
    cancel();
    consume();
    onPress(e.currentTarget);
  };
  useEffect(() => cancel, []);
  return (
    <button
      type="button"
      onContextMenu={openMenu}
      {...props}
      aria-haspopup={menu ? 'menu' : undefined}
      onKeyDown={(e) => {
        if (menu && (e.key === 'ContextMenu' || (e.shiftKey && e.key === 'F10'))) openMenu(e);
      }}
      onPointerDown={(e) => {
        cancel();
        if (!e.isPrimary || e.button !== 0) return;
        // (a press that put the menu away has done its work: soul-options.tsx)
        const start = { x: e.clientX, y: e.clientY, at: e.timeStamp, used: e.defaultPrevented };
        down.current = start;
        if (!onPress || onHold || start.used) return;
        const face = e.currentTarget;
        press.current = window.setTimeout(() => {
          if (down.current === start && !start.used && face.isConnected && !document.hidden) {
            consume(); // Releasing the button also sends a click.
            onPress(face);
          }
        }, 430);
      }}
      onPointerUp={cancel}
      onPointerMove={(e) => {
        // A circle can end exactly where it began. Only a tap should open shortcuts.
        const start = down.current;
        if (e.isPrimary && start && Math.hypot(start.x - e.clientX, start.y - e.clientY) > 9)
          consume();
      }}
      onPointerLeave={(e) => {
        // Touch releases implicit capture before dispatching a click.
        if (e.isPrimary && e.buttons) consume();
      }}
      onPointerCancel={() => {
        cancel();
        down.current = null;
      }}
      onClick={(e) => {
        const start = down.current;
        down.current = null;
        if (e.detail && start) {
          if (start.used || Math.hypot(start.x - e.clientX, start.y - e.clientY) > 9) return;
          if (onHold && e.timeStamp - start.at >= 520) {
            onHold();
            return;
          }
        }
        onClick?.(e);
      }}
    />
  );
}

function Destinations({
  report,
  options,
  compact,
}: {
  report: Report;
  options: () => void;
  compact: boolean;
}) {
  const [selected, setOpen] = useState<Topic>();
  const [item, select] = useState<string>();
  // The saved Work item survives a missed cue, a reconnect or a closed panel.
  const items = useItems(
    selected ?? (onThisMac() ? 'Work' : undefined),
    selected === 'Life' ? 0 : (report?.workload ?? 0)
  );
  const [dismissed, dismiss] = useState<string[]>([]);
  function request(entry: Card) {
    return 'viv.access.' + entry.id + '.' + entry.source;
  }
  const pending =
    !selected &&
    items?.find((entry) => {
      if (!entry.harness || dismissed.includes(request(entry))) return false;
      try {
        return !sessionStorage.getItem(request(entry));
      } catch {
        return true;
      }
    });
  const open = selected ?? (pending ? 'Work' : undefined);
  const detail = pending || items?.find((entry) => entry.id === item);
  const panel = useId();
  const backButton = useRef<HTMLButtonElement>(null);
  const current = useRef<HTMLButtonElement | null>(null);
  const active = useRef<HTMLButtonElement>(null);
  const source = {
    memory: topics.Life[1],
    scheduling: topics.Life[0],
    active: topics.Active[0],
    accounts: ['Accounts', '/settings#account-openai'],
    'accounts-claude-code': ['Accounts', '/settings#account-anthropic'],
    'accounts-codex-cli': ['Accounts', '/settings#account-openai'],
    'accounts-grok-build': ['Accounts', '/settings#account-xai'],
    workers: topics.Work[0],
    connect: ['Accounts', '/settings#accounts'],
  };
  const key = detail?.source;
  const step = key && Object.hasOwn(access, key) ? access[key as keyof typeof access] : undefined;
  const [name, href] = source[key as keyof typeof source] ?? source.active;
  const isClaude = detail?.harness === 'claude-code';
  const target =
    key === 'browser'
      ? step?.[2] +
        (isClaude
          ? 'claude/fcoeoabgfenejglbffodgkkbkcdhcgfn'
          : 'chatgpt/hehggadaopoacecdllhhajmbjkdcmajg')
      : key === 'desktop' && isClaude
        ? 'https://claude.ai/download'
        : step?.[2];
  const Picture = step?.[0];
  function inspect(entry: Card) {
    if (entry.source === 'active') {
      current.current = active.current;
      current.current?.focus();
      go('Active');
    } else select(entry.id);
  }
  function go(topic?: Topic) {
    if (detail?.harness) {
      const key = request(detail);
      dismiss((previous) => [...previous, key]);
      try {
        sessionStorage.setItem(key, '1');
      } catch {
        /* Keep this window's choice. */
      }
    }
    select(undefined);
    setOpen(topic);
  }
  function back() {
    if (detail && !pending) select(undefined);
    else go();
    if (!pending) current.current?.focus();
  }
  useEffect(() => {
    if (item) backButton.current?.focus({ preventScroll: true });
  }, [item, detail]);
  // If the stage shrinks past the shortcuts, a hidden panel must not own the selection.
  const shortcuts = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const node = shortcuts.current;
    if (!selected || !node) return;
    function closeHidden() {
      if (!node?.getClientRects().length) {
        select(undefined);
        setOpen(undefined);
      }
    }
    const observer = new ResizeObserver(closeHidden);
    observer.observe(node);
    closeHidden();
    return () => observer.disconnect();
  }, [selected]);
  const owed = items?.some((entry) => entry.harness);
  if (compact && !open && !owed) return null;
  return (
    <nav
      className="vx-orbit"
      data-access={!!step}
      aria-label="Explore Viventium AI"
      onKeyDown={(event) => {
        if (open && event.key === 'Escape') {
          event.stopPropagation();
          back();
        }
      }}
    >
      {report && !compact && (
        <FaceTap
          className="vx-soul-touch"
          aria-label={
            detail ? 'Return one level' : open ? 'Close shortcuts' : 'Open Viventium AI shortcuts'
          }
          title={open ? 'Hold to go home' : undefined}
          aria-expanded={!!open}
          aria-controls={open ? panel : undefined}
          onPress={options}
          onHold={open ? () => go() : undefined}
          onClick={(e) => {
            if (open) back();
            else {
              current.current = e.currentTarget;
              go('Viventium');
            }
          }}
        />
      )}
      {(Object.keys(topics) as Topic[])
        .filter((topic) => !compact || (topic === 'Work' && !step))
        .map((topic) => (
          <button
            type="button"
            key={topic}
            data-topic={topic}
            data-owed={topic === 'Work' && owed}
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
        <div
          ref={shortcuts}
          className="vx-topics"
          key={open}
          id={panel}
          role="group"
          aria-label={shown(open)}
        >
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
                {Picture && <Picture size={26} aria-hidden />}
                <strong>{detail.label}</strong>{' '}
                {detail.at && (
                  <time>
                    {new Date(detail.at * 1000).toLocaleString([], {
                      dateStyle: 'medium',
                      timeStyle: 'short',
                    })}
                  </time>
                )}
                {!step && <p>{detail.title}</p>}
                {detail.detail && <p>{detail.detail}</p>}
              </div>
              {step ? (
                <a
                  href={target}
                  target={target?.startsWith('https:') ? '_blank' : undefined}
                  rel="noreferrer"
                  onClick={() => go()}
                >
                  {step[1]}
                  <ChevronRight aria-hidden size={13} />
                </a>
              ) : (
                <Link href={href} prefetch={false} onClick={() => go()}>
                  {name}
                  <ChevronRight aria-hidden size={13} />
                </Link>
              )}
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
  const [Menu, setMenu] = useState<typeof import('./soul-options').default>();
  const close = useCallback(() => setMenu(undefined), []);
  const show = () => import('./soul-options').then((m) => setMenu(() => m.default));
  const options = (face: HTMLButtonElement) => {
    const box = face.getBoundingClientRect();
    nativePair()?.postMessage({
      soulMenu: ACTIVITIES.find((activity) => activity.id === report?.activity)?.word ?? 'here',
      center: box.top + box.height / 2 - (window.visualViewport?.offsetTop ?? 0),
      diameter: box.height,
    });
  };
  // In the phone app's toolbar, or beside the face in the phone's browser.
  const phoneBrowser = !nativePair() && !onThisMac();
  const sizeMenu = (
    <label className="vx-thread-size" title="Choose a size to keep while chatting">
      <Scaling aria-hidden size={15} />
      <select
        aria-label="Soulface size"
        value={size}
        onChange={(e) => onSize(faceSize(e.currentTarget.value))}
      >
        {faceSizes.map(({ id, name }) => (
          <option key={id} value={id}>
            {name}
          </option>
        ))}
      </select>
      <ChevronDown aria-hidden size={13} />
    </label>
  );
  return (
    <div className="vx-stage">
      <div className="vx-locus">
        <OrbitReport.Provider value={setReport}>{children}</OrbitReport.Provider>
        {inline && report && (
          <FaceTap
            className="vx-face-options"
            aria-haspopup="dialog"
            aria-label="Soulface options"
            onPress={options}
            onClick={(event) => {
              if (!event.detail) options(event.currentTarget);
            }}
            onContextMenu={(event) => event.preventDefault()}
          />
        )}
        {hasSettings && <Destinations compact={compact} report={report} options={show} />}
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
            onPress={hasSettings ? show : undefined}
            onClick={() => onSize('large')}
            aria-label="Keep Soulface large"
          />
        )}
        {Menu && <Menu size={size} onSize={onSize} activity={report?.activity} close={close} />}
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
