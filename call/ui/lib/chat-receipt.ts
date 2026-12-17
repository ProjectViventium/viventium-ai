import { ParticipantKind, type Room } from 'livekit-client';
import type { ReceivedMessage } from '@livekit/components-react';

// A page keeps its Room through a rejoin. Keep the unconfirmed draft there, in memory only.
// LiveKit sends a local chat echo before the agent has even finished receiving the files.
type Draft = { key: string; text: string; files: File[] };
const rooms = new WeakMap<Room, ChatReceipt>();

export function chatReceipt(room: Room) {
  let receipt = rooms.get(room);
  if (!receipt) rooms.set(room, (receipt = new ChatReceipt(room)));
  return receipt;
}

export class DeliveryUnconfirmed extends Error {
  constructor() {
    super('Delivery unconfirmed. Retry this message to check.');
  }
}

class ChatReceipt {
  private room: Room;

  constructor(room: Room) {
    this.room = room;
  }

  draft?: Draft;
  private finish?: (saved: boolean) => void;

  send(text: string, files: File[], transfer: (key?: string) => Promise<unknown>) {
    if (this.finish) throw new Error('Sending this message.');
    // Installed agents before receipts only confirm the LiveKit transfer. Keep their original
    // message format and never wait for an acknowledgement they cannot send.
    const supported = Array.from(this.room.remoteParticipants.values()).some(
      (peer) => peer.kind === ParticipantKind.AGENT && peer.attributes['viv.receipt'] === '1'
    );
    if (!supported) {
      return transfer().then(() => {
        this.draft = undefined;
      });
    }
    const last = this.draft;
    const same =
      last &&
      last.text === text &&
      last.files.length === files.length &&
      files.every((file, i) => file === last.files[i]);
    const key = same ? last.key : crypto.randomUUID().replaceAll('-', '');
    this.draft = { key, text, files };
    return new Promise<void>((resolve, reject) => {
      let timeout: ReturnType<typeof setTimeout>;
      const finish = (saved: boolean) => {
        if (this.finish !== finish) return;
        clearTimeout(timeout);
        this.finish = undefined;
        if (saved) {
          this.draft = undefined;
          resolve();
        } else reject(new DeliveryUnconfirmed());
      };
      this.finish = finish;
      // A synchronous failure to start the transfer must also release the pending send.
      try {
        transfer(key).then(
          () => {
            if (this.finish === finish) timeout = setTimeout(() => finish(false), 20_000);
          },
          () => finish(false)
        );
      } catch {
        finish(false);
      }
    });
  }

  disconnect() {
    this.finish?.(false);
  }

  answer(key: string, saved: boolean) {
    if (!this.finish || this.draft?.key !== key) return false;
    this.finish(saved);
    return saved;
  }
}

export function confirmed(
  messages: ReceivedMessage[],
  earlier: ReceivedMessage[],
  saved: Set<string>
) {
  const seen = new Set(earlier.map((m) => m.id));
  return messages.filter((m) => {
    const key = m.from?.isLocal && m.attributes?.['viv.turn'];
    if (!key) return true;
    if (!saved.has(key) || seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}
