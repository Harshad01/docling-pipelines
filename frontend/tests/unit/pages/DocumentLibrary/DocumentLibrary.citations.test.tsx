import { describe, expect, it } from 'vitest';
import { screen, within, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Routes, Route } from 'react-router-dom';
import { http, HttpResponse } from 'msw';
import { renderWithProviders } from '../../../utils/renderWithProviders';
import { DocumentLibrary } from '@/pages/DocumentLibrary';
import { server } from '../../../mocks/server';
import {
  agentGraphOnlyFixture,
  libraryFixture,
  libraryMemberFixture,
} from '../../../mocks/fixtures/documentAssets.fixture';

function setupHandlers(generatedText: string): void {
  const response = agentGraphOnlyFixture({
    generated_text: generatedText,
    results: [
      {
        source: 'vector',
        data: [
          {
            document_id: 'doc-b',
            text: 'Second document vector excerpt.',
            score: 0.88,
          },
        ],
        metadata: { document_set_id: 'set-1' },
      },
    ],
    additional_info: {
      ...agentGraphOnlyFixture().additional_info,
      graph_evidence: [
        {
          graph_id: 'g1',
          fact_id: 'fact-a',
          document_id: 'doc-a',
          statement: 'Clause A holds.',
          predicate: 'states',
          roles: [],
          attributes_json: '{}',
          anchor_kind: 'document',
          anchor_id: 'doc-a',
          sources: ['structure'],
          evidence: [
            {
              document_id: 'doc-a',
              chunk_sequence_number: 1,
              quote: 'Clause A quote',
              quote_start: 0,
              quote_end: 14,
              source_refs: ['#/texts/1'],
              pages: [2],
              source_text: null,
              document_name: 'contract-a.pdf',
              document_location: null,
            },
          ],
        },
      ],
    },
  });

  server.use(
    http.get('/api/document-libraries/lib-1', () => HttpResponse.json(libraryFixture())),
    http.get('/api/document-libraries/lib-1/document-sets', () =>
      HttpResponse.json({ document_sets: [libraryMemberFixture()] })
    ),
    http.post('/api/retrieval/agent/search', () =>
      HttpResponse.json({ query_id: 'q-cite', status: 'pending' }, { status: 202 })
    ),
    http.get('/api/retrieval/agent/search/result/q-cite', () => HttpResponse.json(response))
  );
}

async function askAndAwaitAnswer(user: ReturnType<typeof userEvent.setup>): Promise<void> {
  renderWithProviders(
    <Routes>
      <Route path="/document-libraries/:library_id" element={<DocumentLibrary />} />
    </Routes>,
    { initialEntries: ['/document-libraries/lib-1?project_id=proj-1'] }
  );

  expect(await screen.findByRole('heading', { name: 'Support Library' })).toBeInTheDocument();
  await user.click(screen.getByRole('tab', { name: 'Chat' }));
  await user.type(screen.getByRole('textbox', { name: /Ask a question/i }), 'Cite sources');
  await user.click(screen.getByRole('button', { name: 'Send' }));
  await screen.findByRole('button', { name: /Sources/i });
}

describe('DocumentLibrary Chat readable citations', () => {
  it('replaces repeated citations with numbers in first-use order and numbers matching Sources', async () => {
    const user = userEvent.setup();
    setupHandlers('Fact one [doc:doc-a], fact two 【chunk:doc-b:3】, again [doc:doc-a], unbacked [doc:doc-none].');

    await askAndAwaitAnswer(user);

    const citeOneButtons = screen.getAllByRole('button', { name: 'Source 1: contract-a.pdf' });
    expect(citeOneButtons).toHaveLength(2);
    expect(screen.getByRole('button', { name: 'Source 2: doc-b' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /doc-none/ })).not.toBeInTheDocument();

    const sourcesToggle = screen.getByRole('button', { name: /Sources/i });
    expect(sourcesToggle).toHaveAttribute('aria-expanded', 'false');

    // Keyboard user activates citation 2 -> Sources opens and focus moves to doc-b evidence.
    const citeTwo = screen.getByRole('button', { name: 'Source 2: doc-b' });
    citeTwo.focus();
    await user.keyboard('{Enter}');

    expect(sourcesToggle).toHaveAttribute('aria-expanded', 'true');
    const vectorSection = screen.getByRole('region', { name: 'Vector results' });
    const docBRow = within(vectorSection).getByText('doc-b').closest('tr');
    expect(docBRow).not.toBeNull();
    await waitFor(() => { expect(docBRow).toHaveFocus(); });
    expect(within(docBRow!).getByText('2')).toBeInTheDocument();

    const graphSection = screen.getByRole('region', { name: 'Graph evidence' });
    const docADd = within(graphSection).getByText('doc-a').closest('dd');
    expect(docADd).not.toBeNull();
    expect(within(docADd!).getByText('1')).toBeInTheDocument();
  });

  it('keeps focus on the Sources toggle when Sources is closed and reopened after a citation click', async () => {
    const user = userEvent.setup();
    setupHandlers('Fact one [doc:doc-a], fact two [doc:doc-b].');

    await askAndAwaitAnswer(user);

    const sourcesToggle = screen.getByRole('button', { name: /Sources/i });
    const citeTwo = screen.getByRole('button', { name: 'Source 2: doc-b' });
    citeTwo.focus();
    await user.keyboard('{Enter}');

    expect(sourcesToggle).toHaveAttribute('aria-expanded', 'true');
    const vectorSection = screen.getByRole('region', { name: 'Vector results' });
    await waitFor(() => { expect(within(vectorSection).getByText('doc-b').closest('tr')).toHaveFocus(); });

    // Close Sources, then reopen via its own button: focus must stay on the toggle.
    await user.click(sourcesToggle);
    expect(sourcesToggle).toHaveAttribute('aria-expanded', 'false');
    await user.click(sourcesToggle);
    expect(sourcesToggle).toHaveAttribute('aria-expanded', 'true');
    expect(sourcesToggle).toHaveFocus();
  });
});
