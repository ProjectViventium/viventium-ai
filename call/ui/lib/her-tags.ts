// Her words are letters on this page: what stands in angle brackets is shown as it is written, so "<section>" in an
// answer stays there (a <https://link> is Markdown's own and stays one). A line break, and a few plain marks around
// plain words, keep their look. A picture's address stands as a link to press. (Her own pictures are files she offers,
// components/app/file-link.tsx.)
type MarkdownNode = {
  type: string;
  value?: string;
  url?: string;
  alt?: string | null;
  label?: string | null;
  children?: MarkdownNode[];
  data?: Record<string, unknown>;
};
const PLAIN = /<br ?\/?>|<(sub|sup|b|strong|i|em|u|s|del|mark|kbd)>([^<]+)<\/\1>/gi;

function drawn(words: string): MarkdownNode[] {
  const nodes: MarkdownNode[] = [];
  let from = 0;
  for (const found of words.matchAll(PLAIN)) {
    if (found.index > from) nodes.push({ type: 'text', value: words.slice(from, found.index) });
    const [all, tag, inside] = found;
    nodes.push(
      tag
        ? {
            type: 'emphasis',
            data: { hName: tag.toLowerCase() },
            children: [{ type: 'text', value: inside }],
          }
        : { type: 'break' }
    );
    from = found.index + all.length;
  }
  if (from < words.length) nodes.push({ type: 'text', value: words.slice(from) });
  return nodes;
}

// An address in a tag (<a href="https://example.com/a">See it</a>) ends at its quote mark: Markdown, which makes a link of
// every bare address, reads on to the next blank. A quote mark inside an address stays in it.
function ended(link: MarkdownNode, before = ''): MarkdownNode[] {
  const [words, ...more] = link.children ?? [];
  if (
    link.type !== 'link' ||
    words?.type !== 'text' ||
    more.length ||
    !link.url?.endsWith(words.value!)
  )
    return [link];
  const at = words.value!.search(/["']\/?>/);
  const plain = (url: string) => (/=["']$/.test(before) ? url.replaceAll('&amp;', '&') : url); // (so written in a tag)
  if (at < 1) return [{ ...link, url: plain(link.url) }];
  const url = plain(link.url.slice(0, at - words.value!.length));
  const shown = { ...words, value: words.value!.slice(0, at) };
  return [{ ...link, url, children: [shown] }, ...drawn(words.value!.slice(at))];
}

export function tagsAsText(this: { data: () => object }) {
  const steps = this.data() as { micromarkExtensions?: unknown[] };
  (steps.micromarkExtensions ??= []).push({ disable: { null: ['htmlFlow', 'htmlText'] } });
  const visit = (node: MarkdownNode) => {
    if (!node.children) return; // (a formula, a line of code: nothing is written on it)
    node.children = node.children.flatMap((child, n, all) => {
      if (child.type === 'text') return drawn(child.value ?? '');
      visit(child);
      if (child.type !== 'image' && child.type !== 'imageReference')
        return ended(child, all[n - 1]?.value);
      if (child.url?.startsWith('data:')) return [child]; // (the picture itself, in her words: nothing to fetch)
      const words = { type: 'text', value: child.alt || child.url || child.label || '' };
      if (node.type.startsWith('link')) return [words];
      return [{ ...child, type: child.url ? 'link' : 'linkReference', children: [words] }];
    });
  };
  return (tree: MarkdownNode) => visit(tree);
}
