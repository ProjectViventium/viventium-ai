// What they send stands in the conversation at once and goes to her by itself: in order, as soon as she is here, and again
// until she says that it is hers (viv.chat.saved: call/agent.py, core/attachments.py Inbox). Each line has a number of its
// own, so however often it arrives, in this conversation or after a restart of hers, she takes it once.
export type Unsent = { key: string; text: string; files: File[]; at: number };

const TOLD_MS = 20_000; // (her word comes when the line is in her record: she may be busy with the one before)
const FILE_MS = 150_000; // (with a file she waits up to two minutes for it herself, core/attachments.py)
const AGAIN_MS = 3_000; // (after a line that could not leave)
const OLDER_MS = 5_000; // (a program of hers from before these receipts: that it has left is all there is to know)

type Way = {
  send: (line: Unsent) => Promise<unknown>;
  /** Whether her program here says when a line is hers. */
  receipts: () => boolean;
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
  lines: Unsent[];
  /** The list changed; `told`: the number of a line that is hers now; `lost`: files that can never leave. */
  onChange: (lines: Unsent[], told?: string, lost?: File[]) => void = () => {};
  private way?: Way;
  private round = 0; // (one stretch in which she is here: nothing of an earlier one counts)
  private leaving?: Unsent;
  private left = new Set<string>(); // (gone out in this stretch, her word not here yet)
  private early = new Set<string>(); // (her word was quicker than the end of the sending)
  private timers = new Set<ReturnType<typeof setTimeout>>();
  private rests = false;

  constructor(lines: Unsent[] = []) {
    this.lines = lines;
  }

  add(text: string, files: File[]) {
    const key = crypto.randomUUID().replaceAll('-', '');
    this.lines = [...this.lines, { key, text, files, at: Date.now() }];
    this.onChange(this.lines);
    void this.go();
  }

  /** She is here, by this way; undefined: she is not, and every line waits. */
  here(way?: Way) {
    this.round += 1;
    this.way = way;
    this.leaving = undefined;
    this.rests = false;
    this.left.clear();
    this.timers.forEach(clearTimeout);
    this.timers.clear();
    void this.go();
  }

  /** Her word: this line is hers. */
  told(key: string) {
    if (this.leaving?.key === key) return void this.early.add(key);
    if (!this.lines.some((line) => line.key === key)) return;
    this.lines = this.lines.filter((line) => line.key !== key);
    this.onChange(this.lines, key);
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
  }

  private async go() {
    const { way, round } = this;
    if (!way || this.leaving || this.rests) return;
    // (one leaves after the other, so a later "cancel that" never overtakes; her word about each is not waited for)
    let line: Unsent | undefined;
    while ((line = this.lines.find((one) => !this.left.has(one.key)))) {
      const { key } = line;
      this.leaving = line;
      const lost = line.files.length ? await unreadable(line.files) : [];
      if (lost.length && round === this.round) {
        // (said once; the words and the other files go, and nothing behind them waits)
        const files = line.files.filter((file) => !lost.includes(file));
        const rest: Unsent[] = line.text || files.length ? [{ ...line, files }] : [];
        this.lines = this.lines.flatMap((one) => (one === line ? rest : one));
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
        else this.later(line.files.length ? FILE_MS : TOLD_MS, () => this.left.delete(key));
      } else {
        this.rests = true;
        return this.later(AGAIN_MS, () => (this.rests = false));
      }
    }
  }
}
