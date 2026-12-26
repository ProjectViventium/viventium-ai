'use client';

import {
  type ComponentProps,
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
} from 'react';
import {
  type ByteStreamReader,
  ParticipantKind,
  type Room,
  RoomEvent,
  RpcError,
} from 'livekit-client';
import { useSessionContext } from '@livekit/components-react';
import { FileText, textOf } from '@/components/app/file-text';
import {
  ASK,
  NOT_YET,
  type Offered,
  add,
  ask,
  drawn,
  healer,
  picture,
  unknown,
} from '@/lib/offered-files';
import { type ReplyFiles, repeatsDownload } from '@/lib/offered-once';

// One handler per file's topic, shared by every link to that file. LiveKit allows one per topic and throws on a second,
// so a reply that showed the same file twice (her retelling a reply that was only its link) took the page down.
// The bytes go to the link that asked for them.
// (show: its bytes are for drawing a picture on the page, not a requested download; read: for reading its text here)
type DownloadRequest = {
  id: number;
  reading: boolean;
  show?: boolean;
  read?: boolean;
  label?: string;
};
type Waiter = {
  waiting: () => DownloadRequest | undefined;
  receive: (reader: ByteStreamReader, request: DownloadRequest) => Promise<void>;
  retry: () => void;
};
const shared = new WeakMap<Room, Map<string, Set<Waiter>>>();
let nextRequest = 0;

function listen(room: Room, topic: string, waiter: Waiter): () => void {
  let topics = shared.get(room);
  if (!topics) shared.set(room, (topics = new Map()));
  let waiters = topics.get(topic);
  if (!waiters) {
    const fresh = new Set<Waiter>();
    waiters = fresh;
    topics.set(topic, fresh);
    room.registerByteStreamHandler(topic, async (reader, sender) => {
      if (room.remoteParticipants.get(sender.identity)?.kind !== ParticipantKind.AGENT) return;
      const requestId = reader.info.attributes?.request_id;
      const waiting = [...fresh].flatMap((link) => {
        const request = link.waiting();
        return request ? [{ link, request }] : [];
      });
      // An older agent sends the same file without an ID. Give its stream to the oldest request.
      const [first, ...others] =
        requestId === undefined
          ? waiting.sort((a, b) => a.request.id - b.request.id)
          : waiting.filter(({ request }) => String(request.id) === requestId);
      if (!first) return;
      for (const { link } of others) link.retry();
      await first.link.receive(reader, first.request);
    });
  }
  const mine = waiters;
  mine.add(waiter);
  return () => {
    mine.delete(waiter);
    if (mine.size === 0) {
      topics.delete(topic);
      room.unregisterByteStreamHandler(topic);
    }
  };
}

// Which files she offered, per room, as her agent tells this page (lib/offered-files.ts: how a link is drawn).
const offeredIn = new WeakMap<Room, Offered>();
const healers = new WeakMap<Room, ReturnType<typeof healer>>();
const watching = new Set<() => void>();
function watch(changed: () => void) {
  watching.add(changed);
  return () => {
    watching.delete(changed);
  };
}

/** Her agent's word on which files she offered, for this page's room: asked for once the page listens (again until she
 *  answers: a word sent before it listened is never needed), after every reconnect, and whenever a link names an id it
 *  does not know (her answer is the truth); her own words as they come (the whole set when she joins, each new one). */
export function useOfferedFiles(on: boolean) {
  const { room } = useSessionContext();
  useEffect(() => {
    if (!on || !room) return;
    let here = true;
    const update = (ids: unknown, whole: boolean, pictures?: unknown) => {
      offeredIn.set(room, add(offeredIn.get(room) ?? NOT_YET, ids, whole, pictures));
      watching.forEach((changed) => changed());
    };
    room.registerTextStreamHandler('viv.files', async (reader, sender) => {
      try {
        const told: { ids?: unknown; whole?: unknown; pictures?: unknown } = JSON.parse(
          await reader.readAll()
        );
        if (here && room.remoteParticipants.get(sender.identity)?.kind === ParticipantKind.AGENT)
          update(told.ids, told.whole === true, told.pictures);
      } catch {
        // (only her agent's list of ids: anything else is left alone)
      }
    });
    const answer = async () => {
      const agent = [...room.remoteParticipants.values()].find(
        (person) => person.kind === ParticipantKind.AGENT
      );
      if (!agent) throw new Error('her agent is not in the room yet');
      return room.localParticipant.performRpc({
        destinationIdentity: agent.identity,
        method: 'viv.files',
        payload: ASK,
        responseTimeout: 10_000,
      });
    };
    const heal = healer(() =>
      ask(
        answer,
        (ids, pictures) => update(ids, true, pictures),
        () => here,
        500,
        20
      )
    );
    healers.set(room, heal);
    const reconnected = () => heal.fresh();
    room.on(RoomEvent.Reconnected, reconnected);
    void ask(
      answer,
      (ids, pictures) => update(ids, true, pictures),
      () => here
    );
    return () => {
      here = false;
      heal.stop();
      if (healers.get(room) === heal) healers.delete(room);
      room.off(RoomEvent.Reconnected, reconnected);
      room.unregisterTextStreamHandler('viv.files');
    };
  }, [on, room]);
}

/** A note or plain text, by its name: one a person reads right here, at a press on its name. */
const READ_HERE = /\.(md|markdown|txt)$/i;

/** On this Mac every other file opens at a press on its name, where it lies in a folder of theirs (call/agent.py open_file);
 *  where none lies there it is downloaded, as on a phone. */
const THIS_MAC = 'voice_assistant_user_mac_'; // (app/api/token/route.ts MAC_PAGE)

export const OfferedInReply = createContext<ReplyFiles | 'only' | undefined>(undefined);

/** A reference in the conversation, downloaded through LiveKit, never an arbitrary HTTP file path. A picture she offered
 *  is drawn as itself above its link once it is in view (its bytes by the same download, kept on the page), and the
 *  link still downloads it. A file stands by its name where a press opens it, with its download beside it. A file link she
 *  made up is her label, plain; alone in its paragraph (markLoneFileLinks) it
 *  is left out, so no "Download ..." line stands where nothing downloads. */
export function FileLink({ href, children, title, ...rest }: ComponentProps<'a'>) {
  const { room } = useSessionContext();
  const offered = useSyncExternalStore(
    watch,
    () => (room && offeredIn.get(room)) || NOT_YET,
    () => NOT_YET
  );
  const files = useContext(OfferedInReply);
  const how = drawn(href, offered);
  const id = how === 'file' ? href?.slice('#viv-file-'.length) : undefined;
  const isPicture = picture(href, offered);
  const alone = (rest as Record<string, unknown>)['data-alone'] !== undefined;
  const missing = unknown(href, offered);
  useEffect(() => {
    if (missing && room) healers.get(room)?.unknown(missing); // (her set again: perhaps a word of hers was missed)
  }, [missing, room]);
  const [busy, setBusy] = useState<false | 'read' | 'save' | 'open'>(false);
  const [error, setError] = useState('');
  const [shown, setShown] = useState<{ url: string; name: string }>();
  const [undrawn, setUndrawn] = useState(''); // (its bytes are no picture after all: its link alone, as for any other file)
  // A valid old ID can be reused under a different filename. Only the agent's
  // byte stream identifies this file. Never save an alias without showing its name.
  const [actual, setActual] = useState<{ url: string; name: string }>();
  const [text, setText] = useState<string>(); // (it stands open to be read)
  const label = typeof children === 'string' ? children.trim() : '';
  const name = label.replace(/^Download /, '');
  const readable = !!id && !isPicture && READ_HERE.test(name);
  const onThisMac = !!id && !!name && !!room?.localParticipant.identity?.startsWith(THIS_MAC);
  const pending = useRef<DownloadRequest | undefined>(undefined);
  function save(url: string, name: string, label?: string) {
    if (label !== name && label !== 'Download ' + name) {
      setActual({ url, name });
      return;
    }
    const download = document.createElement('a');
    download.href = url;
    download.download = name;
    download.click();
  }
  const holder = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    if (!id || !room) return;
    const topic = `viv.file.${id}`;
    const abort = new AbortController();
    let url: string | undefined;
    let drawnUrl: string | undefined;
    const stop = listen(room, topic, {
      waiting: () => (pending.current?.reading ? undefined : pending.current),
      retry: () => {
        const show = pending.current?.show;
        pending.current = undefined;
        setBusy(false);
        if (!show) setError('Download failed. Try again.');
      },
      receive: async (reader, request) => {
        request.reading = true;
        try {
          const chunks = await reader.readAll({ signal: abort.signal });
          if (abort.signal.aborted || pending.current !== request) return;
          const blob = new Blob(
            chunks.map((chunk) => chunk.slice().buffer),
            { type: reader.info.mimeType }
          );
          if (request.show) {
            // (drawn only when the bytes came as a picture; else the link alone, as before)
            if (!reader.info.mimeType?.startsWith('image/')) return;
            if (drawnUrl) URL.revokeObjectURL(drawnUrl);
            drawnUrl = URL.createObjectURL(blob);
            setShown({ url: drawnUrl, name: reader.info.name });
            return;
          }
          // (read only under its own name: an alias is told as such below, as for any other file)
          if (request.read && request.label === 'Download ' + reader.info.name) {
            const words = await textOf(blob);
            if (abort.signal.aborted || pending.current !== request) return;
            if (words !== undefined) {
              setText(words);
              return;
            }
          }
          if (url) URL.revokeObjectURL(url);
          url = URL.createObjectURL(blob);
          save(url, reader.info.name, request.label);
        } catch {
          if (!abort.signal.aborted && pending.current === request && !request.show)
            setError('Download failed. Try again.');
        } finally {
          if (pending.current === request) {
            pending.current = undefined;
            setBusy(false);
          }
        }
      },
    });
    return () => {
      abort.abort();
      pending.current = undefined;
      stop();
      if (url) URL.revokeObjectURL(url);
      if (drawnUrl) URL.revokeObjectURL(drawnUrl);
      setShown(undefined);
      setActual(undefined);
      setText(undefined);
    };
  }, [id, room]);

  // Its bytes asked for: a download the user clicked, or a picture to draw (show). Her agent sends them on the file's topic.
  const fetchBytes = useRef<(show: boolean, label?: string, read?: boolean) => Promise<void>>(
    async () => {}
  );
  fetchBytes.current = async (show: boolean, label?: string, read?: boolean) => {
    if (pending.current || !room || !id) return;
    const agent = [...room.remoteParticipants.values()].find(
      (person) => person.kind === ParticipantKind.AGENT
    );
    if (!agent) {
      if (!show) setError('Reconnect to Viventium AI to download this file.');
      return;
    }
    const request: DownloadRequest = { id: ++nextRequest, reading: false, show, read, label };
    pending.current = request;
    if (!show) {
      setBusy(read ? 'read' : 'save');
      setError('');
    }
    try {
      await room.localParticipant.performRpc({
        destinationIdentity: agent.identity,
        method: 'viv.file.download',
        payload: JSON.stringify({ id, request_id: String(request.id) }),
        responseTimeout: 30_000,
      });
    } catch (error) {
      if (pending.current === request) {
        pending.current = undefined;
        setBusy(false);
        if (!show)
          setError(
            error instanceof RpcError && error.code === 2000
              ? error.message
              : 'File unavailable. Ask Viventium AI to send it again.'
          );
      }
    }
  };

  async function openThere() {
    if (busy || pending.current || !room || !id) return;
    const agent = [...room.remoteParticipants.values()].find(
      (person) => person.kind === ParticipantKind.AGENT
    );
    let how = '';
    setBusy('open');
    setError('');
    try {
      if (agent)
        how = await room.localParticipant.performRpc({
          destinationIdentity: agent.identity,
          method: 'viv.file.open',
          payload: JSON.stringify({ id, name }),
          responseTimeout: 30_000,
        });
    } catch {
      // (it cannot be opened there: downloaded below, which says why where that fails too)
    }
    setBusy(false);
    if (how) return;
    if (shown) save(shown.url, shown.name, label);
    else await fetchBytes.current(false, label);
  }

  // A picture is drawn once it is in view (a long history's pictures are not all fetched when the page opens).
  useEffect(() => {
    const element = holder.current;
    if (!isPicture || shown || !element || typeof IntersectionObserver === 'undefined') return;
    const look = new IntersectionObserver((seen) => {
      if (seen.some((entry) => entry.isIntersecting)) {
        look.disconnect();
        void fetchBytes.current(true);
      }
    });
    look.observe(element);
    return () => look.disconnect();
  }, [isPicture, shown, id]);

  if (how === 'label' && files === 'only')
    return <span role="status">I couldn’t verify this attachment.</span>;
  if (
    how === 'link' &&
    files !== 'only' &&
    typeof children === 'string' &&
    repeatsDownload(children, files, offered)
  )
    return <>{children}</>;
  if (how === 'label') return alone ? null : <>{children}</>; // (a file she never offered: her label, plain)
  if (!id)
    return (
      <a
        title={title}
        href={href}
        target="_blank"
        rel="noreferrer noopener"
        className="[overflow-wrap:anywhere] underline underline-offset-2"
      >
        {children}
      </a>
    );
  const opens = (readable || onThisMac) && !actual;
  return (
    <span ref={holder} className={isPicture ? 'inline-block max-w-full' : undefined}>
      {shown && shown.url !== undrawn && (
        // eslint-disable-next-line @next/next/no-img-element -- (her file's own bytes, on this page only)
        <img
          src={shown.url}
          alt={shown.name}
          className="mb-1 block max-h-80 max-w-full rounded-lg object-contain"
          onError={() => setUndrawn(shown.url)}
        />
      )}
      {actual && <span role="status">{children} (this link points to </span>}
      {opens && (
        <>
          <button
            type="button"
            aria-expanded={readable ? text !== undefined : undefined}
            aria-busy={busy === 'read' || busy === 'open'}
            className="cursor-pointer text-left underline underline-offset-2"
            onClick={() => {
              if (!readable) void openThere();
              else if (text !== undefined) setText(undefined);
              else void fetchBytes.current(false, label, true);
            }}
          >
            {busy === 'read' ? 'Opening…' : name}
          </button>{' '}
        </>
      )}
      <a
        title={actual?.name ?? title}
        href={actual?.url ?? href}
        download={actual?.name}
        aria-disabled={!!busy}
        aria-label={opens ? 'Download ' + name : undefined}
        className={
          'underline underline-offset-2' + (opens ? ' text-muted-foreground ml-1 text-sm' : '')
        }
        onClick={async (event) => {
          if (actual) return;
          event.preventDefault();
          const words = opens ? label : event.currentTarget.textContent?.trim();
          if (shown) save(shown.url, shown.name, words);
          else await fetchBytes.current(false, words);
        }}
      >
        {busy === 'save' ? 'Downloading…' : (actual?.name ?? (opens ? 'Download' : children))}
      </a>
      {actual && ')'}
      {opens && text !== undefined && <FileText name={name} text={text} />}
      {error && (
        <span role="status" className="ml-2 text-sm">
          {error}
        </span>
      )}
    </span>
  );
}
