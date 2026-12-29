import { useEffect, useState } from 'react';
import type { AgentState } from '@livekit/components-react';

const LASTS = 1_000; // ms: a breath is shorter
const TOLD = 500; // ms: whose voice it is reaches the page this much behind her pause
const PAUSES = 5_000; // ms: a pause of hers that ends in nothing is over by then (call/ears.py)

/** Her state as the page shows it. Who tells something for a while is thought about at every breath, and stopped as they go on:
 *  where they speak (`told`) her thinking shows once it has lasted, so 'Thinking...' and Stop do not flash as they talk. Once
 *  shown it stays shown, and so it does behind her own words: she goes on with what she has begun. But not while they speak
 *  themselves (`voice`) for longer than a breath: then she listens, and it comes again once they are through. */
export function useThought(state: AgentState, told: boolean, voice = false): AgentState {
  const thinks = state === 'thinking';
  const [shown, setShown] = useState(false);
  const [talk, setTalk] = useState(false);
  if (talk && !voice) setTalk(false);
  useEffect(() => {
    if (!voice) return;
    const wait = setTimeout(() => setTalk(true), LASTS);
    return () => clearTimeout(wait);
  }, [voice]);
  const now = state === 'speaking' || (thinks && (!told || (shown && !talk)));
  if (now !== shown) setShown(now);
  useEffect(() => {
    if (!thinks || now || voice) return;
    const wait = setTimeout(() => setShown(true), LASTS);
    return () => clearTimeout(wait);
  }, [thinks, now, voice]);
  return thinks && !now ? 'listening' : state;
}

/** Whether she may only be pausing: a sound of theirs (`voice`) while she speaks makes her listen, and she goes on where it was
 *  no word for her. Until then what waits for the end of her words still waits, 5 s at most; an end of her own is known
 *  after half a second. */
export function usePaused(state: AgentState, voice: boolean): boolean {
  const [near, setNear] = useState(voice); // (their voice is on, or was within the last second)
  const [pause, setPause] = useState<'' | 'any' | 'theirs'>('');
  if (voice && !near) setNear(true);
  useEffect(() => {
    if (voice || !near) return;
    const wait = setTimeout(() => setNear(false), LASTS);
    return () => clearTimeout(wait);
  }, [voice, near]);
  const listens = state === 'listening';
  if (state === 'speaking' && pause !== 'any') setPause('any'); // (should she stop now)
  if (state !== 'speaking' && !listens && pause) setPause('');
  if (listens && pause === 'any' && near) setPause('theirs');
  const paused = listens && !!pause;
  useEffect(() => {
    if (!paused) return;
    const wait = setTimeout(() => setPause(''), pause === 'theirs' ? PAUSES : TOLD);
    return () => clearTimeout(wait);
  }, [paused, pause]);
  return paused;
}

/** Her line that is still being said, by its id ('' for none): the newest here, until it has stood for a moment with her not
 *  speaking (`speaks`). Her first word can be here before her state says so, and her last one after it says no more. */
export function useSaying(
  lines: { id: string; message: string; type?: string }[],
  speaks: boolean
): string {
  const { id = '', message } = lines.findLast((line) => line.type === 'agentTranscript') ?? {};
  const [over, setOver] = useState('');
  useEffect(() => {
    if (!id || speaks) return;
    const wait = setTimeout(() => setOver(id), TOLD);
    return () => clearTimeout(wait);
  }, [id, message, speaks]);
  return id === over ? '' : id;
}
