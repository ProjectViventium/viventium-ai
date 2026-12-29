// Derive the words and targets in Settings from the same options the user can select.
// A provider can have three separate connections. A Worker sign-in is not a chat plan.
import { KEY_LIMIT, PLAN_TROUBLE, chatState } from '@/components/app/conversation-state';
import type { Account, One, Option, Settings } from './api';

export type Connection = 'key' | 'mind' | 'plan';
export type Uses = Record<Connection, string[]> & {
  targets: Partial<Record<Connection, 'voice' | 'brain' | 'media'>>;
};

export function selectedMind(s: Settings) {
  return s.parts.mind.options.find((o) => o.id === s.choices.mind.id);
}

function accountFor(s: Settings, o: Option) {
  return s.accounts.find((a) => a.id === o.account);
}

export function connectionUses(s: Settings, a: Account): Uses {
  const used: Uses = { key: [], mind: [], plan: [], targets: {} };
  function add(
    o: Option | undefined,
    label: string,
    section: 'brain' | 'voice' | 'media',
    conversation = false
  ) {
    if (!o || o.where === 'mac' || o.account !== a.id) return;
    const line =
      o.connection || (o.where === 'key' ? 'key' : conversation && a.mind ? 'mind' : 'plan');
    used.targets[line] ??= section;
    if (!used[line].includes(label)) used[line].push(label);
  }
  add(selectedMind(s), 'Chat', 'brain', true);
  for (const part of ['listen', 'talk', 'manager'] as const) {
    const option = s.parts[part].options.find((o) => o.id === s.choices[part].id);
    add(option, s.parts[part].name, part === 'manager' ? 'brain' : 'voice', part !== 'manager');
  }
  for (const o of s.parts.hands.options)
    if (s.choices.hands.use.includes(o.id)) add(o, s.parts.hands.name, 'brain');
  for (const kind of ['photos', 'videos'] as const) {
    const column = s.media.parts[kind];
    add(
      column.options.find((o) => o.id === s.media.choices[kind]),
      column.name,
      'media'
    );
  }
  return used;
}

// runtime.chatgpt_status uses "connected". Native account records use an empty failure state.
export function healthy(state: string) {
  return !state || state === 'connected';
}

// A shortcut must never silently substitute a different account, model or chosen effort.
// For a different model or an unavailable connection, the full table remains the way to choose.
export function matchingPlan(s: Settings): { choice: One; name: string } | undefined {
  const current = selectedMind(s);
  if (current?.where !== 'key' || !current.account) return;
  const account = accountFor(s, current);
  if (!account) return;
  const plan = account.mind ?? account.plan;
  if (
    !plan?.on ||
    !plan.use ||
    !healthy(plan.state) ||
    account.mind?.checking ||
    account.mind?.pending ||
    account.mind?.setup ||
    account.mind?.last === 'keychain_locked'
  )
    return;
  const alternatives = s.parts.mind.options.filter(
    (o) =>
      o.where === 'plan' && o.account === current.account && o.model === current.model && !o.needs
  );
  if (alternatives.length !== 1) return;
  const option = alternatives[0];
  const effort = s.choices.mind.effort || current.effort;
  if (effort && !option.efforts?.includes(effort)) return;
  return {
    choice: { id: option.id, effort: effort ?? option.effort },
    name: account.product || account.name,
  };
}

export function chatStatus(s: Settings): { label: string; detail: string; warn?: string } {
  const mind = selectedMind(s);
  if (!mind) return { label: 'Check model', detail: 'Choose a chat model.' };
  const account = accountFor(s, mind);
  const name = account?.product || mind.provider;
  const basis = {
    mac: { label: 'On this Mac', detail: 'Chat is set to run on this Mac.' },
    // (named as in Brain and beside the message box: components/app/conversation-state.ts)
    plan: {
      label: account?.product ? account.product + ' plan' : 'Subscription',
      detail: 'Chat is set to use your ' + name + ' subscription.',
    },
    key: {
      label: 'Pay per use',
      detail: 'Chat is set to pay per use with your ' + mind.provider + ' API key.',
    },
  }[mind.where];
  const way = mind.where === 'key' ? 'key' : account?.mind ? 'mind' : 'plan';
  const connection = account?.[way];
  const state = account ? chatState(account, way) : ''; // (as the line under the message box has it)
  const warn = s.paused
    ? 'Replies paused'
    : s.backup_now && s.backup_of === mind.id && s.backup
      ? 'Backup selected: ' + (s.backup_answers ?? s.backup)
      : mind.where === 'key' && state === 'refused'
        ? 'Last key refused'
        : mind.needs ||
            (mind.where !== 'mac' && (!connection?.on || !connection.use || !healthy(state)))
          ? (mind.where === 'plan' ? PLAN_TROUBLE[state] : state === 'limited' && KEY_LIMIT) ||
            'Check connection'
          : undefined;
  return { ...basis, warn };
}
