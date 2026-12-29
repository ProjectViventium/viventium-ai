'use client';

import { useEffect, useRef, useState } from 'react';
import { usePathname } from 'next/navigation';
import { ChevronRight } from 'lucide-react';
import { AnimatePresence, MotionConfig, motion } from 'motion/react';
import { Filaments } from '@/components/app/filaments';
import { Mark } from '@/components/app/mark';
import './approved-settings.css';
import { Brain } from './components/brain';
import { Channels } from './components/channels';
import { Character, Fun } from './components/character';
import { goToAccount, restsAt } from './components/choices';
import { Field } from './components/field';
import { Segmented } from './components/glass';
import { OnPhone, useAhead } from './components/on-phone';
import { PhoneAccess } from './components/phone-access';
import { System } from './components/system';
import { Media, Voice } from './components/voice';
import { chatStatus, selectedMind } from './lib/connection';
import { readAhead } from './lib/kept';
import { useSettings } from './lib/use-settings';

// Settings. One calm column under the mark: where Viventium runs, then from the surface down: the face
// and personality, channels, voice, photos and videos, the brain and accounts. There is no Edit and no Save: a setting
// is its own editor, and a change keeps itself.

const WAITING: Record<string, string> = {
  settling: 'Saved.',
  call: 'Saved. It changes once your talk is over.',
  work: 'Saved. It switches over when the work in progress is done.',
};

// The iPhone's row of names, and the part each leads to.
const JUMPS = {
  Soulface: 'personality',
  Personality: 'personalities',
  Channels: 'channels',
  Voice: 'voice',
  Brain: 'brain',
  Accounts: 'accounts',
};

export default function SettingsPage() {
  const phone = usePathname() === '/settings/phone';
  return phone ? (
    <PhoneAccess>
      {(offline) => (
        <OnPhone offline={offline}>
          {(covered) => <Settings phone offline={offline} covered={covered} />}
        </OnPhone>
      )}
    </PhoneAccess>
  ) : (
    <Settings />
  );
}

function Settings({
  phone = false,
  offline = false,
  covered = false,
}: {
  phone?: boolean;
  offline?: boolean;
  covered?: boolean;
}) {
  const { settings, current, save, notice, saved, saving } = useSettings(phone, offline, covered);
  useAhead(current);
  const [media, setMedia] = useState(false);
  const [fun, setFun] = useState(false);
  const [flash, setFlash] = useState(false);
  useEffect(() => {
    if (!saved) return;
    window.dispatchEvent(new Event('viv:look'));
    setFlash(true);
    const timer = setTimeout(() => setFlash(false), 1800);
    return () => clearTimeout(timer);
  }, [saved]);
  // That a change waits is said behind the change, long enough to be read, and not for as long as it waits. What it waits
  // for is known some seconds after the press, and after a sign-in only once that is done: said then, for as long.
  const applying = current ? settings?.applying : undefined; // (a kept view may be of the middle of a switch long over)
  const waits =
    applying &&
    (applying.state !== 'waiting' ? '' : applying.now ? 'now' : applying.for || 'settling');
  const had = useRef({ waits, saved });
  const [told, setTold] = useState(false);
  useEffect(() => {
    const before = had.current;
    had.current = { waits, saved };
    const began = before.waits !== undefined && before.waits !== waits && waits !== 'settling';
    // (a save that joins the wait begins it anew, so one that finds it as it was, a voice in a talk, is in use already)
    const joined = saved !== before.saved && (waits === 'settling' || waits === 'now');
    if (!waits || !(joined || began)) return;
    setTold(true);
    const read = setTimeout(() => setTold(false), 4500);
    return () => {
      clearTimeout(read);
      setTold(false);
    };
  }, [waits, saved]);
  // Settings arrive after the first paint. Handle both a direct link and later toolbar searches.
  const drawn = !!settings;
  useEffect(() => {
    if (!drawn) return;
    function jump(arriving: boolean) {
      const target = window.location.hash.slice(1);
      if (target === 'accounts' || target.startsWith('account-')) {
        goToAccount(target === 'accounts' ? undefined : target.slice(8), undefined, arriving);
        return;
      }
      const part = document.getElementById(target);
      if (!part) return;
      if (target === 'media') setMedia(true);
      if (target === 'fun') setFun(true);
      window.scrollTo({ top: target === 'personality' ? 0 : restsAt(part) });
    }
    jump(true); // (opened at a part: a link from another page, a reload)
    const again = () => jump(false); // (the toolbar's search, on this page)
    window.addEventListener('hashchange', again);
    return () => window.removeEventListener('hashchange', again);
  }, [drawn]);
  useEffect(() => {
    if (current && !phone) void readAhead();
  }, [current, phone]);
  const mind = settings && selectedMind(settings);
  const chat = settings && chatStatus(settings);
  const profile = settings?.profiles.find((p) => p.id === settings.profile);
  const line = notice
    ? { tone: 'warn', text: notice }
    : offline
      ? { tone: 'warn', text: 'Mac unavailable. Check the connection to your paired Mac.' }
      : applying?.state === 'failed'
        ? { tone: 'warn', text: applying.why || 'It could not switch over.' }
        : applying?.state === 'restarting'
          ? { tone: 'busy', text: 'Switching over. Up to half a minute.' }
          : applying?.state === 'waiting' && told
            ? {
                tone: 'busy',
                text: applying.now
                  ? 'Saved. Used from the next reply on.'
                  : (WAITING[applying.for ?? 'settling'] ?? 'Saved.'),
              }
            : {
                tone: '',
                text: settings?.mix ? 'Your own choice for each part.' : (profile?.line ?? ''),
              };

  return (
    <MotionConfig reducedMotion="user">
      <Field />
      <AnimatePresence>
        {(line.tone || (!saving && flash)) && (
          <motion.div
            key={line.tone ? line.text : 'saved'}
            className="vs-toast"
            data-tone={line.tone}
            initial={{ opacity: 0, y: -10 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -10 }}
          >
            {line.tone ? line.text : 'Saved'}
          </motion.div>
        )}
      </AnimatePresence>
      <main
        className={phone ? 'vs-col vs-desktop vs-companion' : 'vs-col vs-desktop'}
        inert={!!settings && !current}
      >
        {phone && settings && (
          <nav className="vs-phone-jump" aria-label="Settings sections">
            {Object.entries(JUMPS).map(([name, id]) => (
              <button
                type="button"
                key={name}
                onClick={() => document.getElementById(id)?.scrollIntoView({ block: 'start' })}
              >
                {name}
              </button>
            ))}
          </nav>
        )}
        <header className="vs-top">
          <Filaments />
          {phone ? (
            <Mark featured size={60} busy={applying?.state === 'restarting'} />
          ) : (
            <a
              className="vs-brand-link"
              href="https://viventium.ai"
              target="_blank"
              rel="noreferrer"
              aria-label="Visit Viventium AI"
            >
              <Mark featured size={92} busy={applying?.state === 'restarting'} />
            </a>
          )}
          <span className="vs-word">Viventium AI</span>
          {settings && (
            <>
              {/* (parts moved off a profile's places are "Custom": always one of these is lit) */}
              <Segmented
                label="Where Viventium AI runs"
                value={settings.mix ? 'mix' : settings.profile}
                options={[
                  ...settings.profiles,
                  ...(settings.mix ? [{ id: 'mix', name: 'Custom' }] : []),
                ]}
                onChange={(id) =>
                  id !== 'mix' && save({ profile: id }, (s) => ({ ...s, profile: id, mix: false }))
                }
              />
              <div className="vs-routing" role="status" aria-live="polite">
                <span className="vs-line" data-tone={line.tone}>
                  {line.text}
                </span>
                {chat && !line.tone && (
                  <a href="#brain">
                    <b>{mind?.model ?? 'Chat'}</b>
                    <span>
                      · {saving ? 'Saving…' : chat.label}
                      {(saving || !chat.warn) && <ChevronRight size={14} />}
                    </span>
                    {!saving && chat.warn && (
                      <span className="vs-warn">
                        <i>· </i>
                        {chat.warn}
                        <ChevronRight size={14} />
                      </span>
                    )}
                  </a>
                )}
              </div>
            </>
          )}
          {!settings && line.tone && (
            // (nothing could be read: said so, never a value drawn from nothing; a wait is never put into words)
            <p className="vs-line" data-tone="warn" role="status">
              {line.text}
            </p>
          )}
        </header>
        {settings && (
          <>
            <Character settings={settings} current={current} save={save} />
            <Fun settings={settings} save={save} open={fun} onOpen={setFun} />
            <Channels settings={settings} save={save} />
            <Voice settings={settings} current={current} save={save} />
            <Media settings={settings} save={save} open={media} onOpen={setMedia} />
            <Brain settings={settings} save={save} />
            <System settings={settings} save={save} saving={saving} />
          </>
        )}
      </main>
    </MotionConfig>
  );
}
