import { useEffect, useRef, useState } from 'react';
import { owe } from '../lib/last';
import { useOnPhone } from './on-phone';

// Words that keep themselves as they are typed. What the Mac did not get stays in the box and is sent again: when a
// phone's Mac is back, and when the box is left (left while its Mac is away: as it is back, lib/last.ts).
export function useTyped(value: string, onSave: (text: string) => Promise<boolean>) {
  const [text, setText] = useState(value);
  const [kept, setKept] = useState(false);
  const typing = useRef(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const waiting = useRef<(() => void) | null>(null); // (typed, and not on its way yet)
  const phone = useOnPhone();
  const offline = !!phone?.offline;
  const left = useRef(false);
  useEffect(() => {
    if (!typing.current) setText(value);
  }, [value]);
  const change = (next: string) => {
    typing.current = true;
    setText(next);
    setKept(false);
    if (timer.current) clearTimeout(timer.current);
    const keep = async () => {
      waiting.current = null;
      const ok = await onSave(next);
      if (timer.current !== mine) return; // (typed on meanwhile: those words are kept next, and stay as typed)
      if (ok) typing.current = false;
      else if (!left.current) waiting.current = keep;
      else if (phone) owe(keep);
      setKept(ok);
    };
    const mine = setTimeout(keep, 900);
    timer.current = mine;
    waiting.current = keep;
  };
  useEffect(() => {
    left.current = false;
    return () => {
      left.current = true;
    };
  }, []);
  useEffect(() => {
    const send = () => {
      if (timer.current) clearTimeout(timer.current);
      waiting.current?.();
    };
    const hidden = () => {
      if (document.hidden) send();
    };
    document.addEventListener('visibilitychange', hidden);
    window.addEventListener('pagehide', send);
    send();
    return () => {
      document.removeEventListener('visibilitychange', hidden);
      window.removeEventListener('pagehide', send);
      send();
    };
  }, [offline]);
  return { text, kept, change };
}
