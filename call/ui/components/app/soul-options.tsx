'use client';

import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { ChevronRight } from 'lucide-react';
import type { Settings } from '@/app/settings/lib/api';
import { OLD, recall } from '@/app/settings/lib/last';
import { ACTIVITIES } from '@/lib/soul/state.js';
import { type FaceSize, conversationSettings, faceSizes } from './conversation-state';
import './soul-options.css';

// The same snapshot Settings opens with, already kept by call-mode. Read once per opening; an old one is asked for anew.
function mood(s: Settings | null) {
  const c = s?.character;
  if (!c?.on) return;
  const age = Date.now() - Date.parse(c.as_of);
  if (age >= 0 && age < OLD) return c.bands.find((b) => b.on && b.id === 'mood')?.word;
}

export default function SoulOptions({
  size,
  onSize,
  activity,
  close,
}: {
  size: FaceSize;
  onSize: (size: FaceSize) => void;
  activity?: string;
  close: () => void;
}) {
  const panel = useRef<HTMLDivElement>(null);
  const place = useRef<DOMRect>(undefined);
  const [kept] = useState(() => recall<Settings>('settings'));
  const [word, setWord] = useState(() => mood(kept));
  useEffect(() => {
    if (word || kept?.character?.on === false) return;
    const asked = new AbortController();
    fetch('/api/settings?fresh=1', { cache: 'no-store', signal: asked.signal })
      .then(conversationSettings)
      .then((s) => s && setWord(mood(s)))
      .catch(() => undefined);
    return () => asked.abort();
  }, [word, kept]);
  // Her face goes to its other place; the menu stays, so the next press finds the size it was aimed at.
  useLayoutEffect(() => {
    const was = place.current;
    if (!was) return;
    const { style } = panel.current!;
    const now = panel.current!.getBoundingClientRect();
    style.marginLeft = `${(parseFloat(style.marginLeft) || 0) + was.left - now.left}px`;
    style.marginTop = `${(parseFloat(style.marginTop) || 0) + was.top - now.top}px`;
  }, [size]);
  const visible = usePathname() === '/' && !!activity;
  useLayoutEffect(() => {
    if (!visible) {
      close();
      return;
    }
    const box = panel.current!;
    const locus = box.parentElement!;
    box.querySelector<HTMLInputElement>(':checked')?.focus({ preventScroll: true });
    // (a size change can replace the button that opened us)
    const face = () => locus.querySelector<HTMLButtonElement>('.vx-soul-touch, .vx-compact-touch');
    const events = new AbortController();
    const listen = { capture: true, signal: events.signal };
    window.addEventListener(
      'pointerdown',
      (e) => {
        if (box.contains(e.target as Node)) return;
        // Pressed on the face to put this away: that is all this press does (conversation-orbit.tsx FaceTap).
        if (face()?.contains(e.target as Node)) e.preventDefault();
        close();
      },
      listen
    );
    window.addEventListener(
      'keydown',
      (e) => {
        if (e.key !== 'Escape') return;
        e.preventDefault();
        e.stopPropagation();
        close();
      },
      listen
    );
    window.addEventListener('wheel', close, listen);
    window.addEventListener(
      'scroll',
      (e) => {
        // The transcript follows its last line by itself when the face changes size.
        if (!(e.target as Element).matches?.('[data-slot="message-scroller-viewport"]')) close();
      },
      listen
    );
    return () => {
      events.abort();
      face()?.focus({ preventScroll: true });
    };
  }, [close, visible]);
  return (
    <div className="vx-actions vx-soul-options" role="dialog" aria-label="Soulface" ref={panel}>
      <header>
        <strong>Soulface</strong>
        <span>{word || ACTIVITIES.find((a) => a.id === activity)?.word || 'here'}</span>
      </header>
      <div role="radiogroup" aria-label="Soulface size">
        {faceSizes.map(({ id, name }) => (
          <label key={id}>
            <input
              type="radio"
              name="face-size"
              value={id}
              checked={size === id}
              onChange={() => {
                place.current = panel.current!.getBoundingClientRect();
                onSize(id);
              }}
            />
            {name}
          </label>
        ))}
      </div>
      <hr />
      <Link href="/settings#soulface" prefetch={false} onClick={close}>
        Change Soulface
        <ChevronRight aria-hidden size={15} />
      </Link>
    </div>
  );
}
