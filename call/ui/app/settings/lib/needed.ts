import type { Account, Option, Settings } from './api';

// What the AIs chosen in Brain still need. No page here: tests/needed.mjs runs it from source.

export type Role = 'mind' | 'manager' | 'hands';

// (A key made in the browser that is no longer known there is refused too: it is not typed again but connected again.)
export const refused = (key: Account['key']) =>
  key.state === 'refused' || (!!key.browser && key.state === 'sign_in');
export function refusedKey(option: Option, settings: Settings) {
  return (
    option.where === 'key' &&
    settings.accounts.some((a) => a.id === option.account && refused(a.key))
  );
}
export const ready = (option: Option, settings: Settings) =>
  !option.needs && !refusedKey(option, settings);

// The rows of one list that say what they still need: each company's sign-in and each company's key is asked for once,
// on the first of its rows (what installs here is each row's own).
export const asking = (list: Option[], settings: Settings) =>
  list.filter(
    (o, at) =>
      o.needs === 'model' ||
      (!ready(o, settings) &&
        !list
          .slice(0, at)
          .some((b) => b.account === o.account && b.where === o.where && !ready(b, settings)))
  );

export const chosenIds = (role: Role, settings: Settings) =>
  role === 'hands' ? settings.choices.hands.use : [settings.choices[role].id];
export const chosenOptions = (role: Role, settings: Settings) =>
  chosenIds(role, settings)
    .map((id) => settings.parts[role].options.find((o) => o.id === id))
    .filter((o): o is Option => !!o);

// One subscription signed in is enough: the first of your Workers signed in does the jobs and manages them while your
// other choices wait (settings/service.py meanwhile, vx sign_in). One turned off in Accounts does none.
const working = (settings: Settings) =>
  chosenOptions('hands', settings).some(
    (o) =>
      o.where === 'plan' &&
      ready(o, settings) &&
      settings.accounts.some((a) => a.id === o.account && a.plan?.use)
  );

// The AI a closed line asks for: the first chosen one that is not ready, no other log-in while a Worker has one. The
// opened list still says what each needs.
export function needed(role: Role, settings: Settings) {
  const enough = role !== 'mind' && working(settings);
  return chosenOptions(role, settings).find(
    (o) => !ready(o, settings) && !(enough && o.where === 'plan')
  );
}
