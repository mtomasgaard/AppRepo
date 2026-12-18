/**
 * The little Markdown the assistant's answers use, parsed into plain data that `Md.svelte`
 * renders as Svelte elements. SECURITY: nothing here produces markup. Text stays text - HTML
 * in a message is shown as the characters it is, and there are no links at all (a URL is shown
 * as text), so `javascript:` cannot become anything. docs/assistant.md section 9.
 *
 * Supported: paragraphs (single line breaks kept), "- " / "* " / "1. " lists, "#" headings,
 * fenced code blocks, pipe tables, and inline **bold**, *italic* / _italic_, `code`.
 */
export type Inline = { t: 'text' | 'b' | 'i' | 'code'; s: string };
export type Block =
  | { t: 'p'; lines: Inline[][] }
  | { t: 'h'; inl: Inline[] }
  | { t: 'ul' | 'ol'; items: Inline[][] }
  | { t: 'code'; text: string }
  | { t: 'table'; head: Inline[][]; rows: Inline[][][] };

const INLINE = /(\*\*[^*\n]+\*\*|`[^`\n]+`|(?<![\w*])\*[^*\s][^*\n]*?\*(?![\w*])|(?<![\w_])_[^_\s][^_\n]*?_(?![\w_]))/;

export function inline(text: string): Inline[] {
  const out: Inline[] = [];
  let rest = text;
  while (rest) {
    const m = INLINE.exec(rest);
    if (!m) {
      out.push({ t: 'text', s: rest });
      break;
    }
    if (m.index) out.push({ t: 'text', s: rest.slice(0, m.index) });
    const tok = m[0];
    if (tok.startsWith('**')) out.push({ t: 'b', s: tok.slice(2, -2) });
    else if (tok.startsWith('`')) out.push({ t: 'code', s: tok.slice(1, -1) });
    else out.push({ t: 'i', s: tok.slice(1, -1) });
    rest = rest.slice(m.index + tok.length);
  }
  return out;
}

const LIST = /^\s{0,3}([-*•]|\d+[.)])\s+(.*)$/;
const ROW = /^\s*\|.*\|\s*$/;
const SEP = /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/;

const cells = (line: string) =>
  line
    .trim()
    .replace(/^\|/, '')
    .replace(/\|$/, '')
    .split('|')
    .map((c) => inline(c.trim()));

export function parse(text: string): Block[] {
  const lines = (text ?? '').replace(/\r\n?/g, '\n').split('\n');
  const out: Block[] = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) {
      i++;
      continue;
    }
    if (/^\s*```/.test(line)) {
      const body: string[] = [];
      i++;
      while (i < lines.length && !/^\s*```/.test(lines[i])) body.push(lines[i++]);
      i++;
      out.push({ t: 'code', text: body.join('\n') });
      continue;
    }
    const h = /^\s{0,3}#{1,6}\s+(.*)$/.exec(line);
    if (h) {
      out.push({ t: 'h', inl: inline(h[1]) });
      i++;
      continue;
    }
    if (ROW.test(line) && i + 1 < lines.length && SEP.test(lines[i + 1])) {
      const head = cells(line);
      const rows: Inline[][][] = [];
      i += 2;
      while (i < lines.length && ROW.test(lines[i])) rows.push(cells(lines[i++]));
      out.push({ t: 'table', head, rows });
      continue;
    }
    const li = LIST.exec(line);
    if (li) {
      const ordered = /\d/.test(li[1]);
      const items: Inline[][] = [];
      while (i < lines.length) {
        const m = LIST.exec(lines[i]);
        if (m && /\d/.test(m[1]) === ordered) items.push(inline(m[2]));
        else if (items.length && /^\s{2,}\S/.test(lines[i]) && !LIST.test(lines[i]))
          items[items.length - 1] = [...items[items.length - 1], { t: 'text', s: ' ' }, ...inline(lines[i].trim())];
        else break;
        i++;
      }
      out.push({ t: ordered ? 'ol' : 'ul', items });
      continue;
    }
    const para: Inline[][] = [];
    while (i < lines.length && lines[i].trim() && !LIST.test(lines[i]) && !/^\s*```/.test(lines[i]) && !/^\s{0,3}#{1,6}\s/.test(lines[i]) && !(ROW.test(lines[i]) && SEP.test(lines[i + 1] ?? ''))) {
      para.push(inline(lines[i].trim()));
      i++;
    }
    out.push({ t: 'p', lines: para });
  }
  return out;
}
