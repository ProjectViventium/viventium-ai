'use client';

import {
  type ComponentType,
  type ReactNode,
  createContext,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from 'react';
import Link from 'next/link';
import { ArrowLeft } from 'lucide-react';
import { askPage } from '../lib/api';
import { OLD, chosenSince, recall, remember, settle, tell, toldAt } from '../lib/last';

// The same pages on the iPhone. Its app shows these settings at one address, so there a page of its own (Memory,
// Scheduling) opens in their place and goes back to where they were; what it shows comes by the paired phone's own route
// (app/api/token/settings). On the Mac each is a page with its address, as ever.
// offline: its Mac does not answer. covered: another page stands over this one, which rests until it is seen again.
type Here = {
  go: (page: string, from: HTMLElement) => void;
  back: () => void;
  warn: (why: string) => void;
  from: string;
  offline: boolean;
  covered: boolean;
};
const Phone = createContext<Here | null>(null);
export const useOnPhone = () => useContext(Phone);

type Page = { name: string; get: () => Promise<{ default: ComponentType }> };
const PAGES: Record<string, Page> = {
  memory: { name: 'Memory', get: () => import('../memory/page') },
  scheduling: { name: 'Scheduling', get: () => import('../scheduling/page') },
  subconscious: { name: 'Subconscious', get: () => import('../subconscious/page') },
  prompts: { name: 'Prompts', get: () => import('../prompts/page') },
  'subconscious/live': {
    name: 'Live',
    get: () => {
      void import('../subconscious/live/scene').catch(() => null); // (what it is drawn with)
      return import('../subconscious/live/page');
    },
  },
};
const ready: Record<string, ComponentType> = {}; // (fetched while the settings stand: a tap then opens it at once)
const get = async (page: string) => (ready[page] ??= (await PAGES[page].get()).default);

export function OnPhone({
  offline,
  children,
}: {
  offline: boolean;
  children: (covered: boolean) => ReactNode; // covered: a page of its own stands in its place
}) {
  const [open, setOpen] = useState<string[]>([]); // the pages opened one from another, the last on top
  const [warning, warn] = useState('');
  useEffect(() => {
    if (!warning) return;
    const timer = setTimeout(() => warn(''), 7000);
    return () => clearTimeout(timer);
  }, [warning]);
  const deep = useRef(0);
  const at = useRef<{ from: HTMLElement; top: number; scroll: number }[]>([]); // where each was left
  const want = useRef(''); // the page asked for last: one that comes late never opens over another
  const face = useRef(false);
  useEffect(() => {
    const show = () => {
      want.current = '';
      face.current = true;
      setOpen([]);
    };
    window.addEventListener('viv:choose-soulface', show);
    return () => window.removeEventListener('viv:choose-soulface', show);
  }, []);
  const lost = useRef(offline); // (as it is when a page has come, not when it was asked for)
  useEffect(() => {
    lost.current = offline;
    if (!offline) settle();
  }, [offline]);
  const go = useCallback(async (page: string, from: HTMLElement) => {
    // Save the actual row when tapped. A scroll event may still be queued and an earlier card can resize.
    at.current[deep.current] = {
      from,
      top: from.getBoundingClientRect().top,
      scroll: window.scrollY,
    };
    want.current = page;
    const it = await get(page).catch(() => null);
    if (want.current !== page) return;
    if (it) setOpen((had) => (had[had.length - 1] === page ? had : [...had, page]));
    // (not there: this page has stood here since before its Mac was updated, and is made anew)
    else if (!lost.current) window.location.reload();
  }, []);
  const back = useCallback(() => {
    want.current = '';
    setOpen((had) => had.slice(0, -1));
  }, []);
  useLayoutEffect(() => {
    const left = open.length < deep.current ? at.current[open.length] : undefined;
    // (measured where it rests: its entrance, drawn a little smaller, would hold a row of a long page 40 px lower)
    left?.from
      .closest('main')
      ?.getAnimations()
      .forEach((one) => one.finish());
    const back = left?.from.isConnected
      ? window.scrollY + left.from.getBoundingClientRect().top - left.top
      : (left?.scroll ?? 0);
    const target = face.current && document.getElementById('personality');
    face.current = false;
    if (target) target.scrollIntoView({ block: 'start', behavior: 'instant' });
    else window.scrollTo({ top: back, behavior: 'instant' });
    at.current.length = open.length;
    deep.current = open.length;
    // (the iPhone's own controls stand below the settings, never below a page of its own: its app reads the title)
    const part = PAGES[open[open.length - 1]]?.name;
    document.title = part ? `Settings · ${part}` : 'Viventium AI';
  }, [open]);
  // (each page is told of itself: whether another stands over it, and where its way back leads)
  const here = (n: number): Here => ({
    go,
    back,
    warn,
    from: PAGES[open[n - 1]]?.name ?? 'Settings',
    offline,
    covered: n < open.length - 1,
  });
  return (
    <>
      <Phone.Provider value={here(-1)}>
        <div hidden={!!open.length}>{children(!!open.length)}</div>
      </Phone.Provider>
      {/* (each stays as it was left while another stands over it) */}
      {open.map((page, i) => {
        const Page = ready[page];
        return (
          <Phone.Provider key={page} value={here(i)}>
            <div hidden={i < open.length - 1}>
              <Page />
            </div>
          </Phone.Provider>
        );
      })}
      {warning && (
        <div className="vs-toast" data-tone="warn" role="alert">
          {warning}
        </div>
      )}
    </>
  );
}

// Fetched ahead once the Mac has answered, one after the other: a tap on a page then opens it, with what it shows.
export function useAhead(current: boolean) {
  const phone = !!useOnPhone();
  useEffect(() => {
    if (!phone || !current) return;
    let here = true;
    void (async () => {
      for (const page of Object.keys(PAGES)) {
        await get(page).catch(() => null);
        if (!here) return;
        const what = page === 'subconscious/live' ? 'brain' : page;
        // (never while it waits behind the chat; what her brain did last, and what is older than a minute, is asked for anew)
        const asked = Date.now();
        if (document.hidden || (what !== 'brain' && recall(what) && asked - toldAt(what) < OLD))
          continue;
        const reply = await askPage(what, true).catch(() => null);
        const read = reply?.ok ? await reply.json().catch(() => null) : null;
        if (!read || !here || (recall(what) && chosenSince(asked))) continue;
        remember(what, read);
        tell(what);
      }
    })();
    return () => {
      here = false;
    };
  }, [phone, current]);
}

// The way to a page of its own.
export function To({
  page,
  className,
  children,
}: {
  page: string;
  className?: string;
  children: ReactNode;
}) {
  const phone = useOnPhone();
  return phone ? (
    <button type="button" className={className} onClick={(e) => phone.go(page, e.currentTarget)}>
      {children}
    </button>
  ) : (
    <Link href={`/settings/${page}`} className={className}>
      {children}
    </Link>
  );
}

// The way back on a phone, where the settings' own row of parts stands. (On the Mac the toolbar holds it.)
export function Back() {
  const phone = useOnPhone();
  if (!phone) return null;
  return (
    <nav className="vs-phone-jump" data-back="true">
      <button type="button" onClick={phone.back}>
        <ArrowLeft size={17} />
        {phone.from}
      </button>
    </nav>
  );
}
