import { useState } from 'react';
import { EARS_MS } from '@/lib/native-call';
import { SAY } from '@/lib/start-call';
import { useLate } from './use-late';

const FIRST_MS = 10_000;
const BY_ITSELF: string[] = ['', SAY.waiting, SAY.starting, SAY.failed, SAY.again, SAY.updating];

/** What is seen while she is not here. She comes to the page by herself, and what is typed or said meanwhile goes to her, so
 * nothing is said of it (`quiet`) and there is nothing to press: for as long as a tap on Talk waits for her (EARS_MS), and as
 * long as the app says that a start of hers is at work (vivStarts). After that, `says` tells it, with the one thing to do where its button
 * is there (`button`; a problem has to be known for it too). `keeps`: not so in a phone's call, nor where a talk loses its microphone
 * with the room. `away`: behind a closed window, where nobody waits. */
export function useJoining(
  ready: boolean,
  away: boolean,
  problem = '',
  keeps = true,
  button = true
) {
  const [kept, setKept] = useState(keeps);
  if (ready && kept !== keeps) setKept(keeps);
  // A phone showing the last conversation can explain the wait after its first probe.
  const returning = kept && typeof window !== 'undefined' && !!window.vivLast;
  const late = useLate(!ready && !away, returning ? 5_000 : kept ? EARS_MS : FIRST_MS);
  const comes = BY_ITSELF.includes(problem);
  const starts = typeof window !== 'undefined' && !!window.vivStarts;
  const quiet = kept && comes && (!late || starts);
  const gone = kept && comes && button && !!problem && problem !== SAY.updating;
  const known = problem && problem !== SAY.waiting;
  return { late: late && !quiet, quiet, says: gone ? SAY.lost : known ? problem : SAY.failed };
}
