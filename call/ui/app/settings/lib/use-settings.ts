'use client';

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { ACCOUNTS_MOVED } from '@/lib/live';
import { SOUL_SAVED, soulView } from '@/lib/soul-signals';
import { type Change, type Settings, look, save as post, show } from './api';
import { chosenSince, keepHere, recall, recallHere, remember, sending } from './last';
import { applyPalette, previewPalette } from './palette';

const BUSY = 2000; // ms between looks while something is under way (a change applied, an install, a sign-in)
const CALM = 8000; // ms between the server's cheap answers otherwise, only while this tab is seen
const OLD = 2000; // ms: an answer older than this, on opening, is replaced by a fresh look at once

// This window keeps the order of presses even when Settings closes and opens again.
let queue: Promise<unknown> = Promise.resolve();

// The settings, live. They show at once (the server's last look), and a fresh look replaces them silently. A change
// shows at once (what you chose), is saved by itself, and is put back with a plain reason if this Mac cannot run it.
// While something is under way the page looks afresh every two seconds; otherwise it asks the server's cheap answer
// every eight, and not at all while its tab is hidden (seen again, it looks afresh at once). Opened again in this
// window, or on a paired phone at any time, it shows what it last showed at once, before any answer (lib/last.ts). On the
// phone that can be days old: it is for the eye until the Mac has answered (current), so that no tap on it undoes a newer
// choice. offline: the phone's Mac does not answer (components/phone-access.tsx).
// covered: a page of its own stands over them there (components/on-phone.tsx).
export function useSettings(phone = false, offline = false, covered = false) {
  const [settings, setSettings] = useState<Settings | null>(() => recall<Settings>('settings'));
  const [notice, setNotice] = useState('');
  const [saving, setSaving] = useState(0);
  const [saved, setSaved] = useState(0); // counts the changes that were kept, so the page can say so
  const [current, setCurrent] = useState(!phone);
  useLayoutEffect(() => {
    if (current && settings?.palette) applyPalette(settings.palette);
  }, [current, settings?.palette]);
  const [seen, setSeen] = useState(true); // (a tab opened in the background: corrected on mount, below)
  const pending = useRef(0);
  const asked = useRef(0); // (each look in order: an answer to an older one never paints over a newer one's)
  const painted = useRef(0);
  const read = useRef(false); // (a good answer since this page opened)
  const noticeTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const here = useRef(true); // (this page is open)
  const again = useRef<ReturnType<typeof setTimeout> | null>(null); // (the one look behind a choice on its way)
  useEffect(() => {
    here.current = true;
    return () => {
      here.current = false;
      if (again.current) clearTimeout(again.current);
    };
  }, []);
  useLayoutEffect(() => {
    if (!phone) return;
    const kept = recallHere<Settings>(); // (one kept before a phone had the accounts whole is not drawn)
    if (
      kept?.parts &&
      kept.choices &&
      (['listen', 'talk', 'mind', 'manager', 'hands'] as const).every(
        (part) => Array.isArray(kept.parts[part]?.options) && kept.choices[part]
      ) &&
      Array.isArray(kept.profiles) &&
      Array.isArray(kept.accounts) &&
      kept.accounts.every((a) => a?.companion)
    ) {
      setSettings((had) => had ?? kept);
    }
  }, [phone]);
  useEffect(() => {
    if (phone && settings) keepHere(settings);
    remember('settings', settings);
  }, [phone, settings]);

  const say = useCallback((text: string) => {
    setNotice(text);
    if (noticeTimer.current) clearTimeout(noticeTimer.current);
    if (text) noticeTimer.current = setTimeout(() => setNotice(''), 7000);
  }, []);

  const refresh = useCallback(
    async (fresh = true) => {
      if (pending.current) return; // never paint an older answer over a choice still being saved
      const mine = ++asked.current;
      const at = Date.now();
      try {
        const answer = await look(fresh, phone);
        read.current = true;
        if (chosenSince(at)) {
          // (a choice of theirs was on its way meanwhile, also one from before this page was left and opened again)
          if (again.current) clearTimeout(again.current);
          if (here.current) again.current = setTimeout(() => void refresh(fresh), 1000);
          return undefined;
        }
        if (!pending.current && mine > painted.current) {
          painted.current = mine;
          setSettings(answer.settings);
          if (!answer.changed) setCurrent(true);
        }
        if (!fresh && answer.changed) {
          void refresh(true); // (something changed since that look: the newer one at once, quietly)
          return undefined;
        }
        return answer.age;
      } catch (error) {
        // (a phone that was removed on its Mac: nothing of its settings stays here; its page says what to do)
        if (phone && (error as Error).cause === true) {
          painted.current = asked.current; // (no answer still on its way is painted after this one)
          keepHere(null);
          return setSettings(null);
        }
        // (what it last showed stays, but never as if current: nothing read since this page opened says so)
        if (pending.current || mine <= painted.current) return;
        painted.current = mine;
        // (a phone's Mac that does not answer at all is told by its page: offline)
        if (phone ? !(error instanceof TypeError) : !read.current)
          say('The settings could not be read. Is Viventium AI running?');
      }
    },
    [phone, say]
  );

  const open = useCallback(async () => {
    const age = await refresh(false); // (what the server last saw, at once)
    if (age !== undefined && age > OLD) refresh(true); // (then a fresh look, replacing it silently)
  }, [refresh]);
  useEffect(() => {
    void open();
  }, [open]);

  useEffect(() => {
    const look = () => {
      const now = document.visibilityState !== 'hidden';
      setSeen(now);
      if (phone && now) {
        painted.current = asked.current; // (the app keeps this page for hours: as at its first opening)
        setCurrent(false);
        void open();
      } else if (now) {
        void refresh(false); // (seen again: a choice made on the phone, at once, before a press here is built on the old one)
        void refresh(true); // (and whatever else changed meanwhile, a sign-in in the browser too)
      }
    };
    setSeen(document.visibilityState !== 'hidden'); // (opened in the background: no looks until it is seen)
    document.addEventListener('visibilitychange', look);
    return () => document.removeEventListener('visibilitychange', look);
  }, [phone, open, refresh]);

  const busy = settings
    ? (settings.applying.state !== 'idle' && settings.applying.state !== 'failed') ||
      settings.installing ||
      !!settings.system.refused?.some((one) => one.asking) || // (macOS's question stands on this Mac)
      settings.accounts.some(
        (a) =>
          a.plan?.accounts?.some((added) => added.status === 'connecting') ||
          a.plan?.signing_in ||
          !!a.key.browser?.url ||
          !!a.mind?.setup ||
          a.mind?.pending ||
          a.mind?.checking
      ) || // (a sign-in runs, or the Keychain has not said yet)
      // (calling from away with a step left: Tailscale's state is asked in a fresh look, never watched; away.tsx)
      !!(settings.channels.phone.away?.on && settings.channels.phone.away.step !== 'ready')
    : false;
  useEffect(() => {
    const now = () => refresh(true);
    window.addEventListener('vs-look', now); // an install was just started (components/install.tsx)
    return () => window.removeEventListener('vs-look', now);
  }, [refresh]);
  useEffect(() => {
    if (!seen || offline || covered) return;
    const moved = () => refresh(true);
    window.addEventListener(ACCOUNTS_MOVED, moved);
    // (a phone whose first reading was lost asks again soon: until one comes, nothing there takes a press)
    const timer = setInterval(() => refresh(busy), busy || !current ? BUSY : CALM);
    return () => {
      window.removeEventListener(ACCOUNTS_MOVED, moved);
      clearInterval(timer);
    };
  }, [busy, current, seen, offline, covered, refresh]);
  const under = useRef(covered);
  useEffect(() => {
    if (under.current && !covered) void open(); // (back on them: as they are now)
    under.current = covered;
  }, [covered, open]);
  const away = useRef(false);
  useEffect(() => {
    if (offline) setCurrent(false);
    else if (away.current) void open(); // (the Mac is back)
    away.current = offline;
  }, [offline, open]);

  // One change at a time, in the order you made them. `now` paints your choice before the answer comes.
  const save = useCallback(
    (change: Change, now?: (s: Settings) => Settings) => {
      pending.current += 1;
      setSaving((n) => n + 1);
      let before: Settings | null = null;
      if (now)
        setSettings((had) => {
          before = had;
          return had ? now(had) : had;
        });
      const finish = change.palette && previewPalette(change.palette);
      const sent = sending();
      const write = queue.then(() => post(change, phone)).finally(sent);
      queue = write.catch(() => undefined);
      return write.then(async (saved) => {
        finish?.(saved.ok ? saved.state?.palette : undefined);
        pending.current -= 1;
        setSaving((n) => n - 1);
        painted.current = asked.current; // (a look asked before this answer is older than it)
        if (saved.ok && saved.state) {
          // A successful off and on can both happen while the conversation is hidden.
          // Deliver both in save order so the hidden renderer releases resources and can retry.
          window.dispatchEvent(new CustomEvent(SOUL_SAVED, { detail: soulView(saved.state) }));
          if (!pending.current) {
            setSettings(saved.state);
            setCurrent(true);
            if (!phone) remember('settings', saved.state); // (this page may have been left meanwhile)
          } else if (change.palette) {
            // The next press can fail while offline. Retain this confirmed choice underneath it.
            const palette = saved.state.palette;
            setSettings((had) => had && { ...had, palette });
          }
          setSaved((n) => n + 1);
          return true;
        }
        if (!here.current) return false;
        say(saved.why || 'That could not be saved.');
        if (!pending.current) {
          if (before) setSettings(before); // (put back as it was at once; the fresh look follows)
          try {
            const mine = ++asked.current;
            const answer = await show(true, phone);
            if (!here.current || pending.current || mine <= painted.current) return false;
            painted.current = mine;
            setSettings(answer);
            setCurrent(true);
          } catch {
            /* the next look will bring it */
          }
        }
        return false;
      });
    },
    [phone, say]
  );

  return { settings, current, save, notice, say, saving: saving > 0, saved, refresh };
}
