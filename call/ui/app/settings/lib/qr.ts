// A QR code for a short text (this Mac's phone address with its pairing code), as the dark modules of a square grid.
// Byte mode, error correction M (a code shown on a screen, read by a phone's camera), versions 1 to 10. Written here
// rather than added as a package: the page needs this one small thing, loaded only when the Phone panel asks for it.
// The steps are ISO/IEC 18004's; the tests decode what the page draws with a reader of their own.

// Per version: [error-correction codewords per block, [blocks, data codewords] per group]
const BLOCKS: [number, [number, number][]][] = [
  [10, [[1, 16]]],
  [16, [[1, 28]]],
  [26, [[1, 44]]],
  [18, [[2, 32]]],
  [24, [[2, 43]]],
  [16, [[4, 27]]],
  [18, [[4, 31]]],
  [
    22,
    [
      [2, 38],
      [2, 39],
    ],
  ],
  [
    22,
    [
      [3, 36],
      [2, 37],
    ],
  ],
  [
    26,
    [
      [4, 43],
      [1, 44],
    ],
  ],
];
const ALIGN = [
  [],
  [6, 18],
  [6, 22],
  [6, 26],
  [6, 30],
  [6, 34],
  [6, 22, 38],
  [6, 24, 42],
  [6, 26, 46],
  [6, 28, 50],
];

// GF(256), x^8 + x^4 + x^3 + x^2 + 1
const EXP = new Uint8Array(512);
const LOG = new Uint8Array(256);
for (let i = 0, x = 1; i < 255; i++, x = x & 0x80 ? ((x << 1) ^ 0x11d) & 0xff : x << 1) {
  EXP[i] = x;
  LOG[x] = i;
}
for (let i = 255; i < 512; i++) EXP[i] = EXP[i - 255];
const mul = (a: number, b: number) => (a && b ? EXP[LOG[a] + LOG[b]] : 0);

function remainder(data: number[], degree: number): number[] {
  let gen = [1]; // (x - a^0)(x - a^1)...(x - a^(degree-1)), highest power first
  for (let i = 0; i < degree; i++) {
    const next = new Array(gen.length + 1).fill(0);
    gen.forEach((c, j) => {
      next[j] ^= c;
      next[j + 1] ^= mul(c, EXP[i]);
    });
    gen = next;
  }
  const rest = new Array(degree).fill(0);
  for (const byte of data) {
    const factor = byte ^ rest.shift()!;
    rest.push(0);
    for (let j = 0; j < degree; j++) rest[j] ^= mul(gen[j + 1], factor);
  }
  return rest;
}

const MASKS: ((r: number, c: number) => boolean)[] = [
  (r, c) => (r + c) % 2 === 0,
  (r) => r % 2 === 0,
  (_, c) => c % 3 === 0,
  (r, c) => (r + c) % 3 === 0,
  (r, c) => (Math.floor(r / 2) + Math.floor(c / 3)) % 2 === 0,
  (r, c) => ((r * c) % 2) + ((r * c) % 3) === 0,
  (r, c) => (((r * c) % 2) + ((r * c) % 3)) % 2 === 0,
  (r, c) => (((r + c) % 2) + ((r * c) % 3)) % 2 === 0,
];

function penalty(m: boolean[][]): number {
  const n = m.length;
  let score = 0;
  const line = (get: (i: number) => boolean) => {
    let run = 1;
    for (let i = 1; i <= n; i++) {
      if (i < n && get(i) === get(i - 1)) run++;
      else {
        if (run >= 5) score += run - 2;
        run = 1;
      }
    }
    const bits = Array.from({ length: n }, (_, i) => get(i));
    const finder = [true, false, true, true, true, false, true];
    for (let i = 0; i + 7 <= n; i++) {
      if (!finder.every((b, k) => bits[i + k] === b)) continue;
      const before = i >= 4 && bits.slice(i - 4, i).every((b) => !b);
      const after = i + 11 <= n && bits.slice(i + 7, i + 11).every((b) => !b);
      if (before || after) score += 40;
    }
  };
  for (let r = 0; r < n; r++) line((c) => m[r][c]);
  for (let c = 0; c < n; c++) line((r) => m[r][c]);
  for (let r = 0; r + 1 < n; r++)
    for (let c = 0; c + 1 < n; c++)
      if (m[r][c] === m[r][c + 1] && m[r][c] === m[r + 1][c] && m[r][c] === m[r + 1][c + 1])
        score += 3;
  const dark = m.flat().filter(Boolean).length;
  score += (Math.ceil(Math.abs(dark * 20 - n * n * 10) / (n * n)) - 1) * 10;
  return score;
}

// The grid for a text: true is a dark module. Null when the text is too long for version 10.
export function qr(text: string): boolean[][] | null {
  const bytes = Array.from(new TextEncoder().encode(text));
  const v = BLOCKS.findIndex(
    ([, groups], i) =>
      4 + (i + 1 < 10 ? 8 : 16) + 8 * bytes.length <= 8 * groups.reduce((s, [b, d]) => s + b * d, 0)
  );
  if (v < 0) return null;
  const version = v + 1;
  const [ecLen, groups] = BLOCKS[v];
  const capacity = groups.reduce((s, [b, d]) => s + b * d, 0);

  // The data: mode (byte), its length, the bytes, a terminator, then the pad bytes
  const bits: number[] = [];
  const put = (value: number, length: number) => {
    for (let i = length - 1; i >= 0; i--) bits.push((value >>> i) & 1);
  };
  put(0b0100, 4);
  put(bytes.length, version < 10 ? 8 : 16);
  bytes.forEach((b) => put(b, 8));
  put(0, Math.min(4, capacity * 8 - bits.length));
  while (bits.length % 8) bits.push(0);
  const data: number[] = [];
  for (let i = 0; i < bits.length; i += 8) data.push(parseInt(bits.slice(i, i + 8).join(''), 2));
  for (let pad = 0xec; data.length < capacity; pad ^= 0xec ^ 0x11) data.push(pad);

  // Split into blocks, each with its error correction, then interleaved
  const blocks: number[][] = [];
  let at = 0;
  for (const [count, size] of groups)
    for (let i = 0; i < count; i++) blocks.push(data.slice(at, (at += size)));
  const checks = blocks.map((b) => remainder(b, ecLen));
  const words: number[] = [];
  for (let i = 0; i < Math.max(...blocks.map((b) => b.length)); i++)
    blocks.forEach((b) => i < b.length && words.push(b[i]));
  for (let i = 0; i < ecLen; i++) checks.forEach((c) => words.push(c[i]));

  // The fixed patterns
  const n = 17 + 4 * version;
  const grid: boolean[][] = Array.from({ length: n }, () => new Array(n).fill(false));
  const fixed: boolean[][] = Array.from({ length: n }, () => new Array(n).fill(false));
  const set = (r: number, c: number, dark: boolean) => {
    grid[r][c] = dark;
    fixed[r][c] = true;
  };
  for (const [r0, c0] of [
    [0, 0],
    [0, n - 7],
    [n - 7, 0],
  ])
    for (let r = -1; r <= 7; r++)
      for (let c = -1; c <= 7; c++) {
        const [y, x] = [r0 + r, c0 + c];
        if (y < 0 || x < 0 || y >= n || x >= n) continue;
        const ring = Math.max(Math.abs(r - 3), Math.abs(c - 3));
        set(y, x, ring !== 2 && ring !== 4);
      }
  for (let i = 8; i < n - 8; i++) {
    set(6, i, i % 2 === 0);
    set(i, 6, i % 2 === 0);
  }
  const centres = ALIGN[v];
  for (const r of centres)
    for (const c of centres) {
      if ((r < 9 && c < 9) || (r < 9 && c > n - 10) || (r > n - 10 && c < 9)) continue; // (a finder's)
      for (let y = -2; y <= 2; y++)
        for (let x = -2; x <= 2; x++) set(r + y, c + x, Math.max(Math.abs(y), Math.abs(x)) !== 1);
    }
  const format = (mask: number) => {
    const value = (0b00 << 3) | mask; // (M is 00)
    let rest = value;
    for (let i = 0; i < 10; i++) rest = (rest << 1) ^ ((rest >>> 9) * 0x537);
    const f = ((value << 10) | rest) ^ 0x5412;
    const bit = (i: number) => ((f >>> i) & 1) === 1;
    for (let i = 0; i <= 5; i++) set(i, 8, bit(i));
    set(7, 8, bit(6));
    set(8, 8, bit(7));
    set(8, 7, bit(8));
    for (let i = 9; i < 15; i++) set(8, 14 - i, bit(i));
    for (let i = 0; i < 8; i++) set(8, n - 1 - i, bit(i));
    for (let i = 8; i < 15; i++) set(n - 15 + i, 8, bit(i));
    set(n - 8, 8, true);
  };
  format(0); // (marks the format's places; written again with the chosen mask)
  if (version >= 7) {
    let rest = version;
    for (let i = 0; i < 12; i++) rest = (rest << 1) ^ ((rest >>> 11) * 0x1f25);
    const value = (version << 12) | rest;
    for (let i = 0; i < 18; i++) {
      const dark = ((value >>> i) & 1) === 1;
      set(Math.floor(i / 3), n - 11 + (i % 3), dark);
      set(n - 11 + (i % 3), Math.floor(i / 3), dark);
    }
  }

  // The codewords, two columns at a time from the bottom right, up then down, skipping the timing column
  let i = 0;
  for (let right = n - 1; right >= 1; right -= 2) {
    if (right === 6) right = 5;
    const up = ((right + 1) & 2) === 0;
    for (let step = 0; step < n; step++) {
      const r = up ? n - 1 - step : step;
      for (const c of [right, right - 1]) {
        if (fixed[r][c]) continue;
        grid[r][c] = i < words.length * 8 && ((words[i >>> 3] >>> (7 - (i & 7))) & 1) === 1;
        i++;
      }
    }
  }

  // The mask that leaves the fewest look-alike patterns
  let best: boolean[][] = grid;
  let lowest = Infinity;
  for (let mask = 0; mask < 8; mask++) {
    format(mask);
    const tried = grid.map((row, r) =>
      row.map((dark, c) => (fixed[r][c] ? dark : dark !== MASKS[mask](r, c)))
    );
    const score = penalty(tried);
    if (score < lowest) {
      lowest = score;
      best = tried;
    }
  }
  return best;
}
