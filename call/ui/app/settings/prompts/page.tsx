'use client';

import { useEffect, useRef, useState } from 'react';
import { Lock, LockOpen, RotateCcw } from 'lucide-react';
import { Pane } from '../components/glass';
import { Prompt as Field, Open, Sheet } from '../components/mind';
import { To } from '../components/on-phone';
import { useKept } from '../lib/kept';
import { keepUnsaved, letGo, recallUnsaved } from '../lib/last';
import './prompts.css';

// Prompts: every text Viventium is given that the prompt ledger keeps as a file (brain/prompts/ledger.json), by
// category, with the one in force for each: the original, or your own. Unlocked, a text is changed where it stands and
// keeps itself; your words lie beside the original (settings/prompts.py), which one press brings back. When a saved text
// of yours cannot be used (unreadable, not UTF-8, or one that would break what is given), its own place says why and
// that the original is used instead. A text changed on a page of its own (Scheduling, Subconscious) is shown as that
// page keeps it, and names the page.

type Prompt = {
  id: string;
  title: string;
  category: string;
  about: string;
  text: string;
  file: string;
  yours: boolean;
  set_aside: string; // why your saved text is not used ('' when it is, or when there is none)
  mine: string; // that saved text, to mend ('' when none is set aside, or nothing of it can be read)
  original: string; // the original, while yours is in use
  editable: boolean; // changed here, once unlocked
  revision: string; // of the text as it is now: a change says which one it was made from
  edited_on: string; // the page it is changed on, when it has one of its own ('' when not)
  edited_at: string; // that page's address
  instead: string; // what is used instead
};
type Prompts = {
  status: string;
  categories: { id: string; title: string; about: string }[];
  prompts: Prompt[];
};
type Save = ReturnType<typeof useKept<Prompts>>['save'];
const UNHEARD = 'Viventium AI did not answer. Keep typing to try again.';

const kept = (p: Prompt, unlocked: boolean) => {
  if (p.set_aside) return 'The original, for now';
  if (p.yours) return 'Yours';
  return unlocked && !p.editable && !p.edited_on ? 'Always the original' : 'Original';
};

function Text({ p, unlocked, save }: { p: Prompt; unlocked: boolean; save: Save }) {
  const editing = unlocked && p.editable;
  // What was typed last: not saved, it stays in the field with the reason, also when this page is left, reloaded or
  // dropped by a phone, and opened again.
  const own = `prompts:${p.id}`;
  const [typed, setTyped] = useState(() =>
    recallUnsaved<{ text: string; why: string; from: string; seen?: string }>(own)
  );
  const [round, setRound] = useState(0); // (a reset begins the field anew)
  // The words in the field that are not kept yet, from the first key, and the revision they were made from: it stands as
  // long as they do, so a text saved elsewhere meanwhile is not written over unseen.
  const unkept = useRef(typed?.text);
  const from = useRef(typed?.from ?? p.revision);
  // The revision that stood in the open field last, or that these words became: being told of a newer one is not seeing it.
  const seen = useRef(typed?.seen ?? from.current);
  const [open, setOpen] = useState(false);
  const resetting = useRef<{ id: string; from: string } | null>(null);
  useEffect(() => {
    // (the same words: they were kept, and only the answer was lost)
    if ((unkept.current ?? p.text).trim() !== p.text.trim()) return;
    from.current = p.revision;
    if (open) seen.current = p.revision;
  }, [p.revision, round, open]); // eslint-disable-line react-hooks/exhaustive-deps -- never for a text still on its way

  const send = async (change: Record<string, unknown>, becomes: Partial<Prompt>) => {
    const sent = unkept.current;
    const answer = await save(change, (s) => ({
      ...s,
      prompts: s.prompts.map((t) => (t.id === p.id ? { ...t, ...becomes } : t)),
    }));
    // (words typed on after a refusal was on its way were not told of it: they bring their own)
    if (answer.ok || unkept.current === sent)
      from.current = answer.state?.prompts.find((t) => t.id === p.id)?.revision ?? from.current;
    // (a reset refused because of a newer text: its page has said so, and the next press counts)
    if (answer.ok || (change.reset && answer.state)) seen.current = from.current;
    if (answer.ok && resetting.current) resetting.current.from = from.current; // (it waited for these words of this window)
    return answer;
  };
  const mine = (text: string) => ({
    id: p.id,
    text,
    get from() {
      return from.current; // (read as it is sent, so after the answer to the change before it)
    },
  });
  const keep = async (text: string) => {
    if (unkept.current !== text) return { ok: true }; // (typed before the reset, and not on its way yet)
    const answer = await send(
      { keep: mine(text) },
      {
        text,
        yours: true,
        original: p.yours ? p.original : p.text,
        set_aside: '',
        mine: '',
      }
    );
    if (unkept.current !== text) return { ok: true }; // (typed on or reset since: what came after has its own answer)
    const last = {
      text,
      why: answer.ok ? '' : (answer.why ?? UNHEARD),
      from: from.current,
      seen: seen.current,
    };
    setTyped(last);
    if (last.why) keepUnsaved(own, last);
    else {
      unkept.current = undefined;
      letGo(own);
    }
    return { ok: answer.ok || !!answer.why }; // (not heard: the field sends it again)
  };
  const reset = () => {
    // (from the text last seen here, whatever is told while this waits: a newer one is refused once, and shown)
    const change = { id: p.id, from: seen.current };
    resetting.current = change;
    unkept.current = undefined;
    setRound(round + 1);
    setTyped(null);
    letGo(own);
    void send(
      { reset: change },
      { text: p.original || p.text, yours: false, original: '', set_aside: '', mine: '' }
    );
  };
  // (the Mac keeps a text without the empty lines around it: in the field it stays as it was typed)
  const inUse = typed?.text.trim() === p.text.trim();
  useEffect(() => {
    if (inUse) letGo(own);
  }, [inUse, typed, own]);
  const why = inUse ? '' : typed?.why;
  const words = typed && (inUse || why) ? typed.text : p.mine || p.text;

  return (
    <div
      className="vsp-text"
      data-prompt={p.id}
      onChange={(e) => {
        unkept.current = (e.target as HTMLTextAreaElement).value;
      }}
    >
      <div className="vsp-head">
        <span className="vs-h3">{p.title}</span>
        <span className="vsp-kept">
          <span className="vs-hint">{kept(p, unlocked)}</span>
          {editing && (p.yours || p.set_aside || why) && (
            <button
              type="button"
              className="vsx-icon"
              aria-label={`${p.title}: back to the original`}
              onClick={reset}
            >
              <RotateCcw />
              <span className="vs-tip" role="tooltip">
                Back to the original
              </span>
            </button>
          )}
        </span>
      </div>
      <p className="vs-sub">{p.about}</p>
      {p.edited_on && (
        <p className="vs-hint" data-edited-on={p.edited_at}>
          Changed on <To page={p.edited_at.replace('/settings/', '')}>{p.edited_on}</To>; shown here
          as it is now.
        </p>
      )}
      {p.set_aside && (
        <p className="vsp-aside" role="status" data-set-aside="true">
          <strong>Your saved text is not used.</strong>
          <span>{p.set_aside}</span>
          <span>{p.instead}</span>
        </p>
      )}
      {(editing || p.text) && (
        <Open
          title={editing ? `Change ${p.mine ? 'your' : 'the'} text` : 'The text in use'}
          onOpen={setOpen}
        >
          {editing ? (
            <Field key={round} label={p.title} value={words} onSave={keep} whole />
          ) : (
            <pre className="vsx-pre">{p.text}</pre>
          )}
        </Open>
      )}
      {why && (
        <p className="vsp-aside" role="alert">
          <strong>Not saved.</strong>
          <span>{why}</span>
        </p>
      )}
    </div>
  );
}

export default function PromptsPage() {
  const { state, save, notice, saved } = useKept<Prompts>('prompts');
  const [unlocked, setUnlocked] = useState(false);

  return (
    <Sheet
      title="Prompts"
      lede="Every text Viventium AI is given, and the one in use for each: the original, or yours."
      note={state?.status}
      notice={notice}
      saved={saved}
    >
      {state && (
        <button
          type="button"
          className="vsx-live vsp-lock"
          onClick={() => setUnlocked((was) => !was)}
        >
          {unlocked ? <LockOpen /> : <Lock />}
          {unlocked ? 'Lock' : 'Unlock'}
        </button>
      )}
      {state?.categories.map((category) => {
        const texts = state.prompts.filter((p) => p.category === category.id);
        if (!texts.length) return null;
        return (
          <Pane key={category.id} title={category.title}>
            <p className="vs-hint vsp-cat">{category.about}</p>
            <div className="vsp-texts">
              {texts.map((p) => (
                <Text key={p.id} p={p} unlocked={unlocked} save={save} />
              ))}
            </div>
          </Pane>
        );
      })}
    </Sheet>
  );
}
