'use client';

import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { usePathname } from 'next/navigation';
import { RoomEvent } from 'livekit-client';
import { motion } from 'motion/react';
import { useSessionContext } from '@livekit/components-react';
import type { Settings } from '@/app/settings/lib/api';
import { LOOK_AGAIN } from '@/lib/live';
import { nativePair } from '@/lib/native-call';
import { cn } from '@/lib/shadcn/utils';
import { type ConversationMind, conversationMind } from './conversation-state';

// How she is with you on this call: Talk, Wing (quiet beside you, speaks when spoken to) or Listen only
// (hears and remembers, never speaks). A call starts the way the settings page says; this switches it live by
// telling her agent on the call's own data channel (topic "viv.mode"), and saves it for the next call (saveMode).
// Every choice made here is told
// (a choice remembered as told was not sent again after the menu bar had changed her mode meanwhile, so
// the page showed Wing while she stayed in Listen only); her agent ignores one that changes nothing.

type Mode = { id: string; name: string; hint: string };
const MODES: Mode[] = [
  { id: 'talk', name: 'Talk', hint: 'A normal conversation.' },
  { id: 'wing', name: 'Wing', hint: 'Quiet beside you. Speaks when spoken to.' },
  { id: 'listen', name: 'Listen only', hint: 'Hears and remembers. Never speaks.' },
];

export function useCallMode() {
  const [mode, setMode] = useState('talk');
  const [modes, setModes] = useState(MODES);
  const [mind, setMind] = useState<ConversationMind>();
  const [hasSettings, setHasSettings] = useState(false);
  const here = usePathname() === '/';
  useEffect(() => {
    if (!here || nativePair()) return;
    // A return from Settings keeps the room. Recheck only while a switch is pending.
    let current: AbortController | undefined;
    let retry: number | undefined;
    let pending = false;
    const refresh = () => {
      window.clearTimeout(retry);
      current?.abort();
      if (document.hidden) return;
      const request = new AbortController();
      current = request;
      fetch('/api/settings', { cache: 'no-store', signal: request.signal })
        .then((r) => (r.ok ? r.json() : null))
        .then((s: Settings | null) => {
          if (request.signal.aborted) return;
          if (!s && pending) {
            retry = window.setTimeout(refresh, 4000);
            return;
          }
          const choice = s ? conversationMind(s) : undefined;
          pending = choice?.state === 'pending';
          setHasSettings(!!s?.parts?.mind);
          setMind(choice);
          if (pending) retry = window.setTimeout(refresh, 4000);
          if (s?.call_mode) setMode(s.call_mode);
          if (s?.call_modes?.length) setModes(s.call_modes);
        })
        .catch(() => {
          if (!request.signal.aborted) {
            if (pending) {
              retry = window.setTimeout(refresh, 4000);
              return;
            }
            setHasSettings(false);
            setMind(undefined);
          }
        });
    };
    refresh();
    window.addEventListener(LOOK_AGAIN, refresh);
    document.addEventListener('visibilitychange', refresh);
    return () => {
      window.clearTimeout(retry);
      current?.abort();
      document.removeEventListener('visibilitychange', refresh);
      window.removeEventListener(LOOK_AGAIN, refresh);
    };
  }, [here]);
  return { mode, setMode, modes, mind, hasSettings };
}

// While Wing or Listen only is on, each new utterance (a new piece of speech-to-text, or a turn her agent heard
// and kept quiet: "viv.quiet", the mode and the turn, never the words) brings one short toast at the bottom left, so
// someone waiting for an answer knows why none comes, shown only when new speech-to-text arrives. The switch follows
// the mode told; the toast goes by itself, when she speaks, the mode changes to Talk
// or the microphone goes off. One toast, never two: a new turn only starts its time again. Only while this page is
// in view: with nobody looking there is nothing to show (and her agent sends none: call/agent.py quiet_heard).
const SHOWN_MS = 4500;
export const MODE_TOAST: Record<string, string> = {
  listen: "Listen only: I'm listening, not talking.",
  wing: "Wing mode: I'll answer when you talk to me.",
};

export function useModeToast(
  mode: string,
  setMode: (id: string) => void,
  talking: boolean,
  speaking: boolean,
  heard: string | undefined
) {
  const { room } = useSessionContext();
  const [toast, setToast] = useState<{ mode: string; at: number } | null>(null);
  const show = (quiet: string) => {
    if (document.visibilityState !== 'hidden') setToast({ mode: quiet, at: Date.now() });
  };
  useEffect(() => {
    if (!room) return;
    room.registerTextStreamHandler('viv.quiet', async (reader) => {
      try {
        const told = JSON.parse(await reader.readAll()) as { mode?: string };
        if (told.mode === 'listen' || told.mode === 'wing') {
          setMode(told.mode);
          show(told.mode);
        }
      } catch {
        // (a message that is not one of these is left alone)
      }
    });
    return () => room.unregisterTextStreamHandler('viv.quiet');
  }, [room, setMode]);
  // (the newest piece of speech-to-text, by its own id: each new one, never an update of the same one, and never one
  // that was already there when the microphone came on)
  const seen = useRef<string | undefined>(undefined);
  useEffect(() => {
    if (!heard || heard === seen.current) return;
    seen.current = heard;
    if (talking && MODE_TOAST[mode]) show(mode);
  }, [heard, talking, mode]);
  useEffect(() => {
    if (!toast) return;
    if (!MODE_TOAST[mode] || !talking || speaking) {
      setToast(null);
      return;
    }
    const gone = setTimeout(() => setToast(null), SHOWN_MS - (Date.now() - toast.at));
    return () => clearTimeout(gone);
  }, [toast, mode, talking, speaking]);
  return toast && MODE_TOAST[mode] ? mode : null;
}

export function ModeToast({ mode }: { mode: string }) {
  // (the bottom left, 12px above the field, following it while it grows or the window changes; without a field, where
  // it usually is)
  const [above, setAbove] = useState<number | null>(null);
  useLayoutEffect(() => {
    const field = document.querySelector('.vx-composer');
    const place = () => {
      const box = field?.getBoundingClientRect();
      if (box && box.height) setAbove(Math.round(window.innerHeight - box.top + 12));
    };
    place();
    const watch = field ? new ResizeObserver(place) : null;
    if (field) watch?.observe(field);
    window.addEventListener('resize', place);
    return () => {
      watch?.disconnect();
      window.removeEventListener('resize', place);
    };
  }, []);
  return (
    <motion.div
      role="status"
      data-mode-toast={mode}
      initial={{ opacity: 0, y: 4 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, y: 4 }}
      transition={{ duration: 0.22, ease: [0.16, 1, 0.3, 1] }}
      style={{ bottom: above ?? 'calc(max(24px, env(safe-area-inset-bottom)) + 76px)' }}
      className={cn(
        'fixed left-4 z-30 w-max max-w-[calc(100vw-32px)] rounded-full px-4 py-1.5 backdrop-blur-md',
        'bg-amber-400/15 text-xs leading-4 font-medium text-amber-800 dark:bg-amber-300/12 dark:text-amber-200'
      )}
    >
      {MODE_TOAST[mode]}
    </motion.div>
  );
}

// Whether this page is in view, told to her agent on the call's data channel (topic "viv.seen": "visible" or "hidden")
// when it joins, when her agent joins, and at each change: a result told while it is out of view also goes to Telegram,
// and is marked told only from there (call/agent.py away).
export function useSeen() {
  const { room, isConnected } = useSessionContext();
  useEffect(() => {
    if (!isConnected || !room) return;
    const tell = () => {
      const now = document.visibilityState === 'hidden' ? 'hidden' : 'visible';
      room.localParticipant.sendText(now, { topic: 'viv.seen' }).catch(() => undefined);
    };
    tell();
    document.addEventListener('visibilitychange', tell);
    room.on(RoomEvent.ParticipantConnected, tell);
    return () => {
      document.removeEventListener('visibilitychange', tell);
      room.off(RoomEvent.ParticipantConnected, tell);
    };
  }, [room, isConnected]);
}

// A choice made on the switch is saved as how the next call starts too, the way the menu bar's and the settings page's
// are: one mode everywhere. It carries when it was made, so a save that arrives after a later choice from the menu bar's
// panel is not kept and never undoes it (settings/service.py set_call_mode).
export function saveMode(id: string, at: number) {
  fetch('/api/settings', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ call_mode: id, call_mode_at: at }),
  }).catch(() => undefined);
}

export function CallMode({
  mode,
  modes,
  onChange,
}: {
  mode: string;
  modes: Mode[];
  onChange: (id: string) => void;
}) {
  const { room, isConnected } = useSessionContext();
  const choose = (id: string) => {
    const at = Date.now() / 1000;
    onChange(id);
    if (isConnected && room)
      room.localParticipant.sendText(id, { topic: 'viv.mode' }).catch(() => undefined);
    saveMode(id, at);
  };
  return (
    <div
      role="radiogroup"
      aria-label="How Viventium is on this call"
      className="bg-muted/70 border-border relative z-10 mx-auto mt-2 flex w-max rounded-full border p-1 backdrop-blur-md"
    >
      {modes.map((m) => (
        <button
          key={m.id}
          type="button"
          role="radio"
          aria-checked={m.id === mode}
          title={m.hint}
          onClick={() => m.id !== mode && choose(m.id)}
          className={cn(
            'relative rounded-full px-3.5 py-1.5 text-xs font-medium transition-colors',
            m.id === mode
              ? 'text-primary-foreground'
              : 'text-muted-foreground hover:text-foreground'
          )}
        >
          {m.id === mode && (
            <motion.span
              layoutId="call-mode"
              className="bg-primary absolute inset-0 rounded-full"
              transition={{ type: 'spring', visualDuration: 0.22, bounce: 0.22 }}
            />
          )}
          <span className="relative">{m.name}</span>
        </button>
      ))}
    </div>
  );
}
