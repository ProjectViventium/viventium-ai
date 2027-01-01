'use client';

import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { usePathname } from 'next/navigation';
import { RoomEvent } from 'livekit-client';
import { motion } from 'motion/react';
import { useSessionContext } from '@livekit/components-react';
import type { Settings } from '@/app/settings/lib/api';
import { chosenSince, remember, sending } from '@/app/settings/lib/last';
import { ACCOUNTS_MOVED, LOOK_AGAIN } from '@/lib/live';
import { wishMicrophone } from '@/lib/microphone-wish';
import { pageModes } from '@/lib/mode-choice';
import { nativePair } from '@/lib/native-call';
import { useAway } from '@/lib/put-away';
import { cn } from '@/lib/shadcn/utils';
import {
  type ConversationMind,
  conversationMind,
  conversationSettings,
} from './conversation-state';

// How she is with you on this call: Talk, Quiet (beside you, speaks when spoken to) or Listen
// (hears and remembers, never speaks). A call starts the way the settings page says; this switches it live by
// telling her agent on the call's own data channel (topic "viv.mode"), and saves it for the next call (saveMode).
// Every choice made here is told
// (a choice remembered as told was not sent again after the menu bar had changed her mode meanwhile, so
// the page showed Quiet while she stayed in Listen); her agent ignores one that changes nothing.

type Mode = { id: string; name: string; hint: string };
const MODES: Mode[] = [
  { id: 'talk', name: 'Talk', hint: 'A normal conversation.' },
  { id: 'wing', name: 'Quiet', hint: 'Beside you. Speaks when spoken to.' },
  { id: 'listen', name: 'Listen', hint: 'Hears and remembers. Never speaks.' },
];

export function useCallMode() {
  const [mode, setMode] = useState('talk');
  const [modes, setModes] = useState(MODES);
  const [mind, setMind] = useState<ConversationMind | null>();
  const [hasSettings, setHasSettings] = useState(false);
  const { room } = useSessionContext();
  const here = usePathname() === '/';
  useLayoutEffect(() => {
    if (window.vivTalks) setMode(window.vivTalks); // (on again in the mode it was on, before the bar takes it up: agent-control-bar.tsx)
  }, []);
  useEffect(() => {
    if (!here || nativePair()) return;
    // A return from Settings keeps the room. A pending plan check needs a fresh answer. The line looks again by itself
    // each minute, as presence.tsx does; within seconds when her agent tells that an account met its limit, was refused or
    // answers again (lib/live.ts); and while it says Needs setup or Check connection, once when the person comes
    // back to this window (a sign-in made outside the app) and once when a reply of hers ends (that very plan may have
    // given it): never on a clock of its own, since such a state can stay for days. Such a look sets the line alone:
    // the mode it carries can be older than the one lit now.
    let current: AbortController | undefined;
    let retry: number | undefined;
    let pending = false;
    let amiss = false;
    let delay = 1000;
    let started = 0;
    let left = false; // (this page: a look still waiting then asks nothing more)
    let whole = false; // (one that sets the mode too has not come back yet: the one that takes its place does so)
    const look = (lineOnly: boolean) => {
      if (left) return;
      window.clearTimeout(retry);
      current?.abort();
      if (document.hidden) return;
      whole ||= !lineOnly;
      const request = new AbortController();
      const began = (started = Date.now());
      current = request;
      // (a first setup's start writes its choice down, which any look sees: no whole new one every four seconds beside it)
      const starting = !!window.vivStarts;
      const afresh = (pending || amiss) && !starting;
      fetch(afresh ? '/api/settings?fresh=1' : '/api/settings', {
        cache: 'no-store',
        signal: request.signal,
      })
        .then(conversationSettings)
        .then((s: Settings | null) => {
          if (request.signal.aborted) return;
          // A look begun during setup can come back after it has chosen. Take the next look instead.
          const choosing = starting || !!window.vivStarts;
          if (!choosing && s?.profiles && !chosenSince(began)) remember('settings', s); // (the same answer Settings draws: opened from here, it shows its values at once)
          delay = 1000;
          const choice = s ? conversationMind(s, choosing) : undefined;
          pending = choosing || choice?.state === 'pending' || !!choice?.again;
          amiss =
            choice?.state === 'setup' ||
            choice?.state === 'connection' ||
            choice?.state === 'backup';
          setHasSettings(!!s?.parts?.mind);
          setMind((was) => (JSON.stringify(was) === JSON.stringify(choice) ? was : choice));
          if (s)
            retry = window.setTimeout(
              () => look(true),
              // (a first setup's start chooses it while this page stands)
              pending ? 4000 : 60_000
            );
          if (!whole) return;
          whole = false;
          // (not where it was read before the page's own choice was kept: it says the mode as it was)
          if (s?.call_mode && !chosenSince(began) && !pageModes.choseSince(began))
            setMode(s.call_mode);
          if (s?.call_modes?.length) setModes(s.call_modes);
        })
        .catch(() => {
          if (request.signal.aborted) return;
          if (!pending && !lineOnly) {
            setHasSettings(false);
            setMind(undefined);
          }
          retry = window.setTimeout(() => look(lineOnly), delay);
          delay = Math.min(30000, delay * 2);
        });
    };
    const refresh = () => look(false);
    const soon = () => {
      window.clearTimeout(retry); // (never two looks within 4 s: the later one waits)
      retry = window.setTimeout(() => look(true), Math.max(0, started + 4000 - Date.now()));
    };
    // A change of responder supersedes the refusal we may have just shown.
    const moved = (event: Event) => ((event as CustomEvent).detail === true ? look(true) : soon());
    const again = () => {
      if (amiss) soon();
    };
    // (her agent's own state, as LiveKit tells it: listening again once a reply has ended, typed or spoken)
    const answered = (now: Record<string, string>) => {
      if (now['lk.agent.state'] === 'listening') again();
    };
    refresh();
    room?.on(RoomEvent.ParticipantAttributesChanged, answered);
    window.addEventListener('focus', again);
    window.addEventListener(LOOK_AGAIN, refresh);
    window.addEventListener(ACCOUNTS_MOVED, moved);
    document.addEventListener('visibilitychange', refresh);
    return () => {
      left = true;
      window.clearTimeout(retry);
      current?.abort();
      room?.off(RoomEvent.ParticipantAttributesChanged, answered);
      window.removeEventListener('focus', again);
      document.removeEventListener('visibilitychange', refresh);
      window.removeEventListener(LOOK_AGAIN, refresh);
      window.removeEventListener(ACCOUNTS_MOVED, moved);
    };
  }, [here, room]);
  return { mode, setMode, modes, mind, hasSettings };
}

// While Quiet or Listen is on, a turn her agent heard and kept quiet ("viv.quiet", the mode and the turn, never the words),
// and in Listen each new piece of speech-to-text, brings one short toast at the bottom left, so someone waiting for an answer
// knows why none comes. In Quiet the words alone say nothing yet: they may be for her, and she answers those. The switch
// follows the mode told; the toast goes by itself, when she speaks, the mode changes to Talk or the microphone goes off. One
// toast, never two: a new turn only starts its time again. Only while this page is in view: with nobody looking there is
// nothing to show (and her agent sends none: call/agent.py quiet_heard).
const SHOWN_MS = 4500;
export const MODE_TOAST: Record<string, string> = {
  listen: "Listen: I'm listening, not talking.",
  wing: "Quiet: I'll answer when you talk to me.",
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
          if (pageModes.shows()) setMode(told.mode); // (it can cross the page's own newer choice: lib/mode-choice.ts)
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
    if (talking && mode === 'listen') show(mode);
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
// and is marked told only from there (call/agent.py away). "away": the Mac app's window was closed and this page stays behind it,
// silent, its microphone off (lib/put-away.ts). "used" or "unused": whether it is the window in use and shows the
// conversation, told at each change of view too. One in view beside the app the person works in is not, nor one with
// Settings open over the conversation (call-chrome.tsx keeps it, hidden), and a reminder then comes as this Mac's
// notification.
export function useSeen(inputRef: React.RefObject<HTMLTextAreaElement | null>) {
  const { room, isConnected } = useSessionContext();
  const away = useAway();
  const chat = usePathname() === '/';
  useEffect(() => {
    if (!isConnected || !room) return;
    if (away) {
      wishMicrophone(room.localParticipant, false);
      room.localParticipant.setMicrophoneEnabled(false).catch(() => undefined);
    }
    const tell = () => {
      const now = away ? 'away' : document.visibilityState === 'hidden' ? 'hidden' : 'visible';
      room.localParticipant.sendText(now, { topic: 'viv.seen' }).catch(() => undefined);
    };
    tell();
    document.addEventListener('visibilitychange', tell);
    room.on(RoomEvent.ParticipantConnected, tell);
    return () => {
      document.removeEventListener('visibilitychange', tell);
      room.off(RoomEvent.ParticipantConnected, tell);
    };
  }, [room, isConnected, away]);
  // (apart: a change of view says this word alone, never "visible" again, which her agent takes for a return)
  useEffect(() => {
    if (!isConnected || !room) return;
    let lastUsed = -Infinity;
    const inUse = () => chat && document.hasFocus();
    const tell = () => {
      const now = inUse() ? 'used' : 'unused';
      if (now === 'used') lastUsed = Date.now();
      room.localParticipant.sendText(now, { topic: 'viv.seen' }).catch(() => undefined);
    };
    // Give the answering program time to start before Enter. Only the same word as on focus.
    const typing = (event: Event) => {
      if (event.target !== inputRef.current || Date.now() - lastUsed < 60_000) return;
      if (!away && inUse()) tell();
    };
    tell();
    document.addEventListener('input', typing);
    window.addEventListener('focus', tell);
    window.addEventListener('blur', tell);
    document.addEventListener('visibilitychange', tell);
    room.on(RoomEvent.ParticipantConnected, tell);
    return () => {
      document.removeEventListener('input', typing);
      window.removeEventListener('focus', tell);
      window.removeEventListener('blur', tell);
      document.removeEventListener('visibilitychange', tell);
      room.off(RoomEvent.ParticipantConnected, tell);
    };
  }, [room, isConnected, away, chat, inputRef]);
}

// A choice made on the top bar's Mode is saved as how the next call starts too, the way the menu bar's and the settings page's
// are: one mode everywhere. It carries when it was made, so a save that arrives after a later choice from the menu bar's
// panel is not kept and never undoes it (settings/service.py set_call_mode).
export function saveMode(id: string, at: number) {
  const kept = sending(); // (until it is kept, a settings read says the mode before it)
  fetch('/api/settings', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ call_mode: id, call_mode_at: at }),
  })
    .catch(() => undefined)
    .finally(kept);
}

// A choice made on the top bar's Mode (lib/mode-tap.ts): shown at once, told to her agent on this call, and saved for
// the next one.
export function useChooseMode(onChange: (id: string) => void) {
  const { room, isConnected } = useSessionContext();
  return (id: string) => {
    const at = Date.now() / 1000;
    pageModes.chose(at); // (a mode her agent tells back late, chosen before this, is not shown: lib/mode-choice.ts)
    onChange(id);
    if (isConnected && room)
      room.localParticipant.sendText(id, { topic: 'viv.mode' }).catch(() => undefined);
    saveMode(id, at);
  };
}
