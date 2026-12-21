import { describe, it, expect } from 'vitest';
import { screen, fireEvent, within } from '@testing-library/react';
import { Routes, Route } from 'react-router-dom';
import { http, HttpResponse } from 'msw';
import { renderWithProviders } from '../../../utils/renderWithProviders';
import { DocumentSet } from '@/pages/DocumentSet';
import { DocumentSetOutputs } from '@/components/DocumentSet/DocumentSetOutputs';
import { server } from '../../../mocks/server';
import {
  dataCardFixture,
  documentSetFixture,
  libraryFixture,
  setDerivativesFixture,
} from '../../../mocks/fixtures/documentAssets.fixture';

function renderSet(entry: string) {
  return renderWithProviders(
    <Routes>
      <Route path="/document-sets/:document_set_id" element={<DocumentSet />} />
    </Routes>,
    { initialEntries: [entry] }
  );
}

describe('DocumentSet Outputs and containing libraries', () => {
  it('renders vector and distinct graph rows with Connection labels, conflict notice, and no private fields', async () => {
    server.use(
      http.get('/api/document-sets/set-1', () => HttpResponse.json(documentSetFixture())),
      http.get('/api/document-sets/set-1/data-card', () => HttpResponse.json(dataCardFixture())),
      http.get('/api/flows/5d0c1f4a-1c6e-4a54-9d0c-6f1f6f0f9a11', () =>
        HttpResponse.json({
          flow_id: '5d0c1f4a-1c6e-4a54-9d0c-6f1f6f0f9a11',
          name: 'support-ingest',
          container_id: 'proj-1',
        })
      ),
      http.get('/api/document-sets/set-1/derivatives', () =>
        HttpResponse.json(setDerivativesFixture())
      ),
      http.get('/api/document-sets/set-1/document-libraries', ({ request }) => {
        expect(new URL(request.url).searchParams.get('project_id')).toBe('proj-1');
        return HttpResponse.json([
          libraryFixture({ library_id: 'lib-1', name: 'Support Lib A', project_id: 'proj-1' }),
          libraryFixture({ library_id: 'lib-2', name: 'Support Lib B', project_id: 'proj-1' }),
        ]);
      })
    );

    renderSet('/document-sets/set-1?project_id=proj-1');
    const outputsSection = await screen.findByRole('region', { name: 'Outputs' });
    const rows = await within(outputsSection).findAllByRole('row');
    // 1 header row + 1 vector row + 2 distinct graph rows sharing namespace "contracts"
    expect(rows).toHaveLength(4);

    // Vector row: provider alone when connection is null, path as Path
    expect(within(rows[1]!).getByText('opensearch')).toBeInTheDocument();
    expect(within(rows[1]!).getByText('support_v1')).toBeInTheDocument();

    // Graph row 1: backend + named connection, namespace as Path, recorded persistent
    expect(within(rows[2]!).getByText('neo4j / neo4j-prod')).toBeInTheDocument();
    expect(within(rows[2]!).getByText('contracts')).toBeInTheDocument();
    expect(within(rows[2]!).getByText('Recorded persistent')).toBeInTheDocument();

    // Graph row 2: backend alone when connection is null, distinct row retained, non-retrievable keeps Connection
    expect(within(rows[3]!).getByText('neo4j')).toBeInTheDocument();
    expect(within(rows[3]!).getByText('contracts')).toBeInTheDocument();
    expect(within(rows[3]!).getByText(/not recorded as a persistent retrievable sink/i)).toBeInTheDocument();

    // Generic conflict notice uses only provider and kind (no library names, namespace, or connection)
    const alert = within(outputsSection).getByRole('status');
    expect(alert.textContent).toContain('neo4j');
    expect(alert.textContent).toContain('ambiguous_library_target');
    expect(alert.textContent).not.toContain('Support Lib');
    expect(alert.textContent).not.toContain('contracts');
    expect(alert.textContent).not.toContain('neo4j-prod');

    // Outputs must not expose writer pointers or flow/node IDs
    expect(outputsSection.textContent).not.toContain('node_graph');
    expect(outputsSection.textContent).not.toContain('node_extract');
    expect(outputsSection.textContent).not.toContain('producing_extraction_node_ids');
    expect(outputsSection.textContent).not.toContain('bolt://');

    // Containing libraries filtered to project
    expect(await screen.findByRole('link', { name: 'Support Lib A' })).toHaveAttribute(
      'href',
      '/document-libraries/lib-1?project_id=proj-1'
    );
    expect(screen.getByRole('link', { name: 'Support Lib B' })).toHaveAttribute(
      'href',
      '/document-libraries/lib-2?project_id=proj-1'
    );
  });

  it('retains Connection cell and recorded persistent label during query-time unavailable state', () => {
    renderWithProviders(
      <DocumentSetOutputs
        derivatives={setDerivativesFixture()}
        loading={false}
        error={null}
        queryUnavailable
        onRetry={() => undefined}
      />
    );

    expect(screen.getByText('neo4j / neo4j-prod')).toBeInTheDocument();
    expect(screen.getByText('Recorded persistent')).toBeInTheDocument();
    expect(screen.getByText(/currently unavailable/i)).toBeInTheDocument();
  });

  it('keeps provenance visible when Outputs fails independently and retries cleanly', async () => {
    let attempts = 0;
    server.use(
      http.get('/api/document-sets/set-1', () => HttpResponse.json(documentSetFixture())),
      http.get('/api/document-sets/set-1/data-card', () => HttpResponse.json(dataCardFixture())),
      http.get('/api/flows/5d0c1f4a-1c6e-4a54-9d0c-6f1f6f0f9a11', () =>
        HttpResponse.json({
          flow_id: '5d0c1f4a-1c6e-4a54-9d0c-6f1f6f0f9a11',
          name: 'support-ingest',
          container_id: 'proj-1',
        })
      ),
      http.get('/api/document-sets/set-1/derivatives', () => {
        attempts += 1;
        if (attempts === 1) {
          return HttpResponse.json({ detail: 'Outputs failed' }, { status: 500 });
        }
        return HttpResponse.json(setDerivativesFixture({ vector_stores: [], graph_stores: [], conflicts: [] }));
      }),
      http.get('/api/document-sets/set-1/document-libraries', () => HttpResponse.json([]))
    );

    renderSet('/document-sets/set-1?project_id=proj-1');
    expect(await screen.findByRole('heading', { name: 'Support Set' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'support-ingest' })).toBeInTheDocument();

    const outputsSection = screen.getByRole('region', { name: 'Outputs' });
    expect(await within(outputsSection).findByText('Failed to load outputs')).toBeInTheDocument();
    expect(screen.getByText('Not included in any document libraries.')).toBeInTheDocument();

    fireEvent.click(within(outputsSection).getByRole('button', { name: 'Retry' }));
    expect(await within(outputsSection).findByText('No derivative outputs recorded.')).toBeInTheDocument();
  });

  it('omits project filter on context-free containing libraries and links each library with its own project', async () => {
    server.use(
      http.get('/api/document-sets/set-1', () => HttpResponse.json(documentSetFixture())),
      http.get('/api/document-sets/set-1/data-card', () => HttpResponse.json(dataCardFixture())),
      http.get('/api/flows/5d0c1f4a-1c6e-4a54-9d0c-6f1f6f0f9a11', () =>
        HttpResponse.json({
          flow_id: '5d0c1f4a-1c6e-4a54-9d0c-6f1f6f0f9a11',
          name: 'support-ingest',
          container_id: 'proj-p',
        })
      ),
      http.get('/api/document-sets/set-1/derivatives', () =>
        HttpResponse.json(setDerivativesFixture({ vector_stores: [], graph_stores: [], conflicts: [] }))
      ),
      http.get('/api/document-sets/set-1/document-libraries', ({ request }) => {
        expect(new URL(request.url).searchParams.get('project_id')).toBeNull();
        return HttpResponse.json([
          libraryFixture({ library_id: 'lib-p', name: 'Lib P', project_id: 'proj-p' }),
          libraryFixture({ library_id: 'lib-q', name: 'Lib Q', project_id: 'proj-q' }),
          libraryFixture({ library_id: 'lib-u', name: 'Lib Legacy', project_id: null }),
        ]);
      })
    );

    renderSet('/document-sets/set-1');
    expect(await screen.findByRole('link', { name: 'Lib P' })).toHaveAttribute(
      'href',
      '/document-libraries/lib-p?project_id=proj-p'
    );
    expect(screen.getByRole('link', { name: 'Lib Q' })).toHaveAttribute(
      'href',
      '/document-libraries/lib-q?project_id=proj-q'
    );
    expect(screen.getByRole('link', { name: 'Lib Legacy' })).toHaveAttribute(
      'href',
      '/document-libraries/lib-u'
    );
  });

  it('shows sign-in required or access denied when Outputs returns 401 or 403', async () => {
    server.use(
      http.get('/api/document-sets/set-403', () => HttpResponse.json(documentSetFixture({ id: 'set-403' }))),
      http.get('/api/document-sets/set-403/data-card', () => HttpResponse.json(dataCardFixture())),
      http.get('/api/flows/5d0c1f4a-1c6e-4a54-9d0c-6f1f6f0f9a11', () =>
        HttpResponse.json({
          flow_id: '5d0c1f4a-1c6e-4a54-9d0c-6f1f6f0f9a11',
          name: 'support-ingest',
          container_id: 'proj-1',
        })
      ),
      http.get('/api/document-sets/set-403/derivatives', () =>
        HttpResponse.json({ detail: 'Forbidden' }, { status: 403 })
      ),
      http.get('/api/document-sets/set-403/document-libraries', () => HttpResponse.json([]))
    );

    renderSet('/document-sets/set-403');
    const outputsSection = await screen.findByRole('region', { name: 'Outputs' });
    expect(await within(outputsSection).findByText('Access denied')).toBeInTheDocument();
  });
});
