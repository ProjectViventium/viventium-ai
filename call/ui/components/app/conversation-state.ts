import type { Account, Settings } from '@/app/settings/lib/api';

export type ConversationMind = {
  label: string;
  detail: string;
  state: 'selected' | 'paused' | 'backup' | 'setup' | 'pending' | 'connection';
  local?: true;
  accounts?: true; // (what helps stands in Accounts, not in Brain)
  again?: true; // (its sign-in, on as last known, has not answered yet: looked at again soon)
};

// A plan its provider refused, by how it was last found (core/accounts.py kind): no fault of the connection.
export const PLAN_TROUBLE: Record<string, string> = {
  limited: 'Plan limit reached',
  refused: 'Plan refused',
  sign_in: 'Sign in again',
};
// A key at its limit, as its line in Accounts says it.
export const KEY_LIMIT = 'Limit reached';

/** How the sign-in or key chat uses was last found, as far as chat meets it. What only the voice found of a key is no
 * trouble of chat, nor is a limit where another sign-in they added to the same plan has room (chat goes on with that one,
 * and Accounts says Connected). */
export function chatState(account: Account, line: 'key' | 'mind' | 'plan'): string {
  const state = account[line]?.state ?? '';
  const passed =
    line === 'key'
      ? account.key.by === 'voice'
      : line === 'plan' &&
        ['limited', 'down', 'refused', 'sign_in'].includes(state) &&
        account.plan?.accounts?.some((x) => x.status === 'ready' && x.use && !x.state);
  return passed ? '' : state;
}

// A local settings read can fail briefly while the app starts. A denied request must stay closed.
export async function conversationSettings(response: Response): Promise<Settings | null> {
  if (response.status === 408 || response.status >= 500) throw new Error('Settings unavailable');
  return response.ok ? response.json() : null;
}

// This is the configured choice. A configured model alone does not establish connectivity,
// a signed-in account, or which model handled a previous turn.
export function conversationMind(
  settings: Settings,
  starting = false
): ConversationMind | null | undefined {
  if (starting) return null; // The profile can still name a different account until setup chooses.
  const id = settings?.choices?.mind?.id;
  if (!id || !settings.parts?.mind?.options) return;
  // (set by hand, outside the choices in Brain: settings/service.py read_choice)
  if (id === 'other')
    return { label: 'Set by hand', detail: 'Set by hand, outside Brain', state: 'selected' };
  const mind = settings.parts.mind.options.find((option) => option.id === id);
  if (!mind) return;
  const account = mind.account ? settings.accounts?.find((a) => a.id === mind.account) : undefined;
  const plan = mind.where === 'plan' && account?.product;
  const where = plan ? plan + ' plan' : settings.where?.[mind.where]?.name;
  // (the line by the message box says "Local" when she runs on this Mac)
  const shownWhere = mind.where === 'mac' ? 'Local' : where;
  const configured =
    'Selected in Brain · ' + [mind.provider, mind.model, where].filter(Boolean).join(' · ');
  const switching = settings.applying?.state;
  // (only while another model still answers: never for the hearing, nor once the talk goes on with the chosen one)
  if ((switching === 'waiting' || switching === 'restarting') && settings.applying.mind) {
    return {
      label: 'Switch pending',
      detail: configured + ' · Waiting to switch',
      state: 'pending',
    };
  }
  if (switching === 'failed') {
    return {
      label: mind.where === 'mac' ? 'Could not switch' : 'Check connection',
      detail: configured + ' · Could not switch',
      state: 'connection',
    };
  }
  if (settings.paused) {
    return {
      label: 'Replies paused',
      detail: configured,
      state: 'paused',
    };
  }
  // Chat and background work can use different subscriptions.
  const line = mind.connection || (mind.where === 'key' ? 'key' : account?.mind ? 'mind' : 'plan');
  const row = account?.[line];
  // (this Mac's own sign-in is off, and another they added to the same plan answers)
  const extra =
    line === 'plan' &&
    row?.use === false &&
    account?.plan?.accounts?.some((a) => a.use && a.status === 'ready');
  const state = account && row ? chatState(account, line) : '';
  const again = row && 'checking' in row && row.checking ? { again: true as const } : {};
  const unavailable = row && !extra && (!row.on || !row.use || (state && state !== 'connected'));
  const last = settings.last_mind;
  const switched = (last?.seen ?? 0) < (settings.mind_chosen_at ?? 0);
  if (
    !switched &&
    last?.provider &&
    last.seen &&
    (!settings.backup_of || settings.backup_of === id) &&
    last.seen >= (settings.backup_seen ?? 0) &&
    ((settings.backup_now && settings.backup_seen) ||
      (plan && last.provider !== plan && (row?.use !== false || extra)))
  ) {
    return { label: last.provider + ' answered', detail: configured, state: 'backup', ...again };
  }
  if (plan && settings.backup_answers && (mind.needs || unavailable)) {
    const next = settings.parts.mind.options.find(
      (o) => o.where === 'plan' && o.model === settings.backup_answers
    );
    const other = next && settings.accounts?.find((a) => a.id === next.account);
    if (other?.product && other !== account)
      return {
        label: other.product + ' answers for now',
        detail: configured,
        state: 'backup',
        accounts: true,
        ...again,
      };
  }
  if (settings.backup && settings.backup_now && settings.backup_of === id) {
    return {
      label: settings.backup + ' · Backup',
      detail: configured,
      state: 'backup',
    };
  }
  if (mind.where !== 'mac' && row?.use === false && !extra) {
    return {
      label: (mind.model || mind.provider) + ' · Switched off',
      detail: configured,
      state: 'connection',
      accounts: true,
    };
  }
  if (mind.where === 'plan' && !mind.needs && account) {
    if (row && 'checking' in row && row.checking) {
      if (!row.on) return { label: 'Checking plan…', detail: configured, state: 'pending' };
      // (on as last known: it keeps its name while it is asked again, never a word that comes and goes in a talk)
    }
    if (unavailable) {
      return {
        label: PLAN_TROUBLE[state] ?? 'Check connection',
        detail: configured,
        state: 'connection',
        ...(PLAN_TROUBLE[state] ? { accounts: true } : {}),
        ...again,
      };
    }
  }
  const key = mind.where === 'key' && account?.key ? chatState(account, 'key') : '';
  if (key === 'limited') {
    return {
      label: KEY_LIMIT,
      detail: configured,
      state: 'connection',
      accounts: true,
    };
  }
  if (key === 'refused' || (key === 'sign_in' && !mind.needs)) {
    return {
      label: 'Check connection',
      detail: configured + ' · Key refused',
      state: 'connection',
    };
  }
  return {
    label:
      switched && plan && !mind.needs
        ? 'Next answer · ' + (mind.model || mind.provider) + ' · ' + shownWhere
        : [mind.model || mind.provider, mind.needs ? 'Needs setup' : shownWhere]
            .filter(Boolean)
            .join(' · '),
    detail: configured,
    state: mind.needs ? 'setup' : 'selected',
    ...(mind.where === 'mac' && !mind.needs ? { local: true as const } : {}),
    ...again,
  };
}

// Only Auto follows the conversation. A tap on the small face keeps it large.
const sizes = ['auto', 'small', 'medium', 'large'] as const;
export type FaceSize = (typeof sizes)[number];
export const faceSizes = sizes.map((id) => ({ id, name: id[0].toUpperCase() + id.slice(1) }));
export function faceSize(value: string | null): FaceSize {
  return sizes.find((id) => id === value) ?? 'auto';
}
const sizeKey = 'viventium.conversation.size';
const sizeSaid = 'viventium:face-size';
export function readFaceSize(): FaceSize {
  try {
    return faceSize(window.localStorage.getItem(sizeKey));
  } catch {
    return 'auto';
  }
}
export function saveFaceSize(size: FaceSize) {
  try {
    window.localStorage.setItem(sizeKey, size);
  } catch {
    // If storage is disabled the current window still keeps the selection.
  }
  if (typeof window !== 'undefined')
    window.dispatchEvent?.(new CustomEvent(sizeSaid, { detail: size }));
}

/** Chosen in Settings while the conversation stays on behind it, or in another window of this Mac: it takes it at once. */
export function followFaceSize(set: (size: FaceSize) => void): () => void {
  const said = (event: Event) => set(faceSize((event as CustomEvent<string>).detail));
  const other = (event: StorageEvent) => {
    if (event.key === sizeKey) set(faceSize(event.newValue));
  };
  window.addEventListener(sizeSaid, said);
  window.addEventListener('storage', other);
  return () => {
    window.removeEventListener(sizeSaid, said);
    window.removeEventListener('storage', other);
  };
}

// History is always on screen. An incoming request for approval, active call, or new
// conversation gets the larger transcript. A single welcome can sit under the full face, and
// a welcome still on its way changes nothing: the face is one size from the start.
export function preferThread(
  messages: ReadonlyArray<{ from?: { isLocal: boolean }; attributes?: Record<string, string> }>,
  talking: boolean,
  size: FaceSize = 'auto'
): boolean {
  if (size !== 'auto') return size === 'small';
  return (
    talking ||
    messages.length > 1 ||
    messages.some((message) => message.from?.isLocal || !!message.attributes?.['viv.approval'])
  );
}

// Whether a conversation goes on aloud and needs the room for its words. Talk that comes on behind her hello, with nothing
// else said yet, moves nothing: the first thing somebody says does.
export function aloud(talking: boolean, onCall: boolean, shown: ReadonlyArray<unknown>): boolean {
  return onCall || (talking && shown.length > 1);
}

// Whether she thinks about something somebody said here: in this window, or as the last word of what was there before it
// opened. Without that the page has no word for it: what comes is her own hello.
// (one kept for the end of her answer is asked only then)
type Line = { from?: { isLocal: boolean }; attributes?: Record<string, string> };
export function someoneAsked(turns: ReadonlyArray<Line>, shown: ReadonlyArray<Line>): boolean {
  const now = (line: Line) => !line.attributes?.['viv.later'];
  return (
    turns.some((line) => line.from?.isLocal && now(line)) || !!shown.findLast(now)?.from?.isLocal
  );
}

// The toolbar may only mute. The track itself remains the source of truth for its indicator.
export function listenForMute(
  target: EventTarget,
  participant: { setMicrophoneEnabled: (on: boolean) => Promise<unknown> }
) {
  const mute = () => {
    void participant.setMicrophoneEnabled(false).catch(() => {
      target.dispatchEvent(new Event('viv:mute-failed'));
    });
  };
  target.addEventListener('viv:mute', mute);
  return () => target.removeEventListener('viv:mute', mute);
}
