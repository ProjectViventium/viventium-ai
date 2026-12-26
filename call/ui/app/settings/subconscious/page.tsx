'use client';

import { useEffect, useState } from 'react';
import { BrainCircuit, Plus } from 'lucide-react';
import { CortexCard, ago, runsNow } from '../components/cortex';
import { Pane, Segmented, Switch } from '../components/glass';
import { Open, Prompt, Sheet, Thinking, Who, allWorkers, onThisMac } from '../components/mind';
import { To, useOnPhone } from '../components/on-phone';
import { program } from '../lib/api';
import { type Cortex, type Subconscious, useKept } from '../lib/kept';
import { useSettings } from '../lib/use-settings';

// The Subconscious: what Viventium thinks about on its own, beside the conversation. A second copy of the
// Worker manager reads the cards after every turn and decides which cortices run; each cortex is two prompts.

// How the cortices are shown: each one a row (the overview), or every card open (the details). This viewer's choice,
// kept in this browser only; the page works the same without it.
type View = 'overview' | 'details';
const VIEW = 'viventium.cortices.view';
const views: { id: View; name: string }[] = [
  { id: 'overview', name: 'Overview' },
  { id: 'details', name: 'Details' },
];

export default function SubconsciousPage() {
  const phone = useOnPhone();
  const { settings } = useSettings(!!phone, phone?.offline, phone?.covered);
  const { state, save, notice, saved } = useKept<Subconscious>('subconscious');
  const ready = settings && state;
  const [view, setView] = useState<View>('overview');
  const [opened, setOpened] = useState<Set<string>>(new Set());
  useEffect(() => {
    try {
      if (localStorage.getItem(VIEW) === 'details') setView('details');
    } catch {
      /* (no storage here: the overview) */
    }
  }, []);
  const show = (next: View) => {
    setView(next);
    setOpened(new Set());
    try {
      localStorage.setItem(VIEW, next);
    } catch {
      /* (kept for this visit only) */
    }
  };
  const isOpen = (id: string) => view === 'details' || opened.has(id);
  const toggle = (id: string) => {
    if (view === 'details') {
      // (closing one card in the details: the rest stay open, as an overview with those opened)
      setView('overview');
      setOpened(new Set(state?.cortices.map((c) => c.id).filter((x) => x !== id)));
      return;
    }
    setOpened((now) => {
      const next = new Set(now);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const card = (id: string, fields: Partial<Cortex>) =>
    save({ card: { id, ...fields } }, (s) => ({
      ...s,
      cortices: s.cortices.map((c) => (c.id === id ? { ...c, ...fields } : c)),
    }));
  const add = async () => {
    const answer = await save({ add: true });
    if (!answer.added) return;
    setOpened((now) => new Set(now).add(String(answer.added)));
    requestAnimationFrame(() => {
      const name = document.querySelector<HTMLInputElement>(
        `[data-id="${answer.added}"] .vsx-name`
      );
      name?.scrollIntoView({ block: 'center', behavior: 'smooth' });
      name?.focus({ preventScroll: true });
    });
  };

  const co = state?.coordinator;
  // (one line a program, as on the cards: it runs the model that program's Workers run)
  const managers = settings ? allWorkers(settings).filter((o) => !o.needs) : [];
  const follows = co?.runs_on === 'manager';
  const managing = settings?.choices.manager.id ?? '';
  const followed = settings?.parts.manager.options.find((o) => o.id === managing);
  const runsOn = follows && settings ? program(settings, managing) : (co?.runs_on ?? '');
  const manager = managers.find((o) => o.id === runsOn);
  const coordinator = (fields: Partial<Subconscious['coordinator']>) =>
    save({ coordinator: fields }, (s) => ({ ...s, coordinator: { ...s.coordinator, ...fields } }));

  return (
    <Sheet
      wide
      title="Subconscious"
      lede="What Viventium AI thinks about on its own, beside your conversation. It never delays an answer, and it never touches the work you asked for."
      note={
        state
          ? state.status +
            (state.running && state.last_round ? ` Last round: ${ago(state.last_round.at)}.` : '')
          : undefined
      }
      notice={notice}
      saved={saved}
    >
      {ready && co && (
        <>
          <Pane
            title="Coordinator"
            aside={
              <Switch label="Subconscious" on={co.on} onChange={(on) => coordinator({ on })} />
            }
          >
            <div className="vsx-two">
              <div className="vsx-words">
                <p>
                  After every answer, the coordinator reads the “When” of each card below and picks
                  the ones that fit.
                </p>
                <p>A card with an empty “When” runs every time.</p>
              </div>
              <div className="vsx-sets">
                <Who
                  name="The coordinator"
                  aside={
                    [
                      follows &&
                        followed?.model === manager?.model &&
                        'the same as the Worker manager',
                      co.place &&
                        `runs now: ${runsNow(co.place, co.effort, settings.effort_names)}`,
                      co.place?.note?.replace(/\.$/, '') ||
                        (co.place?.kind === 'mac' &&
                          manager &&
                          manager.where !== 'mac' &&
                          'on Local it thinks on this Mac'),
                    ]
                      .filter(Boolean)
                      .join('; ') || undefined
                  }
                  value={runsOn}
                  options={managers}
                  onChange={(runs_on) => coordinator({ runs_on })}
                />
                <Thinking
                  name="the coordinator"
                  option={
                    co.place?.kind === 'mac' ? onThisMac(manager, state.mac_efforts) : manager
                  }
                  value={co.effort}
                  names={settings.effort_names}
                  onChange={(effort) => coordinator({ effort })}
                />
                <span className="vsx-set">
                  <span className="vsx-lab">Linked cortices wait for each other, at most</span>
                  <Segmented
                    label="Linked cortices wait for each other, at most"
                    size="sm"
                    value={String(co.wait)}
                    options={state.waits.map((m) => ({
                      id: String(m),
                      name: m === 1 ? '1 minute' : `${m} minutes`,
                    }))}
                    onChange={(m) => coordinator({ wait: Number(m) })}
                  />
                </span>
              </div>
            </div>
            <Open title="What the coordinator reads">
              <pre className="vsx-pre" data-merged="true">
                {state.merged}
                {state.always.length > 0 && `\n\n(Started every time: ${state.always.join(', ')}.)`}
              </pre>
            </Open>
          </Pane>

          <Pane
            title="Cortices"
            aside={
              <span className="vsx-aside">
                <span className="vs-hint">{state.cortices.filter((c) => c.on).length} on</span>
                <Segmented
                  label="Show the cortices"
                  size="sm"
                  value={view}
                  options={views}
                  onChange={show}
                />
                <To page="subconscious/live" className="vsx-live">
                  <BrainCircuit />
                  View live
                </To>
              </span>
            }
          >
            {state.groups.map((group) => (
              <div key={group.id} className="vs-grp vsx-grp">
                <div className="vs-grp-head">
                  <span className="vs-grp-name">{group.name}</span>
                  <span className="vsx-say">{group.say}</span>
                  <span className="vs-grp-line" aria-hidden="true" />
                </div>
                <div className="vsx-cards" data-view={view}>
                  {state.cortices
                    .filter((c) => c.group === group.id)
                    .map((c) => (
                      <CortexCard
                        key={c.id}
                        cortex={c}
                        settings={settings}
                        helpers={state.helpers}
                        macEfforts={state.mac_efforts}
                        open={isOpen(c.id)}
                        onToggle={() => toggle(c.id)}
                        change={(fields) => card(c.id, fields)}
                        remove={() =>
                          save({ remove: c.id }, (s) => ({
                            ...s,
                            cortices: s.cortices.filter((x) => x.id !== c.id),
                          }))
                        }
                      />
                    ))}
                </div>
              </div>
            ))}
            <button type="button" className="vsx-add" onClick={add}>
              <Plus />
              Add a cortex
            </button>
          </Pane>

          <Pane title="How a thought reaches you">
            <div className="vsx-two">
              <div className="vsx-words">
                <p>
                  A cortex never speaks to you. What it finds reaches Viventium AI as a thought of
                  its own. Viventium AI then tells you, in its own words, or keeps it in mind and
                  says nothing.
                </p>
                <p>
                  The thoughts of linked cortices arrive together. If you speak first, your words
                  come first, and the answer has those thoughts in mind.
                </p>
              </div>
              <div className="vsx-box">
                <span className="vsx-box-name">What Viventium AI is told</span>
                <Prompt
                  label="What Viventium AI is told"
                  field="surfacing"
                  whole
                  value={state.surfacing}
                  onSave={(surfacing) => save({ surfacing }, (s) => ({ ...s, surfacing }))}
                />
              </div>
            </div>
            <Open title="What every cortex is told first">
              <div className="vsx-box vsx-opened">
                <Prompt
                  label="What every cortex is told first"
                  field="every_cortex"
                  whole
                  value={state.every_cortex}
                  onSave={(every_cortex) => save({ every_cortex }, (s) => ({ ...s, every_cortex }))}
                />
              </div>
            </Open>
          </Pane>
        </>
      )}
    </Sheet>
  );
}
