import { useState } from 'react';
import { SAY } from '@/lib/start-call';
import { useLate } from './use-late';

// Her parts change in about a minute (an update, a restart), and she is back in this page by herself.
const AWAY_MS = 90_000;
const FIRST_MS = 10_000;
const BY_ITSELF: string[] = [SAY.waiting, SAY.starting, SAY.failed, SAY.again, SAY.updating];

/** What is seen while she is not here: `late`, that it takes long, and `quiet`, that what the page would say needs nobody
 * and is not said yet. The conversation stands and what is typed goes to her by itself, so a page that was with her before
 * speaks only once she has been away longer than that. `keeps`, as it was while she was here: not so while they talk, for
 * the microphone goes off with the room, and why is said as soon as at a first opening. `away`: behind a closed window,
 * where nobody waits. A window that opens with a start of hers behind it (vivStarts) is as one that was with her: the last of
 * the conversation stands in it already. */
export function useJoining(ready: boolean, away: boolean, problem = '', keeps = true) {
  const [been, setBeen] = useState(() => typeof window !== 'undefined' && !!window.vivStarts);
  if (ready && been !== keeps) setBeen(keeps);
  const late = useLate(!ready && !away, been ? AWAY_MS : FIRST_MS);
  return { late, quiet: been && !late && BY_ITSELF.includes(problem) };
}
