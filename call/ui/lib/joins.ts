import type { Room, TokenSourceConfigurable } from 'livekit-client';

// Talking from this Mac's menu bar, their window opens on that conversation (app/api/token inMenuBar). Only a page that is
// joining now may be given it: LiveKit's session asks for a pass as the page is made, behind a closed window too, keeps it
// for minutes and joins with that one, so a pass from before is another room's. The page says that it joins (JOINS), and
// told that a conversation waits for it, it asks for its pass anew.
export const JOINS = 'X-Viv-Joins';

declare global {
  interface Window {
    vivResume?: () => void;
    vivLeave?: () => Promise<void> | undefined;
  }
}

type Pass = Awaited<ReturnType<TokenSourceConfigurable['fetch']>>;

// One lifetime per page, including a possible return from the back-forward cache.
export function pageJoins() {
  let visit = new AbortController();
  // LiveKit can queue a second fetch behind a refresh until after pageshow.
  // Its caller may reuse the same options object on the next visit.
  const requests = new WeakMap<object, AbortSignal>();
  let next: Promise<Pass> | undefined;
  let ready: ((pass: Pass) => void) | undefined;

  function follow(room: Pick<Room, 'disconnect'>, goodbye: () => void, back: () => void) {
    let leaving: Promise<void> | undefined;
    const close = () => {
      if (visit.signal.aborted) return leaving;
      // useSession prefetches on disconnect. Share the next authorized join instead of
      // issuing a POST from a closing page or fetching on a potentially revoked return.
      next ??= new Promise<Pass>((resolve) => {
        ready = resolve;
      });
      visit.abort();
      goodbye();
      leaving = room.disconnect();
      return leaving;
    };
    const restore = () => {
      if (!visit.signal.aborted) return;
      visit = new AbortController();
      back();
    };
    // A cancelled beforeunload keeps the room. LiveKit still handles freeze itself.
    // The Mac can end WebKit without pagehide. Let the retiring window await the same Leave.
    window.vivLeave = close;
    window.vivResume = restore;
    window.addEventListener('pagehide', close);
    window.addEventListener('pageshow', restore);
    return () => {
      if (window.vivResume === restore) delete window.vivResume;
      if (window.vivLeave === close) delete window.vivLeave;
      window.removeEventListener('pagehide', close);
      window.removeEventListener('pageshow', restore);
    };
  }

  function askedAnew<Source extends TokenSourceConfigurable>(
    source: Source,
    now: () => boolean
  ): Source {
    const kept = source.fetch.bind(source);
    source.fetch = async (options, force?: boolean) => {
      // Hold the SDK's speculative request outside its token-cache lock.
      if (force && next) return next;
      const { signal } = visit;
      signal.throwIfAborted();
      try {
        const request = { ...options };
        requests.set(request, signal);
        const pass = await kept(request, force || !!next || now());
        signal.throwIfAborted();
        ready?.(pass);
        ready = next = undefined;
        return pass;
      } catch (error) {
        if (force && signal.aborted && next) return next;
        throw error;
      }
    };
    return source;
  }
  return {
    follow,
    askedAnew,
    signalFor: (request: object) => requests.get(request)!,
    get signal() {
      return visit.signal;
    },
  };
}
