// Each file she offers, shown once where her words carry it. Telling a Worker's result, her agent offers its file first
// (call/agent.py show_file: a row that is only the file's link, as core/attachments.py link() writes it), and then she
// tells the result; when her words carry the same file's link (a model copies it from the result), the page showed it
// twice, live and again from her record. Decided on the offer row's exact form and the
// file's id, never on her words: what she wrote and the record stay exactly as they are.

// (an offer row: one link to a file of hers, nothing else; its label as link() escapes it)
const OFFER = /^\[(?:\\.|[^\\[\]\n])*\]\(#viv-file-([a-f0-9]{32})\)$/;
// (her code, where a link is her literal text, not a link)
const CODE = /```[\s\S]*?(?:```|$)|`[^`\n]*`/g;

// LiveKit may deliver a download destination a few characters at a time. Show the
// label while Markdown still sees plain paragraph text. Only a complete FileLink
// can turn the label into a download. Never change a caption or its saved bytes.
export function fileLabel(text: string): string {
  return text.replace(/\[([^\[\]\n]+)\]\((#[^\s)]*)$/, (source, label, href) =>
    '#viv-file-'.startsWith(href) || href.startsWith('#viv-file-') ? label + '…' : source
  );
}

type Said = {
  message: string;
  from?: { isLocal?: boolean };
  attributes?: Record<string, string>;
};

/** A reply that consists entirely of a file reference must not silently disappear.
 * Other standalone paragraphs in a longer report can still be omitted as before. */
export function fileOnlyAnswer(messages: Said[], index: number): boolean {
  const row = messages[index];
  return Boolean(
    messages[index - 1]?.from?.isLocal &&
      !row.from?.isLocal &&
      OFFER.test(row.message?.trim() ?? '') &&
      (!messages[index + 1] || messages[index + 1].from?.isLocal)
  );
}

/** The messages as shown: an offer row is left out when a later message of hers, before their next one, links the same named
 *  file outside code (her words carry it). An offer she does not repeat stays, as does every other message. */
export function offeredOnce<T extends Said>(messages: T[]): T[] {
  return messages.filter((said, n) => {
    if (said.from?.isLocal) return true;
    const row = said.message?.trim() ?? '';
    if (!OFFER.test(row)) return true;
    for (const later of messages.slice(n + 1)) {
      if (later.from?.isLocal) return true;
      // The same target under a different name is not a replacement for the real offer.
      if ((later.message ?? '').replace(CODE, '').includes(row)) return false;
    }
    return true;
  });
}

// The agent sends a file row before its report. A second URL labelled with that same
// filename is ambiguous. Keep the native download and render the other label as text.
// Use the exact serialized offer (core.attachments.link) within this reply only.
const DELIVERY = /^\[Download ((?:\\.|[^\\[\]\n])+)\]\(#viv-file-([a-f0-9]{32})\)$/;
export type ReplyFiles = ReadonlyMap<string, string>;

export function replyFiles<T extends Said>(messages: T[]): Map<T, ReplyFiles> {
  const byReply = new Map<T, ReplyFiles>();
  let files: Map<string, string> | undefined;
  for (const line of messages) {
    if (line.from?.isLocal) {
      files = undefined;
      continue;
    }
    const row = DELIVERY.exec(line.message?.trim() ?? '');
    if (row) {
      files ??= new Map();
      files.set(row[1].replace(/\\([\\[\]])/g, '$1'), row[2]);
    } else if (files) {
      byReply.set(line, files);
      files = undefined; // only the report immediately after this group of offers
    }
  }
  return byReply;
}

export function repeatsDownload(
  label: string,
  files: ReplyFiles | undefined,
  offered: { known: boolean; ids: ReadonlySet<string> }
): boolean {
  const id =
    files?.get(label) ??
    (label.startsWith('Download ') ? files?.get(label.slice('Download '.length)) : undefined);
  return !!id && (!offered.known || offered.ids.has(id));
}

// A line that dropped and came back without the page closing it: her history comes again and holds what this page has
// already received, so those lines are shown once, from the history. A line it does not hold (one just sent, an answer
// still being said) stays.
const alike = (a: string, b: string) =>
  a === b || (a.length > 40 && b.length > 40 && a.slice(0, 40) === b.slice(0, 40)); // (an answer cut short ends earlier)

/** The ids of the received lines that the history holds too, each of its lines standing for one of them. */
export function shownInHistory<T extends Said & { id: string }>(
  history: T[],
  received: T[]
): Set<string> {
  const left = history.map((one) => ({ his: !!one.from?.isLocal, said: one.message.trim() }));
  const held = new Set<string>();
  for (const line of [...received].reverse()) {
    if (line.attributes?.['viv.turn']) continue; // (known by its own number: lib/chat-receipt.ts)
    const said = line.message.trim();
    const at = left.findLastIndex(
      (one) => one.his === !!line.from?.isLocal && alike(one.said, said)
    );
    if (at < 0) continue;
    held.add(line.id);
    left.splice(at, 1);
  }
  return held;
}
