// When somebody has just said a sentence, by this page's own ear. Her agent says so too, but on a busy Mac it comes to that
// long after the words were spoken, and until then nothing on the page showed that they had arrived.
// A voice has a pitch: its sound repeats itself 80 to 400 times a second. A street, steps or keys do not, and the hum of a
// machine, which does, keeps one pitch where a voice moves.

const PITCH = 0.55; // (how alike one wave is to the next, 0 to 1)
const LOUD = 0.004; // (below this it is silence)

/** How loud this short piece of a microphone's sound (40 ms or more) is, and how often a second it repeats itself; 0: it
 * does not. */
export function pitch(sound: Float32Array, rate: number): [at: number, loud: number] {
  const step = Math.max(1, Math.floor(rate / 8000));
  const per = rate / step;
  const wave: number[] = [];
  let mean = 0;
  for (let n = 0; n + step <= sound.length; n += step) {
    let sum = 0;
    for (let k = 0; k < step; k += 1) sum += sound[n + k];
    wave.push(sum / step);
    mean += sum / step;
  }
  mean /= wave.length || 1;
  let power = 0;
  for (let n = 0; n < wave.length; n += 1) power += (wave[n] -= mean) ** 2;
  const loud = Math.sqrt(power / (wave.length || 1));
  if (loud < LOUD) return [0, loud];
  let best = 0;
  let found = 0;
  for (let lag = Math.floor(per / 400); lag <= Math.ceil(per / 80); lag += 1) {
    let like = 0;
    let one = 0;
    let other = 0;
    for (let n = 0; n + lag < wave.length; n += 1) {
      like += wave[n] * wave[n + lag];
      one += wave[n] ** 2;
      other += wave[n + lag] ** 2;
    }
    const same = like / (Math.sqrt(one * other) || 1);
    if (same > best) [best, found] = [same, lag];
  }
  return [best >= PITCH ? per / found : 0, loud];
}

const SENTENCE = 250; // ms of voice: a 'yes' has 300, a cough less
const MOVES = 0.2; // (octaves its pitch goes up and down in all, at least)
const STEADY = 0.015; // (less from one piece to the next is one pitch, badly measured)
const LIVELY = 0.5; // (of a voice's pieces: its pitch moves in at least so many, a hum's only where its sound breaks off or jumps)
const QUIET = 0.12; // (of its loudest piece: below this it is what sounds behind it)
const APART = 700; // ms without a voice: that sentence is over
const WAITS = 2600; // ms without its words: it is said that they are worked on
const BEHIND = 1200; // ms: words that come sooner than this belong to a sentence before it, where one waits
const GIVEN = [8_000, 15_000, 30_000]; // ms: her agent has said by then what became of it (the second: nobody knows yet)
const TOLD = 10_000; // ms: as long it stands that one did not come through

/** The sentences said here that have no words yet. Times in ms, on one clock. */
export class Said {
  private last = -Infinity;
  private spoke = -Infinity; // (the same, where it is a voice and no hum)
  private voice = 0;
  private moved = 0;
  private moving = 0; // (ms of the voice in which it did)
  private peak = 0;
  private before = 0;
  private read = false; // (words of the one that is being said are here already)
  private ends: number[] = [];
  private given = GIVEN[1];
  private kept = false; // (she is not here yet: nobody has them)
  private nothing = -Infinity; // (from here on it is said that one of them came to nothing)

  /** The pitch of this piece of sound, how loud and how long it was. While she speaks herself it may be her own voice. */
  hear([at, loud]: [number, number], ms: number, now: number, sheSpeaks = false) {
    if (now - this.last > APART) this.close();
    if (!at || sheSpeaks || loud < this.peak * QUIET) return;
    const step = this.before ? Math.abs(Math.log2(at / this.before)) : 0;
    const moved = Math.abs(step - Math.round(step)); // (a hum is met at twice its pitch too)
    if (moved > STEADY) {
      this.moved += moved;
      this.moving += ms;
    }
    this.before = at;
    this.peak = Math.max(this.peak, loud);
    this.voice += ms;
    this.last = now;
    if (this.sentence()) this.spoke = now;
  }

  /** Words of theirs came, or her agent is through with what was said. `tells`: it says so of every sentence. */
  answered(now: number, tells = false) {
    this.nothing = -Infinity;
    if (now - this.last > 200) this.close();
    if (tells) this.given = GIVEN[2];
    if (!this.ends.length) {
      this.read ||= this.voice > 0;
      return;
    }
    const took = now - this.ends[0];
    if (!tells) this.given = Math.min(Math.max(4 * took, GIVEN[0]), GIVEN[2]);
    this.ends = this.ends.length > 1 ? this.ends.filter((end) => now - end < BEHIND) : [];
  }

  /** They typed instead: what the line stood for is not told any more. One said just now still waits for its words. */
  typed(now: number) {
    this.nothing = -Infinity;
    this.ends = this.ends.filter((end) => now - end < WAITS);
  }

  /** Whether one of them waits too long. `kept`: the page keeps them for her, so they wait until she is here and has them.
   * While they speak on none does: a softer voice, a laugh or a breath looks like an end here and is none, and the words of a
   * long story come with its real one. */
  late(now: number, kept = false): boolean {
    if (now - this.last > APART) this.close();
    if (this.kept && !kept) this.ends = this.ends.map(() => now - WAITS); // (from here on she works on them)
    this.kept = kept;
    const since = kept ? this.ends[0] : Math.max(this.ends[0], this.spoke);
    if (!kept && now - since >= this.given) {
      // (she never said a word of it: the next one is not waited for as long. Her words may come behind a quick line's end)
      this.ends.shift();
      this.nothing = Math.max(now, since + GIVEN[1]);
      this.given = GIVEN[0];
    }
    return now - since >= WAITS || now < this.nothing; // (until it is said that nothing came, it waits)
  }

  /** Whether one of them came to nothing: no words, and no word of her agent about it. */
  lost(now: number): boolean {
    return now >= this.nothing && now - this.nothing < TOLD;
  }

  private sentence() {
    return this.voice >= SENTENCE && this.moved >= MOVES && this.moving >= LIVELY * this.voice;
  }

  private close() {
    if (this.sentence() && !this.read) {
      this.ends.push(this.last);
      this.nothing = -Infinity;
    }
    this.voice = this.moved = this.moving = this.peak = this.before = 0;
    this.read = false;
  }
}
