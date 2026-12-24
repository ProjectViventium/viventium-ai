import type { TokenSourceConfigurable } from 'livekit-client';

// Talking from this Mac's menu bar, their window opens on that conversation (app/api/token inMenuBar). Only a page that is
// joining now may be given it: LiveKit's session asks for a pass as the page is made, behind a closed window too, keeps it
// for minutes and joins with that one, so a pass from before is another room's. The page says that it joins (JOINS), and
// told that a conversation waits for it, it asks for its pass anew.
export const JOINS = 'X-Viv-Joins';

/** The same source of passes, asked anew while `now` holds. */
export function askedAnew<Source extends TokenSourceConfigurable>(
  source: Source,
  now: () => boolean
): Source {
  const kept = source.fetch.bind(source);
  source.fetch = (options, force?: boolean) => kept(options, force || now());
  return source;
}
