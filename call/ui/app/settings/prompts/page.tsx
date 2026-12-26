'use client';

import { useEffect, useState } from 'react';
import { Pane } from '../components/glass';
import { Open, Sheet } from '../components/mind';
import { To, useOnPhone } from '../components/on-phone';
import { askPage } from '../lib/api';
import { recall, remember } from '../lib/last';
import './prompts.css';

// Prompts: every text Viventium is given that the prompt ledger keeps as a file (brain/prompts/ledger.json), by
// category, with the one in force for each: as shipped, or your own saved text. When a saved text of yours cannot be
// used (unreadable, not UTF-8, or one that would break what is given), its own place says why and that the shipped
// text is used instead (settings/prompts.py, from the ledger's own entries()). A text changed on a page of its own
// (Scheduling, Subconscious) is shown as that page keeps it, and names the page. Shown here, not changed here.

type Prompt = {
  id: string;
  title: string;
  category: string;
  about: string;
  text: string;
  file: string;
  yours: boolean;
  set_aside: string; // why your saved text is not used ('' when it is, or when there is none)
  edited_on: string; // the page it is changed on, when it has one of its own ('' when not)
  edited_at: string; // that page's address
  instead: string; // what is used instead
};
type Prompts = {
  status: string;
  categories: { id: string; title: string; about: string }[];
  prompts: Prompt[];
};

const kept = (p: Prompt) =>
  p.set_aside ? 'The original, for now' : p.yours ? 'Yours' : 'Original';

export default function PromptsPage() {
  const here = useOnPhone();
  const phone = !!here;
  const rests = !!here && (here.offline || here.covered); // (its Mac does not answer, or another page is over it)
  const [state, setState] = useState<Prompts | null>(() => recall<Prompts>('prompts')); // (at once)
  const [notice, setNotice] = useState('');

  useEffect(() => {
    if (rests) return;
    let open = true;
    const look = async () => {
      if (document.hidden) return;
      try {
        const reply = await askPage('prompts', phone);
        if (!reply.ok) throw new Error();
        const fresh = (await reply.json()) as Prompts;
        if (open) {
          setState(remember('prompts', fresh));
          setNotice('');
        }
      } catch {
        if (open) setNotice('It could not be read. Is Viventium AI running?');
      }
    };
    look();
    const again = setInterval(look, 15000);
    document.addEventListener('visibilitychange', look); // (seen again: at once)
    return () => {
      open = false;
      clearInterval(again);
      document.removeEventListener('visibilitychange', look);
    };
  }, [phone, rests]);

  return (
    <Sheet
      title="Prompts"
      lede="Every text Viventium AI is given, and the one in use for each: the original, or yours."
      note={state?.status}
      notice={notice}
      saved={0}
    >
      {state?.categories.map((category) => {
        const texts = state.prompts.filter((p) => p.category === category.id);
        if (!texts.length) return null;
        return (
          <Pane key={category.id} title={category.title}>
            <p className="vs-hint vsp-cat">{category.about}</p>
            <div className="vsp-texts">
              {texts.map((p) => (
                <div key={p.id} className="vsp-text" data-prompt={p.id}>
                  <div className="vsp-head">
                    <span className="vs-h3">{p.title}</span>
                    <span className="vs-hint">{kept(p)}</span>
                  </div>
                  <p className="vs-sub">{p.about}</p>
                  {p.edited_on && (
                    <p className="vs-hint" data-edited-on={p.edited_at}>
                      Changed on <To page={p.edited_at.replace('/settings/', '')}>{p.edited_on}</To>
                      ; shown here as it is now.
                    </p>
                  )}
                  {p.set_aside && (
                    <p className="vsp-aside" role="status" data-set-aside="true">
                      <strong>Your saved text is not used.</strong>
                      <span>{p.set_aside}</span>
                      <span>{p.instead}</span>
                    </p>
                  )}
                  {p.text && (
                    <Open title="The text in use">
                      <pre className="vsx-pre">{p.text}</pre>
                    </Open>
                  )}
                </div>
              ))}
            </div>
          </Pane>
        );
      })}
    </Sheet>
  );
}
