import { describe, it, expect } from 'vitest';
import { screen, within } from '@testing-library/react';
import { Routes, Route } from 'react-router-dom';
import { http, HttpResponse } from 'msw';
import { renderWithProviders } from '../../../utils/renderWithProviders';
import { Breadcrumb } from '@/components/common/Breadcrumb';
import { DocumentSet } from '@/pages/DocumentSet';
import { server } from '../../../mocks/server';
import {
  dataCardFixture,
  documentSetFixture,
  twoProjectDataCardFixture,
} from '../../../mocks/fixtures/documentAssets.fixture';
import { projectDomainFixture } from '../../../mocks/fixtures/project.fixture';

function renderSet(entry: string, preloadedState?: object) {
  return renderWithProviders(
    <>
      <Breadcrumb />
      <Routes>
        <Route path="/document-sets/:document_set_id" element={<DocumentSet />} />
      </Routes>
    </>,
    {
      initialEntries: [entry],
      ...(preloadedState ? { preloadedState } : {}),
    } as Record<string, unknown>
  );
}

describe('DocumentSet provenance and read-only data card', () => {
  it('renders nested provenance, sources, operators in order, and no editing controls', async () => {
    server.use(
      http.get('/api/document-sets/set-1', () => HttpResponse.json(documentSetFixture())),
      http.get('/api/document-sets/set-1/data-card', () => HttpResponse.json(dataCardFixture())),
      http.get('/api/flows/5d0c1f4a-1c6e-4a54-9d0c-6f1f6f0f9a11', () =>
        HttpResponse.json({
          flow_id: '5d0c1f4a-1c6e-4a54-9d0c-6f1f6f0f9a11',
          name: 'support-ingest',
          container_id: 'proj-1',
        })
      )
    );

    renderSet('/document-sets/set-1?project_id=proj-1');
    expect(await screen.findByRole('heading', { name: 'Support Set' })).toBeInTheDocument();

    // Source details
    expect(screen.getByText(/s3/)).toBeInTheDocument();
    expect(screen.getByText(/support-bucket/)).toBeInTheDocument();
    expect(screen.getByText(/articles\//)).toBeInTheDocument();

    // Flow, job, run links using live project context
    expect(screen.getByRole('link', { name: 'support-ingest' })).toHaveAttribute(
      'href',
      '/flows/5d0c1f4a-1c6e-4a54-9d0c-6f1f6f0f9a11?project_id=proj-1'
    );
    expect(screen.getByRole('link', { name: 'run-1' })).toHaveAttribute(
      'href',
      '/flows/5d0c1f4a-1c6e-4a54-9d0c-6f1f6f0f9a11/runs/run-1?project_id=proj-1'
    );
    expect(screen.getByText('job-1')).toBeInTheDocument();
    expect(screen.getByText('42s')).toBeInTheDocument();

    // Operators appear in recorded order
    const opList = screen.getByRole('list', { name: 'Operators' });
    const items = within(opList).getAllByRole('listitem');
    expect(items.map((el) => el.textContent)).toEqual(
      expect.arrayContaining([
        expect.stringContaining('ingest_source'),
        expect.stringContaining('graph_store'),
      ])
    );
    expect(items[0]?.textContent).toContain('ingest_source');
    expect(items[items.length - 1]?.textContent).toContain('graph_store');

    // Read-only card fields and null fallback
    expect(screen.getByText('Support knowledge base')).toBeInTheDocument();
    expect(screen.getByText('Published support articles and runbooks.')).toBeInTheDocument();
    expect(screen.getByText('jane.doe (user)')).toBeInTheDocument();
    expect(screen.getByText('Source ACLs not propagated')).toBeInTheDocument();
    expect(screen.getAllByText('Not provided').length).toBeGreaterThanOrEqual(1);

    // Strictly read-only: no inputs or textareas
    expect(document.querySelectorAll('input, textarea, select')).toHaveLength(0);
    expect(screen.queryByRole('button', { name: /edit|save|patch/i })).not.toBeInTheDocument();
  });

  it('uses each producer flow live project for links while keeping breadcrumb on originating project', async () => {
    server.use(
      http.get('/api/document-sets/set-two', () =>
        HttpResponse.json(documentSetFixture({ id: 'set-two', name: 'Two Project Set' }))
      ),
      http.get('/api/document-sets/set-two/data-card', () =>
        HttpResponse.json(twoProjectDataCardFixture())
      ),
      http.get('/api/flows/flow-proj-p', () =>
        HttpResponse.json({ flow_id: 'flow-proj-p', name: 'Flow P', container_id: 'proj-p' })
      ),
      http.get('/api/flows/flow-proj-q', () =>
        HttpResponse.json({ flow_id: 'flow-proj-q', name: 'Flow Q', container_id: 'proj-q' })
      )
    );

    renderSet('/document-sets/set-two?project_id=proj-p', {
      projects: {
        items: {
          'proj-p': { ...projectDomainFixture, id: 'proj-p', name: 'Project P' },
          'proj-q': { ...projectDomainFixture, id: 'proj-q', name: 'Project Q' },
        },
        selectedProjectId: null,
        loading: false,
        error: null,
      },
    });

    expect(await screen.findByRole('heading', { name: 'Two Project Set' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Project P' })).toHaveAttribute('href', '/projects/proj-p');
    expect(screen.getByRole('link', { name: 'Flow P' })).toHaveAttribute(
      'href',
      '/flows/flow-proj-p?project_id=proj-p'
    );
    expect(screen.getByRole('link', { name: 'run-p' })).toHaveAttribute(
      'href',
      '/flows/flow-proj-p/runs/run-p?project_id=proj-p'
    );
    expect(screen.getByRole('link', { name: 'Flow Q' })).toHaveAttribute(
      'href',
      '/flows/flow-proj-q?project_id=proj-q'
    );
    expect(screen.getByRole('link', { name: 'run-q' })).toHaveAttribute(
      'href',
      '/flows/flow-proj-q/runs/run-q?project_id=proj-q'
    );
    expect(screen.getByText('Source ACLs propagated')).toBeInTheDocument();
  });

  it('shows unavailable non-linked historical producer when flow is deleted or lacks project', async () => {
    server.use(
      http.get('/api/document-sets/set-hist', () =>
        HttpResponse.json(documentSetFixture({ id: 'set-hist', name: 'Historical Set' }))
      ),
      http.get('/api/document-sets/set-hist/data-card', () =>
        HttpResponse.json(dataCardFixture({ propagate_source_acls: null }))
      ),
      http.get('/api/flows/5d0c1f4a-1c6e-4a54-9d0c-6f1f6f0f9a11', () =>
        HttpResponse.json({ detail: 'Deleted' }, { status: 404 })
      )
    );

    renderSet('/document-sets/set-hist');
    expect(await screen.findByRole('heading', { name: 'Historical Set' })).toBeInTheDocument();
    expect(screen.getByText('support-ingest')).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'support-ingest' })).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'run-1' })).not.toBeInTheDocument();

    // Unknown ACL state must explain retrieval may be restricted
    expect(screen.getByText('Unknown')).toBeInTheDocument();
    expect(screen.getByText(/retrieval may be restricted/i)).toBeInTheDocument();
  });

  it('displays tied latest runs and time-unavailable runs faithfully', async () => {
    server.use(
      http.get('/api/document-sets/set-ties', () =>
        HttpResponse.json(documentSetFixture({ id: 'set-ties', name: 'Ties Set' }))
      ),
      http.get('/api/document-sets/set-ties/data-card', () =>
        HttpResponse.json({
          purpose: null,
          summary: null,
          curator: null,
          language: null,
          collection_criteria: null,
          propagate_source_acls: null,
          flows: [
            {
              type: 'docpipe_flow',
              details: {
                id: 'flow-tied',
                name: 'Tied Flow',
                jobs: [
                  {
                    id: 'j1',
                    name: null,
                    documents: null,
                    runs: [
                      { id: 'r-old', executed_at: '2026-04-01T10:00:00Z', duration: 1, operators: [] },
                      { id: 'r-tie-a', executed_at: '2026-04-01T12:00:00Z', duration: 2, operators: [] },
                    ],
                  },
                  {
                    id: 'j2',
                    name: null,
                    documents: null,
                    runs: [
                      { id: 'r-tie-b', executed_at: '2026-04-01T12:00:00Z', duration: 3, operators: [] },
                      { id: 'r-bad', executed_at: 'not-a-timestamp', duration: 4, operators: [] },
                    ],
                  },
                ],
              },
            },
            {
              type: 'docpipe_flow',
              details: {
                id: 'flow-notime',
                name: 'No Time Flow',
                jobs: [
                  {
                    id: 'j3',
                    name: null,
                    documents: null,
                    runs: [
                      { id: 'r-null', executed_at: null, duration: null, operators: [] },
                    ],
                  },
                ],
              },
            },
          ],
        })
      ),
      http.get('/api/flows/flow-tied', () =>
        HttpResponse.json({ flow_id: 'flow-tied', name: 'Tied Flow', container_id: 'proj-1' })
      ),
      http.get('/api/flows/flow-notime', () =>
        HttpResponse.json({ flow_id: 'flow-notime', name: 'No Time Flow', container_id: null })
      )
    );

    renderSet('/document-sets/set-ties');
    expect(await screen.findByRole('heading', { name: 'Ties Set' })).toBeInTheDocument();
    expect(screen.getAllByText('Tied latest').length).toBe(2);
    expect(screen.getByText('r-tie-a')).toBeInTheDocument();
    expect(screen.getByText('r-tie-b')).toBeInTheDocument();
    expect(screen.queryByText('r-old')).not.toBeInTheDocument();
    expect(screen.queryByText('r-bad')).not.toBeInTheDocument();

    expect(screen.getByText('Time unavailable')).toBeInTheDocument();
    expect(screen.getByText('r-null')).toBeInTheDocument();
    // flow-notime has null container_id — must not be linked
    expect(screen.queryByRole('link', { name: 'No Time Flow' })).not.toBeInTheDocument();
  });
});
