// What the menu bar changes on this conversation, live (her ears, eyes, Wing and Listen
// only). Her agent follows it and tells the page on the room's own text stream (topic "viv.live", call/agent.py
// menu_asked; core/live.py): the microphone on or off (her agent then follows the microphone, as it always does), the
// mode to show, a look again at how she is shown (Soulface or the dots, which face, a picture of the person's own), or at
// the line under the message box (an account met its limit or was refused, or answers again). Typed state only; no
// imports, so it runs as it is in Node too (tests/live_ask.mjs).

export type Live = {
  ears?: boolean;
  mode?: string;
  mode_at?: number;
  presence?: string;
  face?: string;
  art?: string;
  palette?: boolean;
  accounts?: boolean;
  answered?: boolean;
};

export const LOOK_AGAIN = 'viv:look'; // (presence.tsx looks again at once)
export const ACCOUNTS_MOVED = 'viv:accounts'; // (call-mode.tsx looks again at its line alone)
export const MICROPHONE_FAILED = 'viv:microphone-failed'; // (said where the microphone button's own failures are)

/** What one message from her agent asks of the page: each part done by the page's own controls. */
export function liveAsk(
  said: Live,
  page: {
    microphone: (on: boolean) => unknown;
    mode: (id: string, at?: number) => void;
    look: () => void;
    accounts: (answered: boolean) => void;
  }
): void {
  if (typeof said.ears === 'boolean') page.microphone(said.ears);
  if (typeof said.mode === 'string' && said.mode) page.mode(said.mode, said.mode_at); // (when it was chosen: lib/mode-choice.ts)
  if (
    said.palette === true ||
    [said.presence, said.face, said.art].some((moved) => typeof moved === 'string')
  )
    page.look();
  if (said.accounts === true) page.accounts(said.answered === true);
}
