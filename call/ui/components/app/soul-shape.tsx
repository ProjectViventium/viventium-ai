import { memo } from 'react';
import type { SoulBody } from '@/lib/soul-choice';
import { catalog } from '@/lib/soul/bodies/catalog.js';

// A silhouette for each choice. Only the large preview needs a graphics context.
export const SoulShape = memo(function SoulShape({
  body,
  poster = false,
}: {
  body: SoulBody;
  poster?: boolean;
}) {
  const entry: { path?: string; name: string } = catalog[body];
  return (
    <svg
      viewBox="-24 -24 48 48"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.3"
      strokeLinecap="round"
      aria-hidden
    >
      {entry.path && <path d={entry.path} strokeLinejoin="round" />}
      {body === 'field' &&
        Array.from({ length: poster ? 24 : 8 }, (_, n) => (
          <ellipse
            key={n}
            rx="19"
            ry={poster ? 1 + ((n * 7) % 19) : 11}
            transform={'rotate(' + n * (poster ? 137.5 : 22.5) + ')'}
            strokeWidth={poster ? 0.46 : undefined}
            opacity={poster ? 0.45 + (n % 4) * 0.16 : undefined}
            strokeDasharray={poster ? '0.06 1.1' : '0.6 2.7'}
          />
        ))}
      {body === 'filament' &&
        Array.from({ length: 4 }, (_, n) => (
          <g key={n} transform={'translate(' + (n * 3 - 4.5) + ' 0)'} strokeWidth=".85">
            <path d="M0 -19C-19 -1 19 1 0 19M0 -19C19 -1 -19 1 0 19" />
            {n === 2 && <circle cx="-5.4" cy="-10" r="1.6" fill="currentColor" />}
          </g>
        ))}
      {body === 'dot' && (
        <>
          <circle r="15" strokeWidth=".8" opacity=".4" />
          <circle r="10" fill="currentColor" />
          <path d="M-5 -3q1-3 5-3" stroke="var(--select-ink)" opacity=".8" />
        </>
      )}
      {body === 'face' && (
        <>
          <rect x="-17" y="-14" width="34" height="28" rx="13" />
          <path d="M-6 -4v5m12-5v5" strokeWidth="3.5" />
          <path d="M-4 6Q0 9 4 6" />
        </>
      )}
      {body === 'brain' && (
        <g>
          <path d="M-16 8C-22 6-19-2-15-6C-11-13-7-12-3-15C4-17 13-13 17-7C22 0 18 3 13 3C10 8 3 9-3 6C-8 4-12 7-16 8Z" />
          <path d="M-15 8C-14 15-7 15-3 9L-2 7M-12 11L-6 8M-3 11L-4 16L-1 17L3 8M-11 2C-9-4-2-2 2-5C7-8 11-6 14-4M-5-3Q-1-11 6-10M-5-3Q2 1 6 0Q10-1 13 3" />
          <path d="M-13-1L-10-6L-4-9" strokeDasharray="0.5 2.5" />
          <circle cx="-5" cy="-3" r="1.5" fill="currentColor" stroke="none" />
          <circle cx="6" cy="0" r="1.4" fill="currentColor" stroke="none" />
        </g>
      )}
      {body === 'tree' && (
        <>
          <path d="M-9 18Q0 16 0 7V-15M9 18Q0 16 0 7M0 1L-11-11M0 5L13-10M0-6L7-14M-6-6l-1-8M6-2l9-1M0 8l-13-9" />
          <path
            d="M-18 1Q-21-8-13-11Q-10-18-1-18Q8-20 12-13Q20-10 18 0Q14 7 7 6M-17 3l6 3"
            strokeDasharray=".5 3"
            strokeWidth="2.6"
          />
        </>
      )}
    </svg>
  );
});
