// Where the talk's upper edge cuts through a line, the fade begins at the first whole one below it instead: what is left of a
// line is not shown, for letters without their upper half are read by nobody. `lines`: the talk's text as the browser laid it
// out, each piece's upper and lower end in px below the edge.
const FAR = 60; // px: nothing whole so near (a picture, a wide gap): the edge fades as everywhere

/** Where a piece of text begins: at its own upper end, or at its bubble's where it is the bubble's first line. A coloured
    bubble cut straight across above its words looks broken as well. */
export function begins(top: number, bottom: number, bubble?: number): number {
  return bubble !== undefined && top - bubble < bottom - top ? Math.min(top, bubble) : top;
}

/** Px below the edge at which the first whole line begins; 0 where the edge cuts through none, or none is near what it cuts. */
export function firstWhole(lines: Array<[number, number]>): number {
  // (pieces of one line differ by a few px: code in a sentence, a raised number)
  const cut = lines.filter(([top, bottom]) => top < -1 && bottom > 1);
  const near = lines.filter(([top]) => top >= -1).sort((a, b) => a[0] - b[0]);
  const over = Math.max(0, ...cut.map(([, bottom]) => bottom));
  const first = near.find(([top]) => top >= over - 4)?.[0] ?? Infinity;
  return first - over < FAR ? Math.max(1, Math.round(first)) : 0; // (a line right at the edge is whole too)
}
