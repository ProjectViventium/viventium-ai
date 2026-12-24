import type { Settings } from '@/app/settings/lib/api';

export type ConversationMind = {
  label: string;
  detail: string;
  state: 'selected' | 'paused' | 'backup' | 'setup' | 'pending' | 'connection';
  accounts?: true; // (what helps stands in Accounts, not in Brain)
};

// A plan its provider refused, by how it was last found (core/accounts.py kind): no fault of the connection.
export const PLAN_TROUBLE: Record<string, string> = {
  limited: 'Plan limit reached',
  refused: 'Plan refused',
  sign_in: 'Sign in again',
};

// A local settings read can fail briefly while the app starts. A denied request must stay closed.
export async function conversationSettings(response: Response): Promise<Settings | null> {
  if (response.status === 408 || response.status >= 500) throw new Error('Settings unavailable');
  return response.ok ? response.json() : null;
}

// This is the configured choice. A configured model alone does not establish connectivity,
// a signed-in account, or which model handled a previous turn.
export function conversationMind(settings: Settings): ConversationMind | undefined {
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
  if (switching === 'waiting' || switching === 'restarting') {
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
  if (settings.backup && settings.backup_now && settings.backup_of === id) {
    return {
      label: settings.backup + ' · Backup',
      detail: configured,
      state: 'backup',
    };
  }
  if (mind.where === 'plan' && !mind.needs && account) {
    // Chat and background work can share a provider but use different subscriptions.
    const row = mind.connection ? account[mind.connection] : (account.mind ?? account.plan);
    if (row && 'checking' in row && row.checking) {
      return { label: 'Checking plan…', detail: configured, state: 'pending' };
    }
    if (row && (!row.on || !row.use || (row.state && row.state !== 'connected'))) {
      return {
        label: PLAN_TROUBLE[row.state ?? ''] ?? 'Check connection',
        detail: configured,
        state: 'connection',
        ...(PLAN_TROUBLE[row.state ?? ''] ? { accounts: true } : {}),
      };
    }
  }
  if (mind.where === 'key' && account?.key?.state === 'refused') {
    return {
      label: 'Check connection',
      detail: configured + ' · Key refused',
      state: 'connection',
    };
  }
  return {
    label: [mind.model || mind.provider, mind.needs ? 'Needs setup' : shownWhere]
      .filter(Boolean)
      .join(' · '),
    detail: configured,
    state: mind.needs ? 'setup' : 'selected',
  };
}

// Only Auto follows the conversation. A manual size belongs to the window, never a turn.
export type FaceSize = 'auto' | 'large' | 'small';
export function faceSize(value: string | null): FaceSize {
  return value === 'large' || value === 'small' ? value : 'auto';
}
const sizeKey = 'viventium.conversation.size';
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
}

// History is always on screen. An incoming request for approval, active call, or new
// conversation gets the larger transcript. A single welcome can sit under the full face.
export function preferThread(
  messages: ReadonlyArray<{ from?: { isLocal: boolean }; attributes?: Record<string, string> }>,
  talking: boolean,
  thinking: boolean,
  size: FaceSize = 'auto'
): boolean {
  if (size !== 'auto') return size === 'small';
  return (
    talking ||
    thinking ||
    messages.length > 1 ||
    messages.some((message) => message.from?.isLocal || !!message.attributes?.['viv.approval'])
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

// Catching up needs something to catch up on: words of theirs from before this page opened.
export function talkedBefore(earlier?: ReadonlyArray<{ from?: { isLocal: boolean } }>) {
  return !!earlier?.some((line) => line.from?.isLocal);
}

// A suggestion only fills an empty draft. Sending still goes through the user's normal action.
export function catchUpSuggestion(message: string, fileCount: number, sending: boolean) {
  return !message && !fileCount && !sending
    ? 'What did I finish today, and what’s still open?'
    : undefined;
}
