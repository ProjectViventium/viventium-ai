'use client';

import { useEffect } from 'react';
import { keepHere, recallHere } from '../lib/last';

// What the phone kept can lack a part that an updated Mac's page draws. It is let go, and the page is drawn again from
// what the Mac answers. Without anything kept the fault is not that, and it is said.
let letGo = false;
export default function Fault({ reset }: { error: Error; reset: () => void }) {
  const old = !letGo && !!recallHere();
  useEffect(() => {
    if (!old) return;
    letGo = true; // (once: a fault that comes again is not the kept view's)
    keepHere(null);
    reset();
  }, [old, reset]);
  if (old) return null;
  return (
    <main className="vs-col vs-access" role="alert">
      <h2>Settings could not be shown</h2>
      <button type="button" className="vs-act" onClick={reset}>
        Try again
      </button>
    </main>
  );
}
