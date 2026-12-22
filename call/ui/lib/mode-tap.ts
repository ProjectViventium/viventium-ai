// The top bar's Mode: her three voice modes, named and tapped as in the menu bar. A tap on a mode turns her voice on in it, a tap
// on another changes it in place, a tap on the lit one turns her voice off (the mode stays for next time). Its mode is
// chosen first, so her ears open in it. Typed state only; no imports, so it runs as it is in Node too
// (tests/mode_tap.mjs).

export const MODES = [
  ['talk', 'Talk'],
  ['wing', 'Wing'],
  ['listen', 'Listen only'],
] as const;

export function tapMode(
  on: boolean,
  current: string,
  picked: string,
  page: { choose: (id: string) => void; microphone: (on: boolean) => unknown }
): unknown {
  if (on && picked === current) return page.microphone(false);
  page.choose(picked);
  if (!on) return page.microphone(true);
}
