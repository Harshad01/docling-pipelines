import { describe, expect, it, vi } from 'vitest';
import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { renderWithProviders } from '../../../utils/renderWithProviders';
import {
  AnswerMarkdown,
  collectCitations,
  type CitationEvidenceMeta,
} from '@/components/DocumentLibrary/AnswerMarkdown';

describe('AnswerMarkdown and collectCitations', () => {
  it('renders headings below h2, lists, emphasis, code, and keyboard-scrollable tables', () => {
    const content = [
      '# Top section',
      '',
      '## Subsection',
      '',
      'Paragraph with **bold** and `inline [doc:ignored]`.',
      '',
      '- Bullet one',
      '- Bullet two',
      '',
      '| Document ID | Summary |',
      '| --- | --- |',
      '| abc123 | Invoice gross worth $6 860,45 |',
    ].join('\n');

    const { container } = renderWithProviders(
      <AnswerMarkdown
        content={content}
        citationNumbers={collectCitations(content)}
        evidenceByDocId={new Map()}
      />
    );

    expect(screen.getByRole('heading', { level: 3, name: 'Top section' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { level: 4, name: 'Subsection' })).toBeInTheDocument();
    expect(container.querySelector('h1, h2')).toBeNull();
    expect(screen.getByText('bold').tagName).toBe('STRONG');
    expect(screen.getByText('Bullet one')).toBeInTheDocument();
    expect(screen.getByText('inline [doc:ignored]').tagName).toBe('CODE');

    const tableRegion = screen.getByRole('region', { name: 'Answer table' });
    expect(tableRegion).toHaveAttribute('tabIndex', '0');
    const table = within(tableRegion).getByRole('table');
    expect(within(table).getAllByRole('columnheader').map((h) => h.textContent)).toEqual([
      'Document ID',
      'Summary',
    ]);
    expect(within(table).getByText('Invoice gross worth $6 860,45')).toBeInTheDocument();
  });

  it('renders raw HTML as text, shows image alt text without <img>, and keeps only http/https links active', () => {
    const content = [
      '<script>alert(1)</script>',
      '',
      '![Invoice chart](https://evil.example/pixel.png) [Click](javascript:alert(1)) and [Docs](https://example.com/docs)',
    ].join('\n');

    const { container } = renderWithProviders(
      <AnswerMarkdown
        content={content}
        citationNumbers={new Map()}
        evidenceByDocId={new Map()}
      />
    );

    expect(container.querySelector('script')).toBeNull();
    expect(container.querySelector('img')).toBeNull();
    expect(screen.getByText('<script>alert(1)</script>')).toBeInTheDocument();
    expect(screen.getByText('Invoice chart')).toBeInTheDocument();

    expect(screen.queryByRole('link', { name: 'Click' })).not.toBeInTheDocument();
    expect(screen.getByText('Click')).toBeInTheDocument();

    const safeLink = screen.getByRole('link', { name: 'Docs' });
    expect(safeLink).toHaveAttribute('href', 'https://example.com/docs');
    expect(safeLink).toHaveAttribute('rel', 'noopener noreferrer');
  });

  it('numbers citations in order of first use across both bracket forms while leaving code untouched', async () => {
    const user = userEvent.setup();
    const onActivate = vi.fn();
    const content = [
      'First [doc:doc-a], second 【chunk:doc-b:4】, repeat [doc:doc-a], multi 【doc:doc-c, doc:doc-missing】.',
      '',
      'Inline `[doc:x]` stays untouched.',
      '',
      '```txt',
      '[doc:y]',
      '```',
    ].join('\n');

    const citationNumbers = collectCitations(content);
    expect([...citationNumbers.entries()]).toEqual([
      ['doc-a', 1],
      ['doc-b', 2],
      ['doc-c', 3],
      ['doc-missing', 4],
    ]);

    const evidenceByDocId = new Map<string, CitationEvidenceMeta>([
      ['doc-a', { documentName: 'alpha.pdf', hasEvidence: true }],
      ['doc-b', { documentName: null, hasEvidence: true }],
      ['doc-c', { documentName: 'gamma.pdf', hasEvidence: true }],
    ]);

    renderWithProviders(
      <AnswerMarkdown
        content={content}
        citationNumbers={citationNumbers}
        evidenceByDocId={evidenceByDocId}
        onActivateCitation={onActivate}
      />
    );

    const buttons = screen.getAllByRole('button');
    expect(buttons).toHaveLength(4);
    expect(buttons[0]).toHaveAccessibleName('Source 1: alpha.pdf');
    expect(buttons[1]).toHaveAccessibleName('Source 2: doc-b');
    expect(buttons[2]).toHaveAccessibleName('Source 1: alpha.pdf');
    expect(buttons[3]).toHaveAccessibleName('Source 3: gamma.pdf');

    // Missing evidence citation renders as non-interactive text with screen-reader label, not a button.
    expect(screen.queryByRole('button', { name: /doc-missing/ })).not.toBeInTheDocument();
    expect(screen.getByText('Source 4: doc-missing')).toBeInTheDocument();
    expect(screen.getByText('4')).toBeInTheDocument();

    // Code blocks keep raw citation syntax untouched and no document ID leaks in prose.
    expect(screen.getByText('[doc:x]')).toBeInTheDocument();
    expect(screen.getByText('[doc:y]')).toBeInTheDocument();
    expect(screen.queryByText(/doc-a/)).not.toBeInTheDocument();

    await user.click(buttons[1]!);
    expect(onActivate).toHaveBeenCalledWith('doc-b');
  });

  it('handles spaces after colon, inherited comma kinds, semicolons, and unclosed brackets in citations', () => {
    const content = [
      'First [doc: alpha 1; rev], inherited [doc: alpha 1; rev, beta 2],',
      'chunks [chunk: gamma:2, delta:5], and [doc:unclosed before [doc: epsilon].',
    ].join(' ');

    const citationNumbers = collectCitations(content);
    expect([...citationNumbers.entries()]).toEqual([
      ['alpha 1; rev', 1],
      ['beta 2', 2],
      ['gamma', 3],
      ['delta', 4],
      ['epsilon', 5],
    ]);

    renderWithProviders(
      <AnswerMarkdown
        content={content}
        citationNumbers={citationNumbers}
        evidenceByDocId={new Map()}
      />
    );

    expect(screen.queryByRole('button')).toBeNull();
    expect(screen.getAllByText('Source 1: alpha 1; rev')).toHaveLength(2);
    expect(screen.getByText('Source 2: beta 2')).toBeInTheDocument();
    expect(screen.getByText('Source 3: gamma')).toBeInTheDocument();
    expect(screen.getByText('Source 4: delta')).toBeInTheDocument();
    expect(screen.getByText('Source 5: epsilon')).toBeInTheDocument();
    expect(screen.getByText(/\[doc:unclosed before/)).toBeInTheDocument();
    expect(screen.getByText('5')).toBeInTheDocument();
  });

  it('renders <br> variants as line breaks in table cells while keeping other HTML as text', () => {
    const content = [
      '| Label | Value |',
      '| --- | --- |',
      '| Total<br>Tax | Line<br/>Two<br />Three <b>bold</b> |',
      '',
      '<br><br>',
    ].join('\n');

    renderWithProviders(
      <AnswerMarkdown
        content={content}
        citationNumbers={new Map()}
        evidenceByDocId={new Map()}
      />
    );

    const table = screen.getByRole('table');
    const cells = within(table).getAllByRole('cell');
    expect(cells[0]?.querySelectorAll('br')).toHaveLength(1);
    expect(cells[1]?.querySelectorAll('br')).toHaveLength(2);
    expect(screen.queryByText(/<br/)).toBeNull();
    expect(within(cells[1]!).getByText(/<b>bold<\/b>/)).toBeInTheDocument();
  });
});
