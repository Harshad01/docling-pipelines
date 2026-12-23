import type { Root, RootContent, Text } from 'mdast';
import remarkGfm from 'remark-gfm';
import remarkParse from 'remark-parse';
import { unified } from 'unified';

export interface ParsedCitationRef {
  readonly docId: string;
  readonly chunkSequenceNumber?: string;
}

const SINGLE_REF_PATTERN = '(?:doc:[^\\]】\\s,;]+|chunk:[^\\]】\\s,:;]+:\\d+)';
const BRACKET_CITATIONS_RE = new RegExp(
  `(?:\\[(${SINGLE_REF_PATTERN}(?:\\s*[,，;]\\s*${SINGLE_REF_PATTERN})*)\\]|【(${SINGLE_REF_PATTERN}(?:\\s*[,，;]\\s*${SINGLE_REF_PATTERN})*)】)`,
  'g'
);

const SKIP_PARENTS = new Set(['code', 'inlineCode', 'html', 'definition']);

function parseCitationToken(raw: string): ParsedCitationRef | null {
  const token = raw.trim();
  if (token.startsWith('doc:')) {
    const docId = token.slice(4).trim();
    return docId ? { docId } : null;
  }
  if (token.startsWith('chunk:')) {
    const rest = token.slice(6);
    const sep = rest.lastIndexOf(':');
    if (sep <= 0) {
      return null;
    }
    const docId = rest.slice(0, sep).trim();
    const chunkSequenceNumber = rest.slice(sep + 1).trim();
    if (!docId || !/^\d+$/.test(chunkSequenceNumber)) {
      return null;
    }
    return { docId, chunkSequenceNumber };
  }
  return null;
}

function parseCitationGroup(rawGroup: string): ParsedCitationRef[] {
  const refs: ParsedCitationRef[] = [];
  for (const part of rawGroup.split(/\s*[,，;]\s*/)) {
    const parsed = parseCitationToken(part);
    if (parsed) {
      refs.push(parsed);
    }
  }
  return refs;
}

function walkTextNodes(
  node: Root | RootContent,
  visitor: (textNode: Text, index: number, parent: { children: RootContent[] }) => number | void
): void {
  if (SKIP_PARENTS.has(node.type) || !('children' in node) || !Array.isArray(node.children)) {
    return;
  }
  const container = node as { children: RootContent[] };
  for (let i = 0; i < container.children.length; i += 1) {
    const child = container.children[i];
    if (!child) {
      continue;
    }
    if (child.type === 'text') {
      const nextIndex = visitor(child, i, container);
      if (typeof nextIndex === 'number') {
        i = nextIndex;
      }
      continue;
    }
    walkTextNodes(child, visitor);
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
  walkTextNodes(tree, (textNode) => {
    BRACKET_CITATIONS_RE.lastIndex = 0;
    let match = BRACKET_CITATIONS_RE.exec(textNode.value);
    while (match !== null) {
      const group = match[1] ?? match[2] ?? '';
      for (const ref of parseCitationGroup(group)) {
        if (!numbers.has(ref.docId)) {
          numbers.set(ref.docId, numbers.size + 1);
        }
      }
      match = BRACKET_CITATIONS_RE.exec(textNode.value);
    }
  });
  return numbers;
}

/**
 * Remark plugin replacing `[doc:<id>]`, `[chunk:<id>:<n>]`, and `【...】`
 * citations in text nodes with numbered inline markers while keeping code untouched.
 */
export function remarkCitations(numberByDocId: ReadonlyMap<string, number>) {
  return function transform(tree: Root): void {
    const localNumbers = new Map<string, number>(numberByDocId);

    walkTextNodes(tree, (textNode, index, parent) => {
      BRACKET_CITATIONS_RE.lastIndex = 0;
      let match = BRACKET_CITATIONS_RE.exec(textNode.value);
      if (match === null) {
        return undefined;
      }

      const replacement: RootContent[] = [];
      let cursor = 0;

      while (match !== null) {
        const matchStart = match.index;
        const matchEnd = matchStart + match[0].length;
        if (matchStart > cursor) {
          replacement.push({ type: 'text', value: textNode.value.slice(cursor, matchStart) });
        }

        const refs = parseCitationGroup(match[1] ?? match[2] ?? '');
        refs.forEach((ref, refIndex) => {
          let num = localNumbers.get(ref.docId);
          if (num === undefined) {
            num = localNumbers.size + 1;
            localNumbers.set(ref.docId, num);
          }
          if (refIndex > 0) {
            replacement.push({ type: 'text', value: ' ' });
          }
          replacement.push({
            type: 'text',
            value: String(num),
            data: {
              hName: 'sup',
              hProperties: {
                'data-citation-doc-id': ref.docId,
                'data-citation-number': String(num),
                ...(ref.chunkSequenceNumber ? { 'data-citation-chunk': ref.chunkSequenceNumber } : {}),
              },
            },
          });
        });

        cursor = matchEnd;
        match = BRACKET_CITATIONS_RE.exec(textNode.value);
      }

      if (cursor < textNode.value.length) {
        replacement.push({ type: 'text', value: textNode.value.slice(cursor) });
      }

      parent.children.splice(index, 1, ...replacement);
      return index + replacement.length - 1;
    });
  };
}
