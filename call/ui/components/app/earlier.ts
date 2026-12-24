'use client';

import { useEffect, useMemo, useRef, useState } from 'react';
import { usePathname } from 'next/navigation';
import type { LocalParticipant } from 'livekit-client';
import { type ReceivedMessage, useSessionContext } from '@livekit/components-react';
import { type Said, nativePair } from '@/lib/native-call';
import { heldInHistory } from '@/lib/offered-once';
import { useAway } from '@/lib/put-away';

// A typed chat opens on the last of the one conversation, from any channel: when her agent joins it sends
// what she herself remembers of it (topic "viv.history", call/agent.py). Shown above the chat's own messages,
// so a chat reads as the same relationship going on, not as a blank page. Until she is here, a paired phone's app shows it
// as it was last: the app keeps those lines (vivLast), the page never writes them down, and only what she sends is kept,
// from her record as it stands (call/agent.py show_history), so what they asked to forget goes from the phone too. On this
// Mac the page asks for them itself, of the same record (api/token/last), before she is there.

const last = (): Said[] => {
  const kept = nativePair() && window.vivLast;
  return Array.isArray(kept) ? kept : [];
};
const onThisMac = () =>
  typeof window !== 'undefined' &&
  !nativePair() &&
  ['127.0.0.1', 'localhost'].includes(window.location.hostname);
/** Her record's last lines as they stand now; `null` when they cannot be read whole; undefined when the look itself failed. */
async function fromRecord(): Promise<Said[] | null | undefined> {
  try {
    const answer = await fetch('/api/token/last', { cache: 'no-store' });
    if (!answer.ok) return undefined;
    return await answer.json();
  } catch {
    return undefined;
  }
}
// (asked for as this code comes in, before the first drawing: her record is being read by the time the page asks for itself)
if (onThisMac() && window.location.pathname === '/') void fromRecord();

const MOST = 200_000; // characters, the newest lines first
function keep(said: Said[]) {
  let room = MOST;
  const from = said.findLastIndex((line) => (room -= line.text.length) < 0) + 1;
  nativePair()?.postMessage({ said: JSON.stringify(said.slice(from)) });
}

// (by their times: a line written late stands behind a newer one)
const newest = (said: Said[]) => Math.max(0, ...said.map((line) => line.t));
const oldest = (said: Said[]) => (said.length ? Math.min(...said.map((line) => line.t)) : 0);
const between = (said: Said[], from: number, until: number) =>
  said.filter((line) => line.t >= from && line.t <= until);
const row = (line: Said) => line.turn ?? `${line.t} ${line.role}`;
/** A line they put right comes back whole, with this mark in it (core/life.py tagged): on an open page it stays as it was said. */
const PUT_RIGHT = /\[the user corrected this on [^\]"]*: "[^"]*"\] /;
const putRight = (now: string, was: string) => now !== was && now.replace(PUT_RIGHT, '') === was;
/** What her record holds by a new reading of it: `known` until then, from the moment `from` on what was read now. (What lies
 * before the first line of a reading was only not told again: she hands over the last days, or the newest lines.) */
const now = (known: Said[], said: Said[], from = oldest(said)) => {
  const was = new Map(known.map((line) => [row(line), line]));
  return [
    ...known.filter((line) => line.t < from),
    ...said.map((line) => {
      const one = was.get(row(line));
      return one && putRight(line.text, one.text) ? one : line;
    }),
  ];
};

const received = (said: Said[], me: LocalParticipant) => {
  const met = new Map<string, number>(); // (a line no page numbered is known by its time, so it keeps its place as she sends more)
  const name = (item: Said) => {
    const at = `earlier-${item.t}-${item.role}`;
    const n = met.get(at) ?? 0;
    met.set(at, n + 1);
    return n ? `${at}-${n}` : at;
  };
  return said.map(
    (item) =>
      ({
        id: item.turn ?? name(item),
        timestamp: item.t * 1000,
        // (what she put in a call's chat was simply shown there, as it is here)
        message: item.text.replace(/^\(in the chat\) /, ''),
        attributes:
          item.role === 'assistant' && item.interrupted === true
            ? { 'viv.speech.interrupted': '1' }
            : undefined,
        attachedFiles: (item.files ?? []).map((f) => ({
          name: f.name,
          size: f.bytes,
          type: f.type,
        })),
        type: item.role === 'user' ? 'chatMessage' : 'agentTranscript',
        from: item.role === 'user' ? me : undefined,
      }) as unknown as ReceivedMessage
  );
};

/** `earlier`: what stands above the room's own lines. `known`: all her record held as it was last read here, the room's own
 * lines too: what goes from it was forgotten (useStanding). */
export function useEarlier(on: boolean) {
  const { room } = useSessionContext();
  const [earlier, setEarlier] = useState(() => received(last(), room?.localParticipant));
  const [known, setKnown] = useState(earlier);
  const record = useRef(last()); // (the same, as it came)
  const from = useRef(0); // (where her readings begin; it moves on only as something newer is said)
  const upTo = useRef(0); // (the newest line of the reading `from` was taken from)
  const hers = useRef<number | null>(null); // (she is in this room and has sent them: when the newest of them was said)
  const stands = useRef(''); // (the lines that stand here, as they came)
  const away = useAway();
  const chat = usePathname() === '/';
  useEffect(() => {
    if (!on) hers.current = null;
  }, [on]);
  // As the page opens, as its closed window is opened again and as they come back from Settings, where they may have
  // forgotten a line: what stands here is what her record holds now. Of what is said from here on, or since she sent
  // them, the room itself tells: an answer never shows it a second time. (As they go to Settings it is only read: what
  // was said here until then is known, should they forget it there.)
  useEffect(() => {
    if (away || !onThisMac() || (!chat && !stands.current)) return;
    let here = true,
      wait = 1000,
      again: number | undefined;
    const look = async () => {
      const sent = hers.current;
      const until = sent ?? Date.now() / 1000;
      const held = record.current;
      const all = await fromRecord();
      if (!here) return;
      if (sent !== hers.current) return; // (she has sent them meanwhile: her word is the newer one)
      if (held !== record.current) return void look(); // (a line was kept meanwhile: this reading may be from before it)
      if (!all) again = window.setTimeout(look, (wait *= 2));
      if (all === undefined) return; // (nobody answered: what stands stays. `null`: it cannot be read, so none stands)
      if (all) {
        if (all.length && newest(all) > upTo.current)
          [from.current, upTo.current] = [oldest(all), newest(all)];
        record.current = now(record.current, all, from.current);
      }
      // (it cannot be read: what stood above waits, also where this room had it too; what was only said here stays)
      const readable = all ? record.current : record.current.filter((line) => line.t > until);
      if (chat || all) setKnown(received(readable, room?.localParticipant));
      if (!chat) return;
      const said = all ? between(record.current, from.current, until) : [];
      if (stands.current !== (stands.current = JSON.stringify(said)))
        setEarlier(received(said, room?.localParticipant));
    };
    void look();
    return () => {
      here = false;
      window.clearTimeout(again);
    };
  }, [away, chat, room]);
  useEffect(() => {
    if (!on || !room) return;
    let here = true;
    room.registerTextStreamHandler('viv.history', async (reader) => {
      try {
        const said: Said[] = JSON.parse(await reader.readAll());
        if (!here) return;
        hers.current = newest(said);
        // (as she comes she leaves out what was said in this room: call/agent.py)
        const since = record.current.filter((line) => line.t > newest(said));
        record.current = [...now(record.current, said), ...since];
        if (said.length) [from.current, upTo.current] = [oldest(said), newest(said)];
        const above = between(record.current, from.current, hers.current);
        stands.current = JSON.stringify(above);
        setEarlier(received(above, room.localParticipant));
        setKnown(received(record.current, room.localParticipant));
        keep(said);
      } catch {
        // only a courtesy: the chat works without it
      }
    });
    // (her newest lines after each line said here, for the next opening: nothing on this page moves, but one they asked
    // her to forget goes from it too. Those before the first of them are only not told again; none told: not read)
    room.registerTextStreamHandler('viv.kept', async (reader) => {
      try {
        const said: Said[] = JSON.parse(await reader.readAll());
        if (!here) return;
        keep(said);
        const until = hers.current;
        if (!said.length || until === null) return; // (what stands above has not come yet)
        record.current = now(record.current, said);
        setKnown(received(record.current, room.localParticipant));
        const above = between(record.current, from.current, until);
        if (stands.current !== (stands.current = JSON.stringify(above)))
          setEarlier(received(above, room.localParticipant));
      } catch {
        // (the next one comes with the next line)
      }
    });
    return () => {
      here = false;
      room.unregisterTextStreamHandler('viv.history');
      room.unregisterTextStreamHandler('viv.kept');
    };
  }, [on, room]);
  // The page owns its history through a transport restart.
  // A fresh history (including an empty one) still replaces it immediately.
  return { earlier, known };
}

const under = (stood: ReceivedMessage[], received: ReceivedMessage[]) => {
  if (!stood.length) return received;
  const there = new Set(stood.map((line) => line.id));
  return [...stood, ...received.filter((line) => !there.has(line.id))];
};

type Row = { id: string; said: string; part: boolean };
/** Which row of her record each of the room's lines is, and its words then: typed ones by their number, the others by their
 * words, once: from then on a row that goes or changes is known by itself, not by how it reads. */
const rowsOf = (rows: Map<string, Row>, known: ReceivedMessage[], lines: ReceivedMessage[]) => {
  const taken = new Set([...rows.values()].map((one) => one.id));
  const left = known.filter((line) => !taken.has(line.id));
  const ids = new Map(left.map((line) => [line.id, line]));
  const found = heldInHistory(
    left,
    lines.filter((line) => !rows.has(line.id))
  );
  const all = new Map(rows);
  for (const line of lines) {
    const typed = ids.get(line.attributes?.['viv.turn'] ?? '');
    const one = typed ?? found.get(line.id);
    if (!one || all.has(line.id)) continue;
    const [here, whole] = [line.message.trim(), one.message.trim()];
    // (of what they said with a pause in it)
    const part = !typed && !!line.from?.isLocal && here !== whole && whole.includes(here);
    all.set(line.id, { id: one.id, said: one.message, part });
  }
  return all;
};

/** What was said since this page opened, through a closed room too: LiveKit's lists only grow, and are emptied as a room
 * closes, which an update does for a moment. What stood stays until her record gives it again (a new `earlier`). What her
 * record held and holds no more (`known`) was forgotten: it does not come back out of the room, unless it is taken back;
 * and where only a part of a line was, the rest of it stands. */
export function useStanding(
  received: ReceivedMessage[],
  earlier: ReceivedMessage[],
  known = earlier
) {
  const [last, setLast] = useState({
    received,
    earlier,
    known,
    stood: [] as ReceivedMessage[],
    rows: new Map<string, Row>(),
  });
  let { stood, rows } = last;
  if (last.known !== known) {
    const lines = under(stood, received);
    rows = rowsOf(rowsOf(rows, last.known, lines), known, lines); // (also those that came behind the reading that had them)
  }
  if (last.earlier !== earlier) stood = [];
  else if (received.length < last.received.length) stood = under(stood, last.received);
  if (last.received !== received || last.earlier !== earlier || last.known !== known)
    setLast({ received, earlier, known, stood, rows });
  return useMemo(() => {
    const lines = under(stood, received);
    if (!rows.size) return lines;
    const words = new Map(known.map((line) => [line.id, line.message]));
    return lines.flatMap((line) => {
      const one = rows.get(line.id);
      const now = one && words.get(one.id);
      if (!one || now === one.said) return [line];
      if (one.part && now?.includes(line.message.trim())) return [line];
      return now === undefined || one.part ? [] : [{ ...line, message: now }];
    });
  }, [stood, received, known, rows]);
}
