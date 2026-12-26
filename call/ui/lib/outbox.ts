// What they send stands in the conversation at once and goes to her by itself: in order, as soon as she is here, and again
// until she says that it is hers (viv.chat.saved: call/agent.py, core/attachments.py Inbox). Each line has a number of its
// own, so however often it arrives, in this conversation or after a restart of hers, she takes it once. While she is at it
// (a long recording is heard first) she says so (viv.chat.working), and it is not sent again.
// `beside`: her number of the spoken turn these files go along with. `later`: it goes once what she says now is over, and
// so does each such line behind it, one for each answer.
export type Unsent = {
  key: string;
  text: string;
  files: File[];
  at: number;
  working?: boolean;
  beside?: string;
  later?: boolean; // (until it leaves: from then on she is at it, as at any other)
  stopped?: boolean; // (they pressed Stop while she was at it)
};

/** The lines she is at before her own state says so: words that are next go to her at once, files once she says that she has
 * them. Never one they pressed Stop on, and the one behind it is next; nor one for later, which waits for what she says now
 * (a press on Stop ends that, and the line goes). */
export const atNow = (lines: Unsent[]) =>
  lines
    .filter((line) => !line.stopped && !line.later)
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

export class Outbox {
  lines: Unsent[]; // (in the order they go)
  /** The number of the line they sent last, wherever it stands. */
  newest?: string;
  /** The list changed; `told`: the number of a line that is hers now; `lost`: files that can never leave. */
  onChange: (lines: Unsent[], told?: string, lost?: File[]) => void = () => {};
  /** The numbers of the lines they pressed Stop on, until her answer to each has ended. */
  readonly stopped = new Set<string>();
  private way?: Way;
  private round = 0; // (one stretch in which she is here: nothing of an earlier one counts)
  private leaving?: Unsent;
  private left = new Set<string>(); // (gone out in this stretch, her word not here yet)
  private kept = new Set<string>(); // (those that waited for what she said, and have gone)
  private early = new Set<string>(); // (her word was quicker than the end of the sending)
  private timers = new Set<ReturnType<typeof setTimeout>>();
  private waits = new Map<string, ReturnType<typeof setTimeout>>(); // (for her word about each line that has left)
  private rests = false;
  private answering = false;
  private begins = false; // (her answer to a line that waited is about to)

  constructor(lines: Unsent[] = []) {
    this.lines = lines;
  }

  add(text: string, files: File[], beside?: string, later?: boolean) {
    const key = crypto.randomUUID().replaceAll('-', '');
    this.lines = inTurn([...this.lines, { key, text, files, at: Date.now(), beside, later }]);
    this.newest = key;
    this.onChange(this.lines);
    void this.go();
  }

  /** Whether she thinks or answers now: until that is over a line for later waits. */
  answers(now: boolean) {
    this.answering = now;
    if (!now) void this.go();
  }

  private next() {
    const waits =
      this.answering ||
      this.begins ||
      this.lines.some((one) => this.kept.has(one.key) && this.left.has(one.key));
    return this.lines.find((one) => !this.left.has(one.key) && !(one.later && waits));
  }

  /** She is here, by this way; undefined: she is not, and every line waits. */
  here(way?: Way) {
    this.round += 1;
    this.way = way;
    this.leaving = undefined;
    this.rests = this.begins = false;
    this.left.clear();
    this.timers.forEach(clearTimeout);
    this.timers.clear();
    this.waits.clear();
    this.lines.forEach((line) => this.mark(line.key, false));
    void this.go();
  }

  /** Her word: this line is hers. */
  told(key: string) {
    if (this.leaving?.key === key) {
      this.early.add(key);
      return this.mark(key, false);
    }
    const line = this.lines.find((one) => one.key === key);
    if (!line) return;
    if (this.kept.delete(key)) {
      this.begins = true;
      this.later(BEGINS_MS, () => (this.begins = false));
    }
    this.lines = this.lines.filter((one) => one !== line);
    this.onChange(this.lines, key);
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
    if (this.early.has(key)) return;
    this.mark(key, true);
    if (this.left.has(key)) this.waitFor(key);
  }

  private mark(key: string, working: boolean) {
    if (!this.lines.some((line) => line.key === key && !!line.working !== working)) return;
    this.lines = this.lines.map((line) => (line.key === key ? { ...line, working } : line));
    this.onChange(this.lines);
  }

  /** Her word about a line that has left is waited for, then it goes again. */
  private waitFor(key: string) {
    const files = this.lines.find((line) => line.key === key)?.files.length;
    const before = this.waits.get(key);
    if (before) {
      clearTimeout(before);
      this.timers.delete(before);
    }
    this.waits.set(
      key,
      this.later(files ? FILE_MS : TOLD_MS, () => {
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
    if (!way || this.leaving || this.rests) return;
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
      if (lost.length && round === this.round) {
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
      } else if (gone) {
        this.left.add(key);
        if (!way.receipts()) this.later(OLDER_MS, () => way.receipts() || this.told(key));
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
