'use client';

import { useState } from 'react';
import { X } from 'lucide-react';
import { type Account, type Change, save as post } from '../lib/api';

const CREDIT = 'https://openrouter.ai/settings/credits';

// A key nobody pastes (OpenRouter, core/openrouter.py): one press opens its own page in the browser. Approved there, the
// key is kept on this Mac and the row it was pressed in (row) is chosen.
export function Connect({ account, row }: { account: Account; row?: string }) {
  const [asked, setAsked] = useState(false);
  const [why, setWhy] = useState('');
  const { url, failed } = account.key.browser ?? {};
  if (account.companion) return <span className="vs-hint">Set up on Mac</span>;
  const press = async (e: React.MouseEvent, change: Change) => {
    e.stopPropagation();
    setAsked(true);
    setWhy('');
    const saved = await post(change);
    setAsked(false);
    if (!saved.ok) setWhy(saved.why || 'That could not be started.');
    window.dispatchEvent(new Event('vs-look')); // (the page looks again now, and often while it waits)
  };
  if (url)
    return (
      <span className="vs-co-acts">
        <a
          className="vs-act"
          href={url}
          target="_blank"
          rel="noreferrer"
          onClick={(e) => e.stopPropagation()}
        >
          Finish in your browser
        </a>
        <button
          type="button"
          className="vs-x"
          aria-label="Cancel this sign-in"
          title="Cancel"
          onClick={(e) => press(e, { sign_in_cancel: account.id })}
        >
          <X />
        </button>
      </span>
    );
  const again = why || failed;
  return (
    <button
      type="button"
      className="vs-act"
      disabled={asked}
      title={why || (failed ? 'That did not work.' : undefined)}
      aria-label={again ? `Connect ${account.name} again` : undefined}
      onClick={(e) => press(e, { sign_in: account.id, ...(row && { sign_in_for: row }) })}
    >
      {again ? 'Try again' : `Connect ${account.name}`}
    </button>
  );
}

export const outOfCredit = (account?: Account) =>
  !!account?.key.browser && account.key.on && account.key.state === 'limited';

// Bought there by the person, never here.
export function AddCredit() {
  return (
    <a
      className="vs-missing"
      data-link="true"
      href={CREDIT}
      target="_blank"
      rel="noreferrer"
      onClick={(e) => e.stopPropagation()}
    >
      Add credit
    </a>
  );
}
