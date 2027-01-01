import type { NoteKind } from './outbox';

const reasons = [
  'release',
  'send',
  'cancel',
  'interrupted',
  'limit',
  'noInput',
  'short',
  'waiting',
  'failed',
  'retry',
] as const;
export type Take = {
  media: NoteKind;
  first: number | null;
  length: number;
  end: 'sent' | 'kept' | 'discarded';
  why: (typeof reasons)[number];
};

// Build the line from a closed vocabulary. Never serialize a filename, a
// device, an error string, or anything else a page might supply.
export function takeLine(value: unknown) {
  if (!value || typeof value !== 'object' || Object.keys(value).length !== 5) return;
  const { media, first, length, end, why } = value as Take;
  const ms = (n: number) => Number.isInteger(n) && n >= 0 && n <= 3600000;
  if (media !== 'voice' && media !== 'video') return;
  if (!['sent', 'kept', 'discarded'].includes(end) || !reasons.includes(why)) return;
  if (!ms(length) || (first !== null && !ms(first))) return;
  return `take media=${media} first=${first ?? '?'} length=${length} end=${end} why=${why}`;
}

export function noteFact(take: Take) {
  void fetch('/api/token/take', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(take),
    keepalive: true,
  }).catch(() => {}); // Delivery and capture never wait on diagnostics.
}
