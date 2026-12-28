import { afterEach, describe, expect, it } from 'vitest';
import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Routes, Route } from 'react-router-dom';
import { http, HttpResponse } from 'msw';
import { renderWithProviders } from '../../../utils/renderWithProviders';
import { DocumentLibrary } from '@/pages/DocumentLibrary';
import { safeHttpUrl } from '@/components/DocumentLibrary/EvidenceDisclosure/evidenceHelpers';
import { server } from '../../../mocks/server';
import {
  agentGraphOnlyFixture,
  agentMixedPartialFixture,
  libraryFixture,
  libraryMemberFixture,
} from '../../../mocks/fixtures/documentAssets.fixture';

let activeRequestListener: ((payload: { request: Request }) => void) | null = null;

function setupHandlers(response: ReturnType<typeof agentGraphOnlyFixture>, requestedUrls: string[]): void {
  activeRequestListener = ({ request }) => {
    requestedUrls.push(new URL(request.url).pathname);
  };
  server.events.on('request:start', activeRequestListener);

  server.use(
    http.get('/api/document-libraries/lib-1', () => HttpResponse.json(libraryFixture())),
    http.get('/api/document-libraries/lib-1/document-sets', () =>
      HttpResponse.json({ document_sets: [libraryMemberFixture()] })
    ),
    http.post('/api/retrieval/agent/search', () =>
      HttpResponse.json({ query_id: 'q-ev', status: 'pending' }, { status: 202 })
    ),
    http.get('/api/retrieval/agent/search/result/q-ev', () => HttpResponse.json(response))
  );
}

async function askAndOpenSources(user: ReturnType<typeof userEvent.setup>, question: string): Promise<void> {
  expect(await screen.findByRole('heading', { name: 'Support Library' })).toBeInTheDocument();
  await user.click(screen.getByRole('tab', { name: 'Chat' }));
  await user.type(screen.getByRole('textbox', { name: /Ask a question/i }), question);
  await user.click(screen.getByRole('button', { name: 'Send' }));
  const toggle = await screen.findByRole('button', { name: /Sources/i });
  await user.click(toggle);
}

describe('safeHttpUrl', () => {
  it('allows only http and https URLs and rejects unsafe schemes', () => {
    expect(safeHttpUrl('https://example.com/doc.pdf')).toBe('https://example.com/doc.pdf');
    expect(safeHttpUrl('http://example.com/path?a=1')).toBe('http://example.com/path?a=1');
    expect(safeHttpUrl('javascript:alert(1)')).toBeNull();
    expect(safeHttpUrl('  JavaScript:alert(1)')).toBeNull();
    expect(safeHttpUrl('data:text/html,<script>alert(1)</script>')).toBeNull();
    expect(safeHttpUrl('vbscript:msgbox(1)')).toBeNull();
    expect(safeHttpUrl('file:///etc/passwd')).toBeNull();
    expect(safeHttpUrl(null)).toBeNull();
    expect(safeHttpUrl('')).toBeNull();
  });
});

describe('DocumentLibrary Chat returned-evidence inspection', () => {
  afterEach(() => {
    if (activeRequestListener) {
      server.events.removeListener('request:start', activeRequestListener);
      activeRequestListener = null;
    }
  });

  it('renders graph-only evidence with returned document/chunk identities, null pages unavailable, and no browsing calls', async () => {
    const user = userEvent.setup();
    const requestedUrls: string[] = [];
    setupHandlers(
      agentGraphOnlyFixture({ generated_text: 'Agreement renewal date is 1 January 2027.' }),
      requestedUrls
    );

    renderWithProviders(
      <Routes>
        <Route path="/document-libraries/:library_id" element={<DocumentLibrary />} />
      </Routes>,
      { initialEntries: ['/document-libraries/lib-1?project_id=proj-1'] }
    );

    await askAndOpenSources(user, 'When does it renew?');

    expect(screen.getByText('Agreement renewal date is 1 January 2027.')).toBeInTheDocument();
    expect(screen.queryByText('No answer or supporting evidence was returned.')).not.toBeInTheDocument();
    expect(screen.queryByText('Vector results')).not.toBeInTheDocument();

    const graphSection = screen.getByRole('region', { name: 'Graph evidence' });
    expect(within(graphSection).getByText('doc-supplier-agreement')).toBeInTheDocument();
    expect(within(graphSection).getByText('4')).toBeInTheDocument();
    expect(within(graphSection).getByText('Page unavailable')).toBeInTheDocument();
    expect(within(graphSection).getByText('supplier-agreement.docx')).toBeInTheDocument();
    expect(within(graphSection).getByText('#/texts/12')).toBeInTheDocument();
    expect(within(graphSection).getByText('renews on 1 January 2027')).toBeInTheDocument();

    // Ensure no document/graph browsing endpoints are called.
    expect(requestedUrls.some((path) => path.includes('/documents'))).toBe(false);
    expect(requestedUrls.some((path) => path.includes('/graph'))).toBe(false);
  });

  it('shows Answer text is unavailable when vector-only evidence is returned without generated text', async () => {
    const user = userEvent.setup();
    const requestedUrls: string[] = [];
    setupHandlers(
      agentGraphOnlyFixture({
        generated_text: null,
        results: [
          {
            source: 'vector',
            data: [{ document_id: 'doc-vec-1', text: 'Relevant excerpt', score: 0.91 }],
            metadata: { document_set_id: 'set-1' },
          },
        ],
        additional_info: {
          ...agentGraphOnlyFixture().additional_info,
          graph_evidence: [],
        },
      }),
      requestedUrls
    );

    renderWithProviders(
      <Routes>
        <Route path="/document-libraries/:library_id" element={<DocumentLibrary />} />
      </Routes>,
      { initialEntries: ['/document-libraries/lib-1?project_id=proj-1'] }
    );

    await askAndOpenSources(user, 'Vector only?');

    expect(screen.getByText('Answer text is unavailable.')).toBeInTheDocument();
    expect(screen.queryByText('No answer or supporting evidence was returned.')).not.toBeInTheDocument();
    const vectorSection = screen.getByRole('region', { name: 'Vector results' });
    expect(within(vectorSection).getByText('doc-vec-1')).toBeInTheDocument();
    expect(within(vectorSection).getByText('Relevant excerpt')).toBeInTheDocument();
  });

  it('exposes both vector and graph evidence separately for mixed partial responses without relabeling vector rows', async () => {
    const user = userEvent.setup();
    const requestedUrls: string[] = [];
    const mixed = agentMixedPartialFixture({
      additional_info: {
        ...agentMixedPartialFixture().additional_info,
        graph_evidence: agentGraphOnlyFixture().additional_info.graph_evidence,
        graph_coverage: {
          incomplete: true,
          reasons: ['fanout_limit', 'deadline'],
          calls: [
            { graph_id: 'g1', tool: 'find_path', incomplete: true, reasons: ['fanout_limit'] },
            { graph_id: 'g1', tool: 'get_facts', incomplete: true, reasons: ['deadline'] },
          ],
        },
      },
    });
    setupHandlers(mixed, requestedUrls);

    renderWithProviders(
      <Routes>
        <Route path="/document-libraries/:library_id" element={<DocumentLibrary />} />
      </Routes>,
      { initialEntries: ['/document-libraries/lib-1?project_id=proj-1'] }
    );

    await askAndOpenSources(user, 'Termination clauses?');

    expect(screen.getByText(/incomplete results/i)).toBeInTheDocument();
    expect(screen.getByText(/graph traversal fan-out limit reached/i)).toBeInTheDocument();
    expect(screen.getByText(/search deadline reached/i)).toBeInTheDocument();

    const vectorSection = screen.getByRole('region', { name: 'Vector results' });
    expect(within(vectorSection).getByText('Either party may terminate with 30 days notice.')).toBeInTheDocument();
    expect(within(vectorSection).getByText(/0c7f3d1e-6a1b-4a8b-9c52-0b1f1c2d3e4f/)).toBeInTheDocument();
    expect(within(vectorSection).queryByText(/graph/i)).not.toBeInTheDocument();

    const graphSection = screen.getByRole('region', { name: 'Graph evidence' });
    expect(within(graphSection).getByText('renews on 1 January 2027')).toBeInTheDocument();
    expect(within(graphSection).getByText('Page unavailable')).toBeInTheDocument();
  });

  it('keeps absent citation fields absent and renders unsafe markup and URL schemes as inert text', async () => {
    const user = userEvent.setup();
    const requestedUrls: string[] = [];
    const hostile = agentGraphOnlyFixture({
      generated_text: '<img src=x onerror=alert(1)>Safe text',
      results: [
        {
          source: 'vector',
          data: [{ document_id: 'doc-vec-minimal', text: null, score: 0.75 }],
          metadata: { document_set_id: 'set-minimal' },
        },
      ],
      additional_info: {
        ...agentGraphOnlyFixture().additional_info,
        graph_evidence: [
          {
            graph_id: 'g1',
            fact_id: 'fact-hostile',
            document_id: 'doc-hostile',
            statement: '<script>alert(1)</script>Statement',
            predicate: 'mentions',
            roles: [],
            attributes_json: '{}',
            anchor_kind: 'document',
            anchor_id: 'doc-hostile',
            sources: ['open_llm'],
            evidence: [
              {
                document_id: 'doc-hostile',
                chunk_sequence_number: 2,
                quote: '<b>not html</b>',
                quote_start: null,
                quote_end: null,
                source_refs: [],
                pages: [3, 5],
                source_text: null,
                document_name: null,
                document_location: 'javascript:alert(1)',
              },
              {
                document_id: 'doc-safe-link',
                chunk_sequence_number: 7,
                quote: 'Safe link quote',
                quote_start: null,
                quote_end: null,
                source_refs: ['#/texts/99'],
                pages: [8],
                source_text: null,
                document_name: 'safe.pdf',
                document_location: 'https://example.com/safe.pdf',
              },
            ],
          },
        ],
      },
    });
    setupHandlers(hostile, requestedUrls);

    const { container } = renderWithProviders(
      <Routes>
        <Route path="/document-libraries/:library_id" element={<DocumentLibrary />} />
      </Routes>,
      { initialEntries: ['/document-libraries/lib-1?project_id=proj-1'] }
    );

    await askAndOpenSources(user, 'Check safety');

    expect(screen.getByText('<img src=x onerror=alert(1)>Safe text')).toBeInTheDocument();
    expect(container.querySelector('script')).toBeNull();
    expect(container.querySelector('img[src="x"]')).toBeNull();

    const graphSection = screen.getByRole('region', { name: 'Graph evidence' });
    expect(within(graphSection).getByText('<script>alert(1)</script>Statement')).toBeInTheDocument();
    expect(within(graphSection).getByText('<b>not html</b>')).toBeInTheDocument();
    expect(within(graphSection).getByText('javascript:alert(1)')).toBeInTheDocument();
    expect(within(graphSection).queryByRole('link', { name: 'javascript:alert(1)' })).not.toBeInTheDocument();
    expect(within(graphSection).getByText('3, 5')).toBeInTheDocument();

    // Absent optional fields stay absent: only doc-safe-link has a Document name.
    expect(within(graphSection).getAllByText('Document name')).toHaveLength(1);

    const safeLink = within(graphSection).getByRole('link', { name: 'https://example.com/safe.pdf' });
    expect(safeLink).toHaveAttribute('href', 'https://example.com/safe.pdf');
    expect(safeLink).toHaveAttribute('rel', 'noopener noreferrer');
  });
});
