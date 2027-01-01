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
  ConnectionState,
  type Participant,
  ParticipantKind,
  type Room,
  RoomEvent,
  RpcError,
} from 'livekit-client';
import { ExternalLink } from 'lucide-react';
import { useSessionContext } from '@livekit/components-react';
import { GifButton, useGifMotion } from '@/components/app/attached-files';
import { awaitingHistory } from '@/components/app/earlier';
import { FileText, textOf } from '@/components/app/file-text';
import { type Clip, LiveAudio, NoteActions } from '@/components/app/note-actions';
import { whenHere } from '@/lib/native-call';
import {
  ASK,
  ASK_HISTORY,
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
import { isGif, pickedGif } from '@/lib/outbox';

// One handler per file's topic, shared by every link to that file. LiveKit allows one per topic and throws on a second,
// so a reply that showed the same file twice (her retelling a reply that was only its link) took the page down.
// The bytes go to the link that asked for them.
// A picture transfer can serve both a preview (show) and a requested save (label).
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

// Blob snapshots the views, including their offsets. Avoid another full copy of the recording.
function received(parts: Uint8Array[], type: string) {
  const ordinary = (part: Uint8Array): part is Uint8Array<ArrayBuffer> =>
    part.buffer instanceof ArrayBuffer;
  return new Blob(parts.every(ordinary) ? parts : parts.map((part) => new Uint8Array(part)), {
    type,
  });
}

/** A recording is a private replay on the current page. Require the exact request even on older rooms. */
export function fetchNote(
  room: Room,
  id: string,
  type: string,
  signal: AbortSignal
): Promise<Blob> {
  const agent = [...room.remoteParticipants.values()].find((p) => p.kind === ParticipantKind.AGENT);
  if (!agent || signal.aborted) return Promise.reject();
  const request = { id: ++nextRequest, reading: false };
  let clean = () => {};
  return new Promise<Blob>((resolve, reject) => {
    const abort = () => reject();
    signal.addEventListener('abort', abort, { once: true });
    const read = new AbortController();
    let deadline: number;
    const progress = () => {
      window.clearTimeout(deadline);
      deadline = window.setTimeout(abort, 60_000);
    };
    progress();
    const off = listen(room, 'viv.note.' + id, {
      waiting: () => (request.reading ? undefined : request),
      retry: abort,
      receive: async (reader) => {
        if (
          reader.info.attributes?.request_id !== String(request.id) ||
          reader.info.mimeType !== type
        )
          return abort();
        request.reading = true;
        reader.onProgress = progress;
        try {
          const parts = await reader.readAll({ signal: read.signal });
          const blob = received(parts, type);
          if (!blob.size || (reader.info.size && reader.info.size !== blob.size)) return abort();
          resolve(blob);
        } catch {
          abort();
        }
      },
    });
    clean = () => {
      read.abort();
      window.clearTimeout(deadline);
      signal.removeEventListener('abort', abort);
      off();
    };
    void room.localParticipant
      .performRpc({
        destinationIdentity: agent.identity,
        method: 'viv.note',
        payload: JSON.stringify({ id, request_id: String(request.id) }),
        responseTimeout: 60_000,
      })
      .catch((error) => {
        // The Mac answers the RPC after sending the last byte.
        if (!request.reading || error?.code !== RpcError.ErrorCode.RESPONSE_TIMEOUT) reject(error);
      });
  }).finally(() => clean());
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

// The agent registers note and edit before announcing the file list. Joining the room alone is too early.
const ready = new WeakSet<Room>();
/** The last conversation may already be editable before this room has its RPCs. Hold that one Save. */
export async function editPeer(room: Room, signal: AbortSignal) {
  const peer = () =>
    room.state === ConnectionState.Connected &&
    [...room.remoteParticipants.values()].find((p) => p.kind === ParticipantKind.AGENT);
  if (!peer()) return;
  const by = Date.now() + 12_000;
  if (
    await whenHere(
      () => ready.has(room) || !peer(),
      signal,
      () => by
    )
  )
    return peer();
}

export function useChatReady(room?: Room) {
  return useSyncExternalStore(
    watch,
    () => !!(room && ready.has(room)),
    () => false
  );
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
      if (whole) ready.add(room);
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
    const answer = async (payload = ASK) => {
      const agent = [...room.remoteParticipants.values()].find(
        (person) => person.kind === ParticipantKind.AGENT
      );
      if (!agent) throw new Error('her agent is not in the room yet');
      return room.localParticipant.performRpc({
        destinationIdentity: agent.identity,
        method: 'viv.files',
        payload,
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
    const reset = (participant?: Participant) => {
      if (participant && participant.kind !== ParticipantKind.AGENT) return;
      ready.delete(room);
      watching.forEach((changed) => changed());
    };
    const reconnected = (participant?: Participant) => {
      if (!participant || participant.kind === ParticipantKind.AGENT) heal.fresh();
    };
    room.on(RoomEvent.Reconnecting, reset);
    room.on(RoomEvent.ParticipantDisconnected, reset);
    room.on(RoomEvent.ParticipantConnected, reconnected);
    room.on(RoomEvent.Reconnected, reconnected);
    // Only the subscription requests history. A file lookup must never move the chat.
    const opening = () => answer(awaitingHistory.has(room) ? ASK_HISTORY : ASK);
    let retry: number | undefined;
    void ask(
      opening,
      (ids, pictures) => update(ids, true, pictures),
      () => here
    ).then((ok) => {
      // The files reply can arrive while a previous page is still receiving the opening.
      if (!ok || !here || !awaitingHistory.has(room)) return;
      retry = window.setTimeout(() => {
        if (here && awaitingHistory.has(room)) void opening().catch(() => {});
      }, 1000);
    });
    return () => {
      here = false;
      window.clearTimeout(retry);
      heal.stop();
      reset();
      if (healers.get(room) === heal) healers.delete(room);
      room.off(RoomEvent.Reconnecting, reset);
      room.off(RoomEvent.ParticipantDisconnected, reset);
      room.off(RoomEvent.ParticipantConnected, reconnected);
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

type Picture = Clip & { name: string; gif: boolean };

// Keep this inline inside a Markdown paragraph. An offer can also open on its own Mac.
function OfferedGif({
  clip,
  onError,
  open,
  opening,
  error,
  retry,
}: {
  clip: Picture;
  onError: (src: string) => void;
  open?: () => void;
  opening: boolean;
  error: string;
  retry: () => void;
}) {
  const motion = useGifMotion();
  const live = useContext(LiveAudio);
  return (
    <span className="vx-note" data-kind="gif" onClickCapture={error ? retry : undefined}>
      <NoteActions clip={clip} busy={opening} downloadOnly={live}>
        <GifButton
          src={clip.url}
          bytes={clip.bytes}
          title={clip.name}
          motion={motion}
          onError={onError}
        />
        {open && (
          <button
            type="button"
            aria-label={`Open GIF ${clip.name}`}
            disabled={live || opening}
            aria-busy={opening}
            className="vx-more right-auto! left-0"
            onClick={open}
          >
            <ExternalLink aria-hidden />
          </button>
        )}
      </NoteActions>
      {error && <span role="status">{error}</span>}
    </span>
  );
}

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
  const [shown, setShown] = useState<Picture>();
  const isPicture = !!shown || picture(href, offered);
  const alone = (rest as Record<string, unknown>)['data-alone'] !== undefined;
  const missing = unknown(href, offered);
  useEffect(() => {
    if (missing && room) healers.get(room)?.unknown(missing); // (her set again: perhaps a word of hers was missed)
  }, [missing, room]);
  const [busy, setBusy] = useState<false | 'read' | 'save' | 'open'>(false);
  const [error, setError] = useState('');
  const [early] = useState(isPicture); // (a name that already stood there is not taken away again)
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
  const lifetime = useRef<AbortSignal>(undefined);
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
    lifetime.current = abort.signal;
    let url: string | undefined;
    let drawnUrl: string | undefined;
    const stop = listen(room, topic, {
      waiting: () => (pending.current?.reading ? undefined : pending.current),
      retry: () => {
        const request = pending.current;
        pending.current = undefined;
        if (request?.label !== undefined) {
          setBusy(false);
          setError('Download failed. Try again.');
        }
      },
      receive: async (reader, request) => {
        request.reading = true;
        try {
          const chunks = await reader.readAll({ signal: abort.signal });
          if (abort.signal.aborted || pending.current !== request) return;
          const blob = received(chunks, reader.info.mimeType);
          // A download can beat the list of picture IDs. Keep the verified image on this page.
          if (
            blob.type.startsWith('image/') &&
            (request.show || blob.type === 'image/gif' || blob.type === 'image/webp')
          ) {
            const gif =
              blob.type === 'image/gif' ||
              (blob.type === 'image/webp' &&
                isGif(await pickedGif(new File([blob], reader.info.name, { type: blob.type }))));
            if (abort.signal.aborted || pending.current !== request) return;
            if (drawnUrl) URL.revokeObjectURL(drawnUrl);
            drawnUrl = URL.createObjectURL(blob);
            setShown({ url: drawnUrl, bytes: blob, name: reader.info.name, gif });
            if (request.label !== undefined) save(drawnUrl, reader.info.name, request.label);
            return;
          }
          if (request.show && request.label === undefined) return;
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
          if (!abort.signal.aborted && pending.current === request && request.label !== undefined)
            setError('Download failed. Try again.');
        } finally {
          if (pending.current === request) {
            pending.current = undefined;
            if (request.label !== undefined) setBusy(false);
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
    if (!room || !id) return;
    // A tap during the automatic preview reuses that verified transfer.
    if (!show && !read && label !== undefined) {
      if (shown) return save(shown.url, shown.name, label);
      if (pending.current?.show && pending.current.label === undefined) {
        pending.current.label = label;
        setBusy('save');
        setError('');
        return;
      }
    }
    if (pending.current) return;
    const agent = [...room.remoteParticipants.values()].find(
      (person) => person.kind === ParticipantKind.AGENT
    );
    if (!agent) {
      if (!show) setError('Viventium AI is reconnecting. Try again in a moment.');
      return;
    }
    const request: DownloadRequest = {
      id: ++nextRequest,
      reading: false,
      show: show || isPicture,
      read,
      label,
    };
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
        if (request.label !== undefined) {
          setBusy(false);
          setError(
            error instanceof RpcError && error.code === 2000
              ? error.message
              : 'File unavailable. Ask Viventium AI to send it again.'
          );
        }
      }
    }
  };

  async function openThere() {
    if (busy || (pending.current && !pending.current.show) || !room || !id) return;
    const signal = lifetime.current;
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
    if (signal?.aborted) return;
    setBusy(false);
    if (how) return;
    await fetchBytes.current(false, label);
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
  // (offered right above these words, by its own name: that is the one way to it, and her name for it here is words)
  if (id && files && files !== 'only' && [...files.values()].includes(id)) return <>{children}</>;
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
  // Only replace a matching file label. An alias must still reveal the actual filename before saving.
  if (shown?.gif && shown.url !== undrawn && !actual && name === shown.name)
    return (
      <OfferedGif
        clip={shown}
        onError={setUndrawn}
        open={opens ? openThere : undefined}
        opening={busy === 'open'}
        error={error}
        retry={() => setError('')}
      />
    );
  // A picture's name comes with it, not a moment before; by itself where the picture takes long or does not come.
  const waits = early && !shown ? ' animate-in fade-in-0 fill-mode-both delay-1000' : '';
  return (
    <span ref={holder} className={isPicture ? 'inline-block max-w-full' + waits : undefined}>
      {shown && !shown.gif && shown.url !== undrawn && (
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
          if (busy) return event.preventDefault();
          if (actual) return;
          event.preventDefault();
          const words = opens ? label : event.currentTarget.textContent?.trim();
          await fetchBytes.current(false, words ?? '');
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
