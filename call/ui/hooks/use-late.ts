import { useEffect, useState } from 'react';

/** Whether `on` has lasted that long: a wait nobody notices is not shown. */
export function useLate(on: boolean, ms: number): boolean {
  const [late, setLate] = useState(false);
  useEffect(() => {
    if (!on) return;
    const timer = window.setTimeout(() => setLate(true), ms);
    return () => {
      window.clearTimeout(timer);
      setLate(false);
    };
  }, [on, ms]);
  return on && late;
}
