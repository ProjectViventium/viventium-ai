'use client';

import { useState } from 'react';
import { type Install, save as post } from '../lib/api';

// (settings/install.py status: "cannot", why this Mac cannot run it, said in the row before any press)
type Item = Install & { cannot?: string };

// Something this Mac does not have yet (a photo, video or language model; a provider's own tool): one click gets
// it. While it comes, a thin line, a percent and a few plain words; if it stops, why, and "Try again". The work
// itself is a quiet helper on this Mac (settings/install.py), so it goes on if this page is closed.
// ask: what the press is for, when getting it is only the first half of it (a sign-in); onAsk hears the press.
export function Install({
  item,
  quiet = true,
  ask,
  onAsk,
}: {
  item?: Item | null;
  quiet?: boolean;
  ask?: string;
  onAsk?: () => void;
}) {
  const [asked, setAsked] = useState(false);
  const [why, setWhy] = useState('');
  if (!item) return null;
  const start = async (e: React.MouseEvent) => {
    e.stopPropagation();
    setAsked(true);
    setWhy('');
    const saved = await post({ install: item.id });
    if (!saved.ok) {
      setAsked(false);
      setWhy(saved.why || 'That could not be started.');
    } else onAsk?.();
    window.dispatchEvent(new Event('vs-look')); // the page looks again now, and keeps looking while it installs
  };
  const starting = asked && item.state !== 'running' && item.state !== 'failed' && !why;
  if (item.state === 'running' || starting) {
    const percent = starting ? 0 : item.percent;
    return (
      <span
        className="vs-install"
        data-state="running"
        role="progressbar"
        aria-label={`Installing ${item.name}`}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={percent}
        onClick={(e) => e.stopPropagation()}
      >
        <span className="vs-install-words">
          <span>{starting ? 'Starting' : item.words}</span>
          <b>{percent}%</b>
        </span>
        <span className="vs-install-line">
          <i style={{ width: `${Math.max(2, percent)}%` }} />
        </span>
      </span>
    );
  }
  // this Mac cannot run it: its row says so in the same words a press would get, and offers nothing to press
  if (item.cannot)
    return (
      <span className="vs-install" data-state="cannot">
        <span className="vs-install-why">{item.cannot}</span>
      </span>
    );
  const failed = why || (item.state === 'failed' ? item.error : '');
  return (
    <span className="vs-install" data-state={failed ? 'failed' : 'idle'}>
      {failed && <span className="vs-install-why">{failed}</span>}
      <button
        type="button"
        className="vs-act"
        data-quiet={quiet}
        aria-label={ask ? `${ask}, ${item.name} is installed first` : `Install ${item.name}`}
        onClick={start}
      >
        {failed
          ? 'Try again'
          : ask || (item.size_gb ? `Install · ${item.size_gb} GB` : `Install ${item.name}`)}
      </button>
    </span>
  );
}
