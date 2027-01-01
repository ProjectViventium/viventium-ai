import type { Left } from './native-call';

// What they send stands in the conversation at once and goes to her by itself: in order, as soon as she is here, and again
// until she says that it is hers (viv.chat.saved: call/agent.py, core/attachments.py Inbox). Each line has a number of its
// own, so however often it arrives, in this conversation or after a restart of hers, she takes it once. While she is at it
// (a long recording is heard first) she says so (viv.chat.working), and it is not sent again.
// `beside`: her number of the spoken turn these files go along with. `later`: it goes once what she says now is over, and
// so does each such line behind it, one for each answer.
export type NoteKind = 'voice' | 'video';
type NoteOutcome = (status: 'sent' | 'retry' | 'waiting') => void;
export type Unsent = {
  key: string;
  text: string;
  files: File[];
  at: number;
  working?: boolean;
  failed?: boolean;
  stalled?: boolean; // Submitted, but refused on this connection. Retry here or on reconnect.
  saved?: boolean; // Confirmed by the store that owns this line.
  beside?: string;
  note?: NoteKind;
  otherMac?: boolean;
  later?: boolean; // (until it leaves: from then on she is at it, as at any other)
  stopped?: boolean; // (they pressed Stop while she was at it)
};

// Only a picked reaction opts in. Keep that choice on the same File through a retry.
const animated = new WeakSet<Pick<File, 'type'>>();

export async function pickedGif(file: File): Promise<File> {
  if (file.type === 'image/webp') {
    // Extended WebP has an animation flag in the first byte of the VP8X chunk.
    const header = new Uint8Array(await file.slice(0, 21).arrayBuffer());
    const magic = String.fromCharCode(...header);
    if (
      magic.startsWith('RIFF') &&
      magic.slice(8, 16) === 'WEBPVP8X' &&
      header.length === 21 &&
      new DataView(header.buffer).getUint32(16, true) === 10 &&
      (header[20] & 2) !== 0
    ) {
      animated.add(file);
    }
  }
  return file;
}

export function isGif(file?: Pick<File, 'type'> | null): boolean {
  return file?.type === 'image/gif' || (!!file && animated.has(file));
}

export const noteName = (line: Unsent) =>
  line.otherMac
    ? 'note for another Mac'
    : `${line.note} note from ${new Date(line.at).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })}`;

export const queued = (line: Unsent) => !line.failed;
export const NOT_SAVED = 'Message not saved. Keep this page open.';

/** The lines she is at before her own state says so: words that are next go to her at once, files once she says that she has
 * them. Never one they pressed Stop on, and the one behind it is next; nor one for later, which waits for what she says now
 * (a press on Stop ends that, and the line goes). */
export const atNow = (lines: Unsent[]) =>
  lines
    .filter((line) => !line.stopped && !line.later && queued(line))
    .filter((line, n) => (line.files.length ? line.working : n === 0));

/** What goes now goes before what waits for the end of her answer, so it stands before it from the start. */
const inTurn = (lines: Unsent[]) => [
  ...lines.filter((line) => !line.later),
  ...lines.filter((line) => line.later),
];

const TOLD_MS = 20_000; // (her word comes when the line is in her record: she may be busy with the one before)
const FILE_MS = 150_000; // (with a file she waits up to two minutes for it herself, core/attachments.py)
const AGAIN_MS = 3_000; // (after a line that could not leave)
const BEGINS_MS = 1_500; // (behind a line that waited for her: until then her answer to it has begun)
const ENDS_MS = 3_000; // (her answer to a line they pressed Stop on has ended by then)
const BACK_MS = 3_000; // Maximum wait for the local queue on opening.
const NOTE_MS = 30_000; // (where the app's own list names a recording that goes: "Cancel that" must not arrive before it)
const OLDER_MS = 5_000; // (a program of hers from before these receipts: that it has left is all there is to know)

type Way = {
  send: (line: Unsent) => Promise<unknown>;
  /** Whether her program here says when a line is hers. */
  receipts: () => boolean;
  /** Ends her turn. */
  stop: () => void;
};

/** A folder, or a file moved or changed since it was picked: the browser gives no byte of it, so it can never leave. Read
 * as LiveKit reads it when it sends. */
const unreadable = async (files: File[]) => {
  const read = await Promise.allSettled(
    files.map(async (file) => {
      const bytes = file.stream().getReader();
      await bytes.read();
      void bytes.cancel().catch(() => {});
    })
  );
  return files.filter((_, n) => read[n].status === 'rejected');
};

// An address can change hands. Keep the paired Mac with the recording.
type Recording = {
  mac?: string;
  name: string;
  type: string;
  bytes: ArrayBuffer;
  note: NoteKind;
  at: number;
  failed: boolean;
};

function notes<T>(mode: IDBTransactionMode, run: (store: IDBObjectStore) => () => T) {
  return new Promise<T>((resolve, reject) => {
    const open = indexedDB.open('unsent-notes', 1);
    open.onupgradeneeded = () => open.result.createObjectStore('notes');
    open.onerror = () => reject(open.error);
    open.onsuccess = () => {
      const db = open.result;
      try {
        const tx = db.transaction('notes', mode);
        const result = run(tx.objectStore('notes'));
        tx.onabort = () => reject(tx.error);
        tx.oncomplete = () => resolve(result());
      } catch (error) {
        reject(error);
      } finally {
        db.close();
      }
    };
  });
}

function writeNote(key: string, record?: Recording) {
  return notes('readwrite', (store) => {
    const request = record ? store.put(record, key) : store.delete(key);
    return () => request;
  });
}

export class Outbox {
  lines: Unsent[]; // (in the order they go)
  /** The number of the line they sent last, wherever it stands. */
  newest?: string;
  /** The list changed; `told`: the number of a line that is hers now; `lost`: files that can never leave. */
  onChange: (
    lines: Unsent[],
    told?: string,
    lost?: File[],
    write?: boolean
  ) => void | Promise<boolean> = () => {};
  onProblem: (message: string) => void = () => {};
  releaseDraft: () => void = () => {};
  keepWords: (lines: Unsent[]) => Promise<boolean> = async () => false;
  /** The numbers of the lines they pressed Stop on, until her answer to each has ended. */
  readonly stopped = new Set<string>();
  private way?: Way;
  private outcomes = new Map<string, NoteOutcome>();

  // One outcome for this take, never for replays of a saved queue. A slow
  // receipt still counts as waiting, not proof of delivery or failure.
  noteOutcome(report: NoteOutcome) {
    const key = this.newest;
    if (!key || !this.way) return report('waiting');
    const waiting = () => this.outcomes.get(key)?.('waiting');
    const timer = setTimeout(waiting, 4000);
    globalThis.addEventListener?.('pagehide', waiting);
    this.outcomes.set(key, (status) => {
      this.outcomes.delete(key);
      clearTimeout(timer);
      globalThis.removeEventListener?.('pagehide', waiting);
      report(status);
    });
  }
  private round = 0; // (one stretch in which she is here: nothing of an earlier one counts)
  private leaving?: Unsent;
  private left = new Set<string>(); // (gone out in this stretch, her word not here yet)
  private kept = new Set<string>(); // (those that waited for what she said, and have gone)
  private early = new Set<string>(); // (her word was quicker than the end of the sending)
  private retries = new Map<string, { count: number; waiting: boolean }>();
  private timers = new Set<ReturnType<typeof setTimeout>>();
  private waits = new Map<string, ReturnType<typeof setTimeout>>(); // (for her word about each line that has left)
  private rests = false;
  private answering = false;
  private begins = false; // (her answer to a line that waited is about to)

  // What the store holds of each note, or is about to. A null entry means Discard is waiting for the store.
  private saving = new Map<
    string,
    {
      failed: boolean;
      done: Promise<void>;
      state?: 'writing' | 'refused';
    } | null
  >();
  reading?: boolean; // Read the local queue once per page, even if the room changes.
  private readonly persistNotes: boolean;
  private readonly mac?: string; // Empty on a phone that cannot name its Mac. Absent in a Mac window.
  mirror: Left[];
  other: Left[] = [];

  constructor(lines: Unsent[] = [], persistNotes = false, mirror: Left[] = [], mac?: string) {
    this.persistNotes = persistNotes;
    this.mac = mac;
    this.lines = lines;
    this.mirror = mirror;
  }

  // The window may go only when every take is on disk or has its receipt.
  get noteStorage() {
    if (!this.persistNotes) return 'secure';
    let writing = false;
    for (const line of this.lines) {
      if (!line.note) continue;
      const copy = this.saving.get(line.key);
      if (copy?.state === 'writing') {
        writing = true;
        continue;
      }
      if (line.saved) {
        if (copy?.state === 'refused' && copy.failed !== !!line.failed) return 'refused';
        continue;
      }
      if (line.saved === false && !this.saving.has(line.key)) return 'refused';
      writing = true;
    }
    return writing ? 'writing' : 'secure';
  }

  async restore() {
    if (!this.persistNotes || this.reading !== undefined) return;
    this.reading = true;
    // Preserve order on opening, but a stalled local database must not strand new words.
    const release = () => {
      this.reading = false;
      void this.go();
    };
    const comes = this.mirror.some((note) => !note.failed);
    const timer = setTimeout(release, comes ? NOTE_MS : BACK_MS);
    try {
      const [keys, records] = await notes('readonly', (store) => {
        const keys = store.getAllKeys();
        const values = store.getAll();
        return () => [keys.result as string[], values.result as Recording[]] as const;
      });
      const found: Unsent[] = [];
      for (const [i, record] of records.entries()) {
        const key = keys[i];
        if (this.lines.some((line) => line.key === key)) continue;
        const { note, at, mac, name, type, bytes } = record;
        if (!bytes.byteLength) continue;
        const otherMac = !!mac && mac !== this.mac;
        const files = otherMac ? [] : [new File([bytes], name, { type })];
        // A hint may only hold a note back, as where the store refused to keep that it had failed.
        const held = record.failed || this.mirror.some((hint) => hint.key === key && hint.failed);
        const failed = held || otherMac || (this.mac !== undefined && !mac);
        this.saving.set(key, { failed: !!record.failed, done: Promise.resolve() });
        found.push({ key, text: '', files, at, note, failed, otherMac, saved: true });
      }
      // Never turn a stale hint into a send, a Retry or a Discard.
      const before = this.mirror;
      this.other = before.filter(
        (line) => !keys.includes(line.key) && line.origin !== globalThis.window?.location?.origin
      );
      this.mirror = this.other;
      this.lines = inTurn([...found, ...this.lines].sort((a, b) => a.at - b.at));
      this.onChange(this.lines, undefined, undefined, !!(found.length || before.length));
    } catch {
      // A failed read says nothing about what is on disk. Preserve the old index for next time.
      this.onProblem('Could not read saved notes. Reopen this page to try again.');
    } finally {
      clearTimeout(timer);
      release();
    }
  }

  // Any successful app write also covers earlier words that were only in memory.
  wordsSaved(lines: Unsent[]) {
    const keys = new Set(
      lines.filter((line) => !line.saved && !line.files.length).map((line) => line.key)
    );
    if (!this.lines.some((line) => keys.has(line.key))) return;
    this.lines = this.lines.map((line) => (keys.has(line.key) ? { ...line, saved: true } : line));
    this.onChange(this.lines, undefined, undefined, false);
  }

  private saved(key: string, saved: boolean) {
    if (!this.lines.some((line) => line.key === key)) return;
    this.lines = this.lines.map((line) => (line.key === key ? { ...line, saved } : line));
    this.onChange(this.lines, undefined, undefined, saved);
  }

  private save(line: Unsent) {
    const { key, note, at } = line;
    if (!note || !this.persistNotes) return;
    const failed = !!line.failed;
    const before = this.saving.get(key);
    if (before === null || before?.failed === failed) return;
    const copy = {
      failed,
      done: Promise.resolve(),
      state: 'writing' as 'writing' | 'refused' | undefined,
    };
    copy.done = (async () => {
      await before?.done;
      if (!this.lines.some((one) => one.key === key)) return;
      try {
        const file = line.files[0];
        const bytes = await file.arrayBuffer();
        await writeNote(key, {
          mac: this.mac,
          note,
          at,
          failed,
          name: file.name,
          type: file.type,
          bytes,
        });
        copy.state = undefined;
        if (this.lines.some((one) => one.key === key)) this.saved(key, true);
        else await writeNote(key);
      } catch {
        copy.state = 'refused';
        copy.failed = !failed; // (what an earlier write left there, also for a Discard that waits for this one)
        if (this.saving.get(key) !== copy) return;
        if (this.lines.some((one) => one.key === key && one.saved)) {
          this.saved(key, true);
          this.onProblem('Could not update the saved note.');
        } else {
          this.saving.delete(key);
          this.saved(key, false);
        }
      }
    })();
    this.saving.set(key, copy);
  }

  retrySave(key: string) {
    const line = this.lines.find((line) => line.key === key && line.saved === false);
    if (line) void this.save(line);
  }

  private setFailed(key: string, failed: boolean) {
    const line = this.lines.find((one) => one.key === key && one.note);
    if (!line || line.otherMac || this.saving.get(key) === null) return;
    if (!line.stalled && !!line.failed === failed) return;
    this.left.delete(key);
    this.retries.delete(key);
    if (!failed) this.stopped.delete(key); // (they ask for it again: an earlier Stop was not for this one)
    // (kept back until now: Retry is when it is sent)
    const stays = failed || line.stalled;
    const changed = {
      ...line,
      at: stays ? line.at : Date.now(),
      working: false,
      stalled: false,
      failed,
      stopped: this.stopped.has(key),
    };
    this.lines = stays
      ? this.lines.map((one) => (one === line ? changed : one))
      : inTurn([...this.lines.filter((one) => one !== line), changed]);
    void this.save(changed);
    this.onChange(this.lines, undefined, undefined, line.saved);
    if (this.way) queueMicrotask(() => void this.go());
  }

  failed(key: string) {
    this.setFailed(key, true);
  }

  // Only the receiver can ask for another copy of a submitted note. A local interruption,
  // an unreadable file and a recording for another Mac still need the person's decision.
  rejected(key: string) {
    if (this.early.has(key) || (!this.left.has(key) && this.leaving?.key !== key)) return;
    if (!this.lines.some((line) => line.key === key && line.note && queued(line))) return;
    const retry = this.retries.get(key) ?? { count: 0, waiting: false };
    if (retry.waiting) return;
    this.outcomes.get(key)?.('retry');
    retry.waiting = true;
    this.retries.set(key, retry);
    this.mark(key, false);
    // A refusal can arrive before the last write finishes. Start its timer only once it has.
    if (this.left.has(key)) this.waitFor(key);
  }

  retry(key: string) {
    this.setFailed(key, false);
  }

  async discard(key: string) {
    const pending = (line: Unsent) =>
      line.key === key && line.note && (line.failed || line.stalled);
    if (this.saving.get(key) === null || !this.lines.some(pending)) return;
    // Held from the press on, so no new connection or reload sends it while the store answers.
    this.failed(key);
    const copy = this.saving.get(key);
    this.saving.set(key, null);
    await copy?.done;
    const line = this.lines.find(pending);
    if (!line) return;
    if (line.saved) {
      try {
        await writeNote(key);
      } catch {
        if (copy) this.saving.set(key, copy);
        else this.saving.delete(key);
        this.onProblem('Could not remove the saved note.');
        return;
      }
    }
    this.stopped.delete(key);
    this.remove(key, false);
  }

  /** An interrupted take leaves only by a press on Retry. While unpaired, do not publish words
   * to the queue (even if a room opens meanwhile) until the phone accepts them. */
  async add(
    text: string,
    files: File[],
    beside?: string,
    later?: boolean,
    note?: NoteKind,
    failed?: boolean,
    keepFirst = false
  ) {
    const key = crypto.randomUUID().replaceAll('-', '');
    const line: Unsent = { key, text, files, at: Date.now(), beside, later, note, failed };
    if (keepFirst) {
      if (!(await this.keepWords(inTurn([...this.lines, line])))) return false;
      line.saved = true;
    }
    this.lines = inTurn([...this.lines, line]);
    this.newest = key;
    if (note) void this.save(line);
    this.onChange(this.lines, undefined, undefined, !note);
    void this.go();
    return true;
  }

  /** Whether she thinks or answers now: until that is over a line for later waits. */
  answers(now: boolean) {
    this.answering = now;
    if (!now) void this.go();
  }

  private next() {
    // A refused take goes again before those behind it, until its tries here are used up.
    const again = this.lines.find(
      ({ key }) => this.retries.has(key) && !(this.left.has(key) && !this.waits.has(key))
    );
    const waits =
      this.answering ||
      this.begins ||
      this.lines.some((one) => this.kept.has(one.key) && this.left.has(one.key));
    return this.lines.find(
      (one) =>
        (!again || !one.note || one === again) &&
        queued(one) &&
        !this.left.has(one.key) &&
        !(one.later && waits)
    );
  }

  /** She is here, by this way; undefined: she is not, and every line waits. */
  here(way?: Way) {
    this.outcomes.forEach((report) => report('waiting'));
    this.round += 1;
    this.way = way;
    this.leaving = undefined;
    this.rests = this.begins = false;
    this.left.clear();
    this.retries.clear();
    this.timers.forEach(clearTimeout);
    this.timers.clear();
    this.waits.clear();
    this.lines.forEach((line) => this.mark(line.key, false));
    void this.go();
  }

  /** A receipt normally waits for the local echo. A reading of the record already has
   * the line (or its withdrawal), so release the original even during an upload. */
  told(key: string, recorded = false) {
    if (this.lines.some((line) => line.key === key && line.otherMac)) return;
    if (this.leaving?.key === key) {
      this.early.add(key);
      if (!recorded) return this.mark(key, false);
    }
    this.outcomes.get(key)?.('sent');
    this.remove(key, true);
  }

  private remove(key: string, accepted: boolean) {
    const line = this.lines.find((one) => one.key === key);
    if (!line) return;
    this.saving.delete(key);
    this.retries.delete(key);
    if (accepted && line.note && this.persistNotes) {
      void writeNote(key).catch(() => {
        if (line.saved) this.onProblem('Could not remove the saved note.');
      });
    }
    this.left.delete(key);
    const wait = this.waits.get(key);
    if (wait) {
      clearTimeout(wait);
      this.timers.delete(wait);
      this.waits.delete(key);
    }
    if (this.kept.delete(key)) {
      this.begins = true;
      this.later(BEGINS_MS, () => (this.begins = false));
    }
    this.lines = this.lines.filter((one) => one !== line);
    this.onChange(this.lines, accepted ? key : undefined);
    if (line.note && this.way) queueMicrotask(() => void this.go());
    if (!accepted) return;
    if (!this.stopped.has(key)) return;
    this.way?.stop(); // (her answer to it begins now)
    setTimeout(() => {
      this.stopped.delete(key); // (what she thinks of from here on is something else, or was not ended: it is shown)
      this.onChange((this.lines = [...this.lines]));
    }, ENDS_MS);
  }

  /** They pressed Stop while she is at a line that is not hers yet. She has no answer to end until it is: then this ends it. */
  stop() {
    atNow(this.lines).forEach((line) => this.stopped.add(line.key));
    this.lines = this.lines.map((line) => ({ ...line, stopped: this.stopped.has(line.key) }));
    this.onChange(this.lines);
  }

  /** Her word, said again and again: all of this line is with her, and she is at it. */
  working(key: string) {
    if (this.early.has(key) || this.retries.get(key)?.waiting) return;
    this.mark(key, true);
    if (this.left.has(key)) this.waitFor(key);
  }

  private mark(key: string, working: boolean, stalled = false) {
    const current = this.lines.find((line) => line.key === key);
    if (!current || (!!current.working === working && !!current.stalled === stalled)) return;
    this.lines = this.lines.map((line) =>
      line === current ? { ...line, working, stalled } : line
    );
    this.onChange(this.lines);
  }

  /** Her word about a line that has left is waited for, then it goes again. */
  private waitFor(key: string) {
    const files = this.lines.find((line) => line.key === key)?.files.length;
    const retry = this.retries.get(key);
    const before = this.waits.get(key);
    if (before) {
      clearTimeout(before);
      this.timers.delete(before);
      this.waits.delete(key);
    }
    // Cap repeated refusals on this connection, never turn Send into a
    // private draft. A new connection (or reload) starts with the same key.
    if (retry?.waiting && retry.count >= 3) {
      this.mark(key, false, true);
      return queueMicrotask(() => void this.go());
    }
    const delay = retry?.waiting ? AGAIN_MS * 4 ** retry.count++ : files ? FILE_MS : TOLD_MS;
    this.waits.set(
      key,
      this.later(delay, () => {
        if (retry) retry.waiting = false;
        this.left.delete(key);
        this.mark(key, false);
      })
    );
  }

  /** A file of theirs is on its way: the line it goes over is not given up for a new one. */
  get busy() {
    return !!this.leaving?.files.length;
  }

  private later(ms: number, then: () => void) {
    const timer = setTimeout(() => {
      this.timers.delete(timer);
      then();
      void this.go();
    }, ms);
    this.timers.add(timer);
    return timer;
  }

  private async go() {
    const { way, round } = this;
    if (!way || this.leaving || this.rests || this.reading) return;
    // (one leaves after the other, so a later "cancel that" never overtakes; her word about each is not waited for)
    let line: Unsent | undefined;
    while ((line = this.next())) {
      const { key } = line;
      if (line.later) {
        line = { ...line, later: false, at: Date.now() }; // (sent now: what was said elsewhere meanwhile stands above it)
        const goes = (this.leaving = line);
        this.kept.add(key);
        this.lines = this.lines.map((one) => (one.key === key ? goes : one));
        this.onChange(this.lines);
      }
      this.leaving = line;
      const lost = line.files.length ? await unreadable(line.files) : [];
      if (lost.length && round === this.round && !this.early.has(key)) {
        if (line.note) {
          this.leaving = undefined;
          this.failed(key);
          continue;
        }
        // (said once; the words and the other files go, and nothing behind them waits)
        const files = line.files.filter((file) => !lost.includes(file));
        const rest: Unsent[] = line.text || files.length ? [{ ...line, files }] : [];
        this.lines = this.lines.flatMap((one) => (one.key === key ? rest : one));
        this.leaving = undefined;
        this.onChange(this.lines, undefined, lost);
        continue;
      }
      const gone =
        round === this.round &&
        !this.early.has(key) &&
        this.lines.some((one) => one.key === key && queued(one)) &&
        (await way.send(line).then(
          () => true,
          () => false
        ));
      const told = this.early.delete(key);
      if (round !== this.round) {
        if (told) this.told(key);
        return;
      }
      this.leaving = undefined;
      if (told) {
        this.told(key);
      } else if (!this.lines.some((one) => one.key === key && queued(one))) {
        continue;
      } else if (gone || this.retries.get(key)?.waiting) {
        this.left.add(key);
        if (!line.note && !way.receipts())
          this.later(OLDER_MS, () => way.receipts() || this.told(key));
        else this.waitFor(key);
      } else {
        if (this.kept.delete(key)) {
          // (not gone after all: it waits again until what she says is over)
          this.lines = inTurn(
            this.lines.map((one) => (one.key === key ? { ...one, later: true } : one))
          );
          this.onChange(this.lines);
        }
        this.rests = true;
        return this.later(AGAIN_MS, () => (this.rests = false));
      }
    }
  }
}
