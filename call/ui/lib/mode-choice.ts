// The page's own last Mode choice, so a mode her agent tells it late never undoes a later one. Her agent tells the page
// every change of the saved mode, with when it was chosen (core/live.py changes, "mode_at"), the page's own choices
// too: a tap on Wing then at once on Listen only could see Wing told back after Listen only was shown, and the next
// tap on the lit Listen only then chose it again instead of turning her voice off. Typed state only; no imports, so
// it runs as it is in Node too (tests/mode_told.mjs).

const CROSSED_MS = 2_000;
const FRESH_MS = 10_000; // (only just after its own choice: a phone page's clock may differ from the Mac's)

export function modeChoices(now: () => number = Date.now) {
  let mine = { at: 0, made: -Infinity };
  return {
    /** The page chose a mode itself; at: when, in seconds, as saved (saveMode). */
    chose(at: number) {
      mine = { at, made: now() };
    },
    /** Whether the page chose a mode itself after `started` (ms, as Date.now()): a settings read sent before it says
     * the mode as it was then. */
    choseSince(started: number) {
      return mine.made >= started;
    },
    /** Whether a mode her agent told, chosen at `told` (seconds), is to be shown: not one chosen before the page's own
     * last choice, made just now. One without a time (her quiet notice, viv.quiet) can have been on its way when the
     * page chose, so it is shown only once that choice is a moment old. */
    shows(told?: number) {
      const age = now() - mine.made;
      if (typeof told !== 'number' || !Number.isFinite(told)) return age >= CROSSED_MS;
      return !(told < mine.at - 0.001 && age < FRESH_MS);
    },
  };
}

export const pageModes = modeChoices();
