import { useEffect, useState } from 'react';
import type { AgentState } from '@livekit/components-react';

const LASTS = 1_000; // ms: a breath is shorter

/** Her state as the page shows it. Who tells something for a while is thought about at every breath, and stopped as they go on:
 *  where they speak (`told`) her thinking shows once it has lasted, so 'Thinking...' and Stop do not flash as they talk. Once
 *  shown it stays shown, and so it does behind her own words: she goes on with what she has begun. */
export function useThought(state: AgentState, told: boolean): AgentState {
  const thinks = state === 'thinking';
  const [shown, setShown] = useState(false);
  const now = state === 'speaking' || (thinks && (shown || !told));
  if (now !== shown) setShown(now);
  useEffect(() => {
    if (!thinks || now) return;
    const wait = setTimeout(() => setShown(true), LASTS);
    return () => clearTimeout(wait);
  }, [thinks, now]);
  return thinks && !now ? 'listening' : state;
}
