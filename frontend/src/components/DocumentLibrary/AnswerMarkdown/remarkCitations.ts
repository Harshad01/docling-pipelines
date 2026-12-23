import type { Root, RootContent } from 'mdast';
import remarkGfm from 'remark-gfm';
import remarkParse from 'remark-parse';
import { unified } from 'unified';

export type CitationSegment =
  | { readonly kind: 'text'; readonly value: string }
  | { readonly kind: 'citation'; readonly docId: string };

const NO_NEW_CITATION = '(?![\\[【](?:doc|chunk):)';
const BRACKET_CITATIONS_RE = new RegExp(
  `(?:\\[((?:doc|chunk):\\s*(?:${NO_NEW_CITATION}[^\\]])+?)\\s*\\]|【((?:doc|chunk):\\s*(?:${NO_NEW_CITATION}[^】])+?)\\s*】)`,
  'gs'
);
const PART_RE = /^(doc|chunk):\s*(.*)$/s;
const LINE_BREAK_HTML_RE = /^(?:<br\s*\/?>\s*)+$/i;
const SKIP_CONTAINERS = new Set(['code', 'inlineCode', 'definition']);

function splitCitationParts(cited: string): string[] {
  const colonIndex = cited.indexOf(':');
  const firstKind = colonIndex === -1 ? 'doc' : cited.slice(0, colonIndex);
  const docIds: string[] = [];

  for (const raw of cited.split(',')) {
    const trimmed = raw.trim();
    const found = PART_RE.exec(trimmed);
    const kind = found ? (found[1] ?? firstKind) : firstKind;
    const value = found ? (found[2] ?? '').trim() : trimmed;
    if (!value) {
      continue;
    }
    if (kind === 'doc') {
      docIds.push(value);
      continue;
    }
    const sep = value.lastIndexOf(':');
    if (sep <= 0) {
      continue;
    }
    const docId = value.slice(0, sep).trim();
    const seq = value.slice(sep + 1);
    if (docId && /^\d+$/.test(seq)) {
      docIds.push(docId);
    }
  }
  return docIds;
}

/**
 * Splits one text string into plain text and citation document IDs,
 * matching the backend citation grammar (`[doc:...]`, `[chunk:...:n]`, `【...】`).
 */
export function splitCitations(text: string): CitationSegment[] {
  BRACKET_CITATIONS_RE.lastIndex = 0;
  let match = BRACKET_CITATIONS_RE.exec(text);
  if (match === null) {
    return [{ kind: 'text', value: text }];
  }

  const segments: CitationSegment[] = [];
  let cursor = 0;

  while (match !== null) {
    const matchStart = match.index;
    const matchEnd = matchStart + match[0].length;
    if (matchStart > cursor) {
      segments.push({ kind: 'text', value: text.slice(cursor, matchStart) });
    }

    const docIds = splitCitationParts(match[1] ?? match[2] ?? '');
    if (docIds.length === 0) {
      segments.push({ kind: 'text', value: match[0] });
    } else {
      for (const docId of docIds) {
        segments.push({ kind: 'citation', docId });
      }
    }

    cursor = matchEnd;
    match = BRACKET_CITATIONS_RE.exec(text);
  }

  if (cursor < text.length) {
    segments.push({ kind: 'text', value: text.slice(cursor) });
  }
  return segments;
}

function walkContentNodes(
  node: Root | RootContent,
  visitor: (child: RootContent, index: number, parent: { children: RootContent[] }) => number | void
): void {
  if (SKIP_CONTAINERS.has(node.type) || !('children' in node) || !Array.isArray(node.children)) {
    return;
  }
  const container = node as { children: RootContent[] };
  for (let i = 0; i < container.children.length; i += 1) {
    const child = container.children[i];
    if (!child) {
      continue;
    }
    const nextIndex = visitor(child, i, container);
    if (typeof nextIndex === 'number') {
      i = nextIndex;
      continue;
    }
    walkContentNodes(child, visitor);
  }
}

/**
 * Walks the Markdown AST (excluding code blocks and inline code) to assign
 * 1-based citation numbers in order of first use per document ID.
 */
export function collectCitations(markdown: string): ReadonlyMap<string, number> {
  const numbers = new Map<string, number>();
  if (!markdown.trim()) {
    return numbers;
  }
  const tree = unified().use(remarkParse).use(remarkGfm).parse(markdown);
  walkContentNodes(tree, (child) => {
    if (child.type !== 'text') {
      return undefined;
    }
    for (const seg of splitCitations(child.value)) {
      if (seg.kind === 'citation' && !numbers.has(seg.docId)) {
        numbers.set(seg.docId, numbers.size + 1);
      }
    }
    return undefined;
  });
  return numbers;
}

/**
 * Remark plugin converting `<br>`, `<br/>`, and `<br />` HTML nodes into mdast line breaks
 * while leaving all other HTML nodes untouched to render as text.
 */
export function remarkLineBreaks() {
  return function transform(tree: Root): void {
    walkContentNodes(tree, (child, index, parent) => {
      if (child.type === 'html' && LINE_BREAK_HTML_RE.test(child.value.trim())) {
        parent.children.splice(index, 1, { type: 'break' });
      }
    });
  };
}

/**
 * Remark plugin replacing `[doc:<id>]`, `[chunk:<id>:<n>]`, and `【...】`
 * citations in text nodes with numbered inline markers while keeping code untouched.
 */
export function remarkCitations(numberByDocId: ReadonlyMap<string, number>) {
  return function transform(tree: Root): void {
    walkContentNodes(tree, (child, index, parent) => {
      if (child.type !== 'text') {
        return undefined;
      }
      const segments = splitCitations(child.value);
      if (segments.length === 1 && segments[0]?.kind === 'text') {
        return undefined;
      }

      const replacement: RootContent[] = [];
      let prevWasCitation = false;

      for (const seg of segments) {
        if (seg.kind === 'text') {
          replacement.push({ type: 'text', value: seg.value });
          prevWasCitation = false;
          continue;
        }
        const num = numberByDocId.get(seg.docId);
        if (num === undefined) {
          continue;
        }
        if (prevWasCitation) {
          replacement.push({ type: 'text', value: ' ' });
        }
        replacement.push({
          type: 'text',
          value: String(num),
          data: {
            hName: 'sup',
            hProperties: {
              'data-citation-doc-id': seg.docId,
              'data-citation-number': String(num),
            },
          },
        });
        prevWasCitation = true;
      }

      parent.children.splice(index, 1, ...replacement);
      return index + replacement.length - 1;
    });
  };
}
