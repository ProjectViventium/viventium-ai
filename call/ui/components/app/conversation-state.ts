import type { Settings } from '@/app/settings/lib/api';

export type ConversationMind = {
  label: string;
  detail: string;
  state: 'selected' | 'paused' | 'backup' | 'setup' | 'pending' | 'connection';
};

// This is the configured choice. A configured model alone does not establish connectivity,
// a signed-in account, or which model handled a previous turn.
export function conversationMind(settings: Settings): ConversationMind | undefined {
  const id = settings?.choices?.mind?.id;
  if (!id || !settings.parts?.mind?.options) return;
  const mind = settings.parts.mind.options.find((option) => option.id === id);
  if (!mind) return;
  const where = settings.where?.[mind.where]?.name;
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
      label: 'Check connection',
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
  if (
    mind.where === 'key' &&
    settings.accounts?.some(
      (account) => account.id === mind.account && account.key?.state === 'refused'
    )
  ) {
    return {
      label: 'Check connection',
      detail: configured + ' · Key refused',
      state: 'connection',
    };
  }
  return {
    label: [mind.model || mind.provider, mind.needs ? 'Needs setup' : where]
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

// A suggestion only fills an empty draft. Sending still goes through the user's normal action.
export function catchUpSuggestion(message: string, fileCount: number, sending: boolean) {
  return !message && !fileCount && !sending
    ? 'What did I finish today, and what’s still open?'
    : undefined;
}
