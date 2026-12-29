import { useEffect, useState } from 'react';

type Words = typeof import('./word-menu');

export function useWordMenu() {
  const [words, setWords] = useState<Words>();
  useEffect(() => {
    let frame = requestAnimationFrame(() => {
      frame = requestAnimationFrame(() => {
        void import('./word-menu').then(setWords).catch(() => {});
      });
    });
    return () => cancelAnimationFrame(frame);
  }, []);
  return words;
}
