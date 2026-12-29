'use client';

import { type ReactNode, useCallback, useEffect, useRef, useState } from 'react';
import { useTheme } from 'next-themes';
import dynamic from 'next/dynamic';
import { usePathname, useRouter } from 'next/navigation';
import {
  ArrowLeft,
  ChevronRight,
  MessageCircle,
  Mic,
  Monitor,
  Moon,
  Search,
  Settings2,
  Sun,
  X,
} from 'lucide-react';
import * as Dialog from '@radix-ui/react-dialog';
import { Tip } from '@/components/ui/tooltip';
import { nativePair } from '@/lib/native-call';
// (it listens before the conversation's own part has loaded)
import '@/lib/put-away';
import { ConversationToolbar } from './conversation-toolbar';
import { glassAhead } from './mark';

// A visit that starts in Settings never allocates a room or requests a token. After the first
// conversation the same room survives every in-app route, including a trip to Brain replay.
const Conversation = dynamic(() => import('./app').then((m) => m.App), {
  ssr: false,
  // (nothing is said: the Mac app's window reads this mark, and lifts its own sheet once it is gone)
  loading: () => <div className="vx-opening" aria-hidden />,
});
// Asked for with the page's first line of code, not once the page around it is drawn.
if (typeof window !== 'undefined' && window.location.pathname === '/') void import('./app');
const chapters = ['Soulface', 'Personality', 'Channels', 'Voice', 'Brain', 'Accounts'];
// (the first card: Soulface on top, the personality and the feelings under it, with a name of their own in the bar)
const PARTS: Record<string, string> = { Soulface: 'personality', Personality: 'personalities' };
const partOf = (c: string) => PARTS[c] ?? c.toLowerCase();
const views: Record<string, string> = {
  '/': 'Conversation',
  '/settings': 'Settings',
  '/settings/subconscious': 'Subconscious',
  '/settings/subconscious/live': 'Brain',
  '/settings/scheduling': 'Scheduling',
  '/settings/memory': 'Memory',
  '/settings/prompts': 'Prompts',
};
const brain = '/settings/subconscious';
const locations: Record<string, string> = {
  'account-openai': '/settings#account-openai',
  chat: '/',
  settings: '/settings',
  subconscious: brain,
  replay: brain + '/live',
  memory: '/settings/memory',
  prompts: '/settings/prompts',
  scheduling: '/settings/scheduling',
  ...Object.fromEntries(chapters.map((x) => [partOf(x), '/settings#' + partOf(x)])),
};
// (one number for each card, as the Mac app's menu counts them)
const cards = chapters.filter((c) => c !== 'Personality').map(partOf);
const shortcuts = ['chat', ...cards, 'subconscious', 'replay', 'memory'];
const themes = [
  ['system', 'System', Monitor],
  ['light', 'Light', Sun],
  ['dark', 'Dark', Moon],
] as const;
type Result = [string, string, string];
const index: Result[] = [
  ['Soulface', '/settings#soulface', 'face presence dots size large small'],
  ['Personality', '/settings#personalities', 'character clown zen curious warm'],
  ['Feelings', '/settings#feelings', 'emotion levels energy mood baseline'],
  ['Fun', '/settings#fun', 'gif gifs replies easter eggs gifsnap'],
  ['Channels', '/settings#channels', 'web mobile phone pairing telegram qr'],
  [
    'Voice',
    '/settings#voice',
    'talk quiet listening whisper eve wing speaker assemblyai listen only call',
  ],
  ['Photos and videos', '/settings#media', 'images movie'],
  [
    'Brain',
    '/settings#brain',
    'models conscious mind worker manager provider effort subscription claude qwen gpt grok',
  ],
  ['Subconscious', brain, 'coordinator background cortex cortices'],
  ['Working Memory', brain + '#working-memory', 'recent context'],
  ['Brain replay', brain + '/live', 'activity live view neurons mesh'],
  ['Scheduling', '/settings/scheduling', 'reminders sleep dream routines clock'],
  ['Memory', '/settings/memory', 'saved notes sources chats history forget'],
  ['Prompts', '/settings/prompts', 'instructions'],
  [
    'Accounts',
    '/settings#accounts',
    'openai login sign in plans chatgpt grok key api billing pay cost usage',
  ],
  ['This Mac', '/settings#system', 'startup login menu bar status'],
  ['Theme', '/settings#theme', 'palette colors colours sand mono ginger'],
];
function Finder({
  go,
  open,
  setOpen,
}: {
  go: (url: string) => void;
  open: boolean;
  setOpen: (v: boolean) => void;
}) {
  const [q, setQ] = useState(''),
    [pick, select] = useState(0),
    [more, setMore] = useState<Result[]>([]);
  useEffect(() => {
    if (!open) return;
    setQ('');
    select(0);
    const abort = new AbortController();
    fetch('/api/settings/subconscious', { signal: abort.signal, cache: 'no-store' })
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (abort.signal.aborted || !Array.isArray(data?.cortices)) return;
        setMore(
          data.cortices
            .filter((c: { id: string }) => c.id !== 'working-memory')
            .map((c: { id: string; name: string; group: string; region: string }) => [
              c.name,
              brain + '#' + encodeURIComponent(c.id),
              [c.group, c.region].join(' '),
            ])
        );
      })
      .catch(() => {});
    return () => abort.abort();
  }, [open]);
  const terms = q.trim().toLowerCase().split(/\s+/);
  const found = [...index, ...more].filter((r) =>
    terms.every((t) => r.join(' ').toLowerCase().includes(t))
  );
  // A title typed in full takes precedence over a related title or a synonym.
  const exact = (row: (typeof found)[number]) => Number(row[0].toLowerCase() === terms.join(' '));
  const rows = found.sort((a, b) => exact(b) - exact(a)).slice(0, 8);
  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Tip text="Find a setting · ⌘F">
        <Dialog.Trigger asChild>
          <button className="vx-action" aria-label="Find a setting">
            <Search size={18} />
          </button>
        </Dialog.Trigger>
      </Tip>
      <Dialog.Portal>
        <Dialog.Overlay className="vx-dimmer" />
        <Dialog.Content aria-describedby={undefined} className="vx-finder vx-colors">
          <Dialog.Title className="sr-only">Find a setting</Dialog.Title>
          <div className="finder">
            <Search size={17} />
            <input
              autoFocus
              autoComplete="off"
              placeholder="Find a setting"
              aria-label="Find a setting"
              value={q}
              onChange={(e) => {
                setQ(e.target.value);
                select(0);
              }}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && rows[pick]) go(rows[pick][1]);
                if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
                  e.preventDefault();
                  select(
                    Math.max(0, Math.min(rows.length - 1, pick + (e.key === 'ArrowDown' ? 1 : -1)))
                  );
                }
              }}
            />
            <Dialog.Close aria-label="Close search">
              <X size={16} />
            </Dialog.Close>
          </div>
          {rows.map(([name, path], i) => (
            <button
              key={path}
              className="match"
              data-selected={pick === i}
              onClick={() => go(path)}
            >
              <span>{name}</span>
              <ChevronRight size={15} />
            </button>
          ))}
          {!rows.length && <small>No matching settings</small>}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

export function CallChrome({
  children,
  agentName,
  tokenServerId,
}: {
  children: ReactNode;
  agentName?: string;
  tokenServerId?: string;
}) {
  const path = usePathname(),
    router = useRouter(),
    chat = path === '/',
    settings = path === '/settings';
  const { theme, setTheme, resolvedTheme } = useTheme();
  const [started, start] = useState(chat),
    [section, setSection] = useState(0),
    [find, setFind] = useState(false);
  const [toolbar, setToolbar] = useState<HTMLDivElement | null>(null);
  const [talking, setTalking] = useState(false);
  const [muteError, setMuteError] = useState(false);
  useEffect(() => {
    const failed = () => setMuteError(true);
    window.addEventListener('viv:mute-failed', failed);
    return () => window.removeEventListener('viv:mute-failed', failed);
  }, []);
  useEffect(() => {
    if (!talking) setMuteError(false);
  }, [talking]);
  const [ready, setReady] = useState(false);
  const scroll = useRef(new Map<string, number>());
  const previous = useRef('');
  const [parent, setParent] = useState('/settings');
  useEffect(() => {
    setReady(true);
  }, []);
  // Its page is here before the button is pressed (Next lets go of it after five minutes: the pointer brings it back).
  // And the talk's code is here before somebody goes to it from a window that opened in Settings.
  const ahead = useCallback(() => {
    if (nativePair() || !views[path]) return;
    if (!chat) return void import('./app');
    router.prefetch('/settings');
    glassAhead();
  }, [chat, path, router]);
  useEffect(ahead, [ahead]);
  useEffect(() => {
    if (chat) start(true);
    if (path !== previous.current) {
      setParent(path === brain + '/live' && previous.current === brain ? brain : '/settings');
      previous.current = path;
    }
  }, [chat, path]);
  useEffect(() => {
    const host = window as Window & {
      webkit?: { messageHandlers?: { appearance?: { postMessage: (s: string) => void } } };
    };
    if (theme) host.webkit?.messageHandlers?.appearance?.postMessage(theme);
  }, [theme, resolvedTheme]);
  const go = useCallback(
    (url: string) => {
      setFind(false);
      const [next, hash] = url.split('#');
      if (next === path) {
        if (hash) {
          history.replaceState(null, '', url);
          window.dispatchEvent(new HashChangeEvent('hashchange'));
        } else if (next === '/settings') {
          history.replaceState(null, '', next);
          scrollTo(0, 0);
        }
        return;
      }
      router.push(url, { scroll: false });
    },
    [path, router]
  );
  useEffect(() => {
    if (!views[path]) return;
    const offsets = scroll.current;
    let frame = 0;
    const jump = () => {
      let id = '';
      try {
        id = decodeURIComponent(location.hash.slice(1));
      } catch {
        return true;
      }
      if (id && path === brain) {
        const el = document.querySelector<HTMLElement>('[data-id="' + CSS.escape(id) + '"]');
        if (!el) return false;
        if (el.dataset.open === 'false')
          el.querySelector<HTMLButtonElement>('button[aria-expanded=false]')?.click();
        el.scrollIntoView({ block: 'start' });
      } else if (!id) {
        const top = offsets.get(path) ?? 0;
        if (document.documentElement.scrollHeight < top + innerHeight) return false;
        scrollTo(0, top);
      }
      return true;
    };
    const observer = new MutationObserver(() => {
      if (jump()) observer.disconnect();
    });
    const navigate = () => {
      if (!jump()) observer.observe(document.body, { subtree: true, childList: true });
    };
    const stop = () => observer.disconnect();
    navigate();
    const timer = setTimeout(stop, 7000);
    let last = scrollY;
    const measure = () => {
      frame = 0;
      last = scrollY;
      if (!settings) return;
      // The section that fills most of the window, or the one that rests under the bar, as a press on its name leaves it.
      const bar = document.querySelector('.vx-toolbar')?.getBoundingClientRect().height ?? 0;
      let active = 0;
      let most = 0;
      const places = chapters.map((c) =>
        document.getElementById(partOf(c))?.getBoundingClientRect()
      );
      places.forEach((at, i) => {
        if (!at) return;
        const rests = scrollY > 0 && Math.abs(at.top - bar - 12) < 2;
        // (a chapter goes on to where the next one begins, also inside one card)
        const end = places[i + 1]?.top ?? at.bottom;
        const seen = rests ? Infinity : Math.min(end, innerHeight) - Math.max(at.top, bar);
        if (seen > most) [active, most] = [i, seen];
      });
      if (scrollY > 0 && scrollY + innerHeight >= document.documentElement.scrollHeight - 3)
        active = chapters.length - 1;
      setSection(active);
    };
    const follow = () => {
      if (!frame) frame = requestAnimationFrame(measure);
    };
    measure();
    window.addEventListener('scroll', follow, { passive: true });
    window.addEventListener('resize', follow);
    window.addEventListener('hashchange', navigate);
    window.addEventListener('wheel', stop, { passive: true });
    return () => {
      offsets.set(path, last);
      cancelAnimationFrame(frame);
      stop();
      clearTimeout(timer);
      window.removeEventListener('scroll', follow);
      window.removeEventListener('resize', follow);
      window.removeEventListener('hashchange', navigate);
      window.removeEventListener('wheel', stop);
    };
  }, [path, settings]);
  useEffect(() => {
    if (nativePair()) return;
    const handle = (name: string) => {
      if (name === 'find') setFind((v) => !v);
      else if (name === 'help') {
        sessionStorage.setItem('viv.help', 'open');
        window.dispatchEvent(new Event('viv:help'));
        if (path !== '/') go('/');
      } else if (locations[name]) go(locations[name]);
    };
    const key = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.isComposing || !views[path]) return;
      if (e.key === 'Escape') {
        if (
          find ||
          chat ||
          document.querySelector(
            '[role="dialog"],[role="menu"],[role="listbox"],[data-state="open"][role="combobox"]'
          )
        )
          return;
        if (
          e.target instanceof HTMLElement &&
          e.target.matches('input,textarea,[contenteditable=true]')
        ) {
          e.target.blur();
          return;
        }
        e.preventDefault();
        go(settings ? '/' : parent);
      }
      if ((e.metaKey || e.ctrlKey) && !e.shiftKey && !e.altKey) {
        const name =
          e.key === 'f'
            ? 'find'
            : e.key === ','
              ? 'settings'
              : e.key.length === 1 && e.key >= '0' && e.key <= '8'
                ? shortcuts[Number(e.key)]
                : undefined;
        if (name) {
          e.preventDefault();
          handle(name);
        }
      }
    };
    const mac = (e: Event) => handle((e as CustomEvent<string>).detail);
    window.addEventListener('keydown', key);
    window.addEventListener('viventium:command', mac);
    return () => {
      window.removeEventListener('keydown', key);
      window.removeEventListener('viventium:command', mac);
    };
  }, [find, path, parent, go, settings, chat]);
  if (!views[path]) return <>{children}</>;
  return (
    <>
      {!(ready && nativePair()) && (
        <header className="vx-toolbar vx-colors" data-chat={chat || undefined}>
          <div className="startcap">
            <button
              className="vx-action"
              onPointerEnter={ahead}
              onClick={(event) => {
                // (one button for both ways: a double click on it goes there, and not back again)
                if (event.detail < 2) go(chat ? '/settings' : settings ? '/' : parent);
              }}
            >
              {chat ? (
                <Settings2 size={19} />
              ) : settings ? (
                <MessageCircle size={17} />
              ) : (
                <ArrowLeft size={16} />
              )}
              <span className={chat ? 'sr-only' : undefined}>
                {chat ? 'Settings' : settings ? 'Conversation' : views[parent]}
              </span>
            </button>
            {!chat && talking && (
              <Tip text={muteError ? 'Could not mute. Try again.' : 'Microphone on · Mute'}>
                <button
                  className="vx-action vx-mic"
                  aria-label={muteError ? 'Mute failed. Try again' : 'Mute microphone'}
                  onClick={() => window.dispatchEvent(new Event('viv:mute'))}
                >
                  <Mic size={16} />
                  <span>{muteError ? 'Retry' : 'Mute'}</span>
                </button>
              </Tip>
            )}
          </div>
          <div ref={setToolbar} className="vx-tools" hidden={!chat} />
          {settings ? (
            <nav className="anchors" aria-label="Settings sections">
              {chapters.map((c, i) => (
                <button
                  key={c}
                  aria-current={section === i ? 'location' : undefined}
                  onClick={() => go(locations[partOf(c)])}
                >
                  {c}
                </button>
              ))}
            </nav>
          ) : chat ? null : (
            <div className="crumb">{views[path]}</div>
          )}
          <div className="endcap">
            <Finder go={go} open={find} setOpen={setFind} />
            {!chat && (
              <div className="schemes" role="group" aria-label="Appearance">
                {themes.map(([key, title, Icon]) => (
                  <Tip key={key} text={title}>
                    <button
                      aria-label={title}
                      aria-pressed={ready && key === theme}
                      onClick={() => setTheme(key)}
                    >
                      <Icon size={15.5} />
                    </button>
                  </Tip>
                ))}
              </div>
            )}
          </div>
        </header>
      )}
      {(chat || started) && (
        <div hidden={!chat} className="vx-room">
          <ConversationToolbar.Provider value={toolbar}>
            <Conversation
              onTalkingChange={setTalking}
              tokenServerId={tokenServerId}
              tokenEndpoint="/api/token"
              agentName={agentName}
              isVideoInputSupported={false}
            />
          </ConversationToolbar.Provider>
        </div>
      )}
      {children}
    </>
  );
}
