'use client';

// Same scene in SVG when WebGL is unavailable. Reduced motion keeps each recorded light, without moving sparks.
import { useCallback, useMemo } from 'react';
import { COLORS, PULSE, type Region, type Signal } from './brain';
import { controls, lattice } from './mesh';

const W = 900;
const H = 760;
// Drawn as the 3D camera sees it (from z 10.6, its eye at 0.6, a 38° view), so every region and name stands where it
// does in 3D: depth sets how far out and how big. Drawn smaller when the cortices reach further out (more cards).
const EYE = 10.6;
const FOCAL = H / 2 / Math.tan((19 * Math.PI) / 180);
type Spot = { x: number; y: number; r: number };
function view(regions: Region[]): (r: Pick<Region, 'at' | 'size'>) => Spot {
  const out = Math.max(0.3, ...regions.map((r) => Math.abs(r.at[0]) / (EYE - r.at[2])));
  const f = Math.min(FOCAL, (W / 2 - 70) / out);
  return (r) => {
    const d = EYE - r.at[2];
    return {
      x: W / 2 + (r.at[0] / d) * f,
      y: H / 2 - ((r.at[1] - 0.6) / d + 0.05 / EYE) * f,
      r: (r.size / d) * f,
    };
  };
}

export default function Flat({
  regions,
  wires,
  selection,
  lit,
  sparks,
  hovered,
  picked,
  still,
}: {
  regions: Region[];
  wires: [string, string][];
  selection: Signal | null;
  lit: Record<string, { state: string; n: number }>; // region id -> how it last lit, and how many times
  sparks: { id: string; from: string; to: string; color: string }[];
  hovered: string | null; // (what a pointer is on: the page finds it, as in 3D)
  picked: string | null;
  still: boolean;
}) {
  const byId = useMemo(() => new Map(regions.map((r) => [r.id, r])), [regions]);
  const target = selection && byId.get(selection.to);
  const spot = useMemo(() => view(regions), [regions]);
  const xy = useCallback(
    (at: Region['at']) => {
      const p = spot({ at, size: 0 });
      return p.x.toFixed(1) + ' ' + p.y.toFixed(1);
    },
    [spot]
  );
  const path = (a: Region, b: Region) => {
    const [c, d] = controls(a.at, b.at);
    return 'M' + xy(a.at) + 'C' + xy(c) + ' ' + xy(d) + ' ' + xy(b.at);
  };
  // Group the lightweight lattice by depth so a flight updates only a handful of SVG elements.
  const fabric = useMemo(() => {
    const groups: string[][] = [[], [], [], []];
    lattice((a, b, w) => {
      groups[(a[0] < 0 ? 0 : 2) + (w < 0.22 ? 0 : 1)].push('M' + xy(a) + 'L' + xy(b));
    }, false);
    return groups.map((group) => group.join(''));
  }, [xy]);
  return (
    <svg
      className="vlx-flat"
      data-still={still}
      viewBox={`0 0 ${W} ${H}`}
      role="img"
      aria-label="Viventium AI's brain, region by region"
    >
      {fabric.map((d, i) => (
        <path
          key={i}
          d={d}
          fill="none"
          stroke={i < 2 ? '#a5a4ff' : '#84d8ff'}
          opacity={i % 2 ? 0.42 : 0.18}
        />
      ))}
      {wires.map(([a, b]) => {
        const p = byId.get(a);
        const q = byId.get(b);
        return p && q ? (
          <path
            key={`${a}>${b}`}
            d={path(p, q)}
            className="vlx-flat-wire"
            data-dim={!(p.runs && q.runs)}
          />
        ) : null;
      })}
      {selection && target && (
        <g fill="none" stroke={selection.color} data-target={target.id}>
          {selection.from.map((id) => {
            const origin = byId.get(id);
            if (!origin) return null;
            const d = path(origin, target);
            return (
              <g key={id} data-from={id}>
                <path d={d} strokeWidth={8} opacity={0.12} />
                <path d={d} strokeWidth={2} opacity={0.86} />
              </g>
            );
          })}
          <circle
            cx={spot(target).x}
            cy={spot(target).y}
            r={spot(target).r * 1.33}
            strokeWidth={1.6}
          />
        </g>
      )}
      {!still &&
        sparks.map((s) => {
          const p = byId.get(s.from);
          const q = byId.get(s.to);
          return p && q ? (
            <circle key={s.id} r={4} fill={s.color} className="vlx-flat-spark">
              <animateMotion dur={PULSE + 's'} fill="freeze" path={path(p, q)} />
              <animate
                attributeName="opacity"
                values="1;1;0"
                keyTimes="0;0.7;1"
                dur="0.75s"
                fill="freeze"
              />
            </circle>
          ) : null;
        })}
      {regions.map((r) => (
        <g
          key={r.id}
          className="vlx-flat-node"
          data-lit={Boolean(lit[r.id])}
          data-runs={r.runs}
          data-hover={hovered === r.id || picked === r.id}
        >
          <circle cx={spot(r).x} cy={spot(r).y} r={spot(r).r} fill={r.color} />
          {lit[r.id] && (
            <circle
              key={lit[r.id].n}
              className="vlx-flat-glow"
              cx={spot(r).x}
              cy={spot(r).y}
              r={spot(r).r + 6}
              fill={lit[r.id].state === 'error' ? COLORS.error : r.color}
              style={{ color: lit[r.id].state === 'error' ? COLORS.error : r.color }}
            />
          )}
        </g>
      ))}
    </svg>
  );
}

export function flatPlace(
  regions: Region[],
  width: number,
  height: number
): Record<string, { label: [number, number]; ball: [number, number, number] }> {
  // Where each region's name shows (under its circle), in the box the SVG fills (it keeps its aspect: centered),
  // and where its circle is (centre, radius: the page test checks that no name covers another's).
  const k = Math.min(width / W, height / H);
  const ox = (width - W * k) / 2;
  const oy = (height - H * k) / 2;
  const spot = view(regions);
  return Object.fromEntries(
    regions.map((r) => {
      const { x, y, r: size } = spot(r);
      const ball: [number, number, number] = [
        Math.round(ox + x * k),
        Math.round(oy + y * k),
        Math.round(size * k),
      ];
      return [r.id, { label: [ox + x * k, oy + (y + size + 2) * k], ball }];
    })
  );
}
