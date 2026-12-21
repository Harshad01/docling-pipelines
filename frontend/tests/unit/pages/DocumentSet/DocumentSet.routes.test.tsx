import { describe, it, expect } from 'vitest';
import { screen, fireEvent } from '@testing-library/react';
import { Routes, Route } from 'react-router-dom';
import { http, HttpResponse } from 'msw';
import { renderWithProviders } from '../../../utils/renderWithProviders';
import { DocumentSet } from '@/pages/DocumentSet';
import { server } from '../../../mocks/server';
import { dataCardFixture, documentSetFixture } from '../../../mocks/fixtures/documentAssets.fixture';

function renderDocumentSet(entry: string) {
  return renderWithProviders(
    <Routes>
      <Route path="/document-sets/:document_set_id" element={<DocumentSet />} />
    </Routes>,
    { initialEntries: [entry] }
  );
}

describe('DocumentSet route and association checks', () => {
  it('shows not found in this project for an orphaned set with project context', async () => {
    server.use(
      http.get('/api/document-sets/set-1', () => HttpResponse.json(documentSetFixture())),
      http.get('/api/document-sets/set-1/data-card', () =>
        HttpResponse.json(dataCardFixture())
      ),
      http.get('/api/flows/5d0c1f4a-1c6e-4a54-9d0c-6f1f6f0f9a11', () =>
        HttpResponse.json({ detail: 'Flow deleted' }, { status: 404 })
      )
    );

    renderDocumentSet('/document-sets/set-1?project_id=proj-1');
    expect(await screen.findByText('This document set is not associated with this project.')).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Support Set' })).not.toBeInTheDocument();
  });

  it('shows not found in this project for a pre-card set with project context', async () => {
    server.use(
      http.get('/api/document-sets/set-old', () =>
        HttpResponse.json(documentSetFixture({ id: 'set-old', name: 'Old Set' }))
      ),
      http.get('/api/document-sets/set-old/data-card', () =>
        HttpResponse.json({ detail: 'Not found' }, { status: 404 })
      )
    );

    renderDocumentSet('/document-sets/set-old?project_id=proj-1');
    expect(await screen.findByText('This document set is not associated with this project.')).toBeInTheDocument();
  });

  it('renders an unassigned context-free page for an orphaned set without project context', async () => {
    server.use(
      http.get('/api/document-sets/set-old', () =>
        HttpResponse.json(documentSetFixture({ id: 'set-old', name: 'Old Set' }))
      ),
      http.get('/api/document-sets/set-old/data-card', () =>
        HttpResponse.json({ detail: 'Not found' }, { status: 404 })
      )
    );

    renderDocumentSet('/document-sets/set-old');
    expect(await screen.findByRole('heading', { name: 'Old Set' })).toBeInTheDocument();
    expect(screen.getByText('No live producing project could be resolved for this document set.')).toBeInTheDocument();
  });

  it('shows a retryable association error instead of unassigned or empty provenance when card fails', async () => {
    let attempts = 0;
    server.use(
      http.get('/api/document-sets/set-1', () => HttpResponse.json(documentSetFixture())),
      http.get('/api/document-sets/set-1/data-card', () => {
        attempts += 1;
        if (attempts === 1) {
          return HttpResponse.json({ detail: 'Server error' }, { status: 500 });
        }
        return HttpResponse.json(dataCardFixture());
      }),
      http.get('/api/flows/5d0c1f4a-1c6e-4a54-9d0c-6f1f6f0f9a11', () =>
        HttpResponse.json({
          flow_id: '5d0c1f4a-1c6e-4a54-9d0c-6f1f6f0f9a11',
          name: 'support-ingest',
          container_id: 'proj-1',
        })
      )
    );

    renderDocumentSet('/document-sets/set-1?project_id=proj-1');
    expect(await screen.findByRole('heading', { name: 'Unable to verify project association' })).toBeInTheDocument();
    expect(screen.queryByText('Unassigned')).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await screen.findByRole('heading', { name: 'Support Set' })).toBeInTheDocument();
  });

  it('shows a retryable association error when resolving a producer flow fails', async () => {
    server.use(
      http.get('/api/document-sets/set-1', () => HttpResponse.json(documentSetFixture())),
      http.get('/api/document-sets/set-1/data-card', () =>
        HttpResponse.json(dataCardFixture())
      ),
      http.get('/api/flows/5d0c1f4a-1c6e-4a54-9d0c-6f1f6f0f9a11', () =>
        HttpResponse.json({ detail: 'Boom' }, { status: 500 })
      )
    );

    renderDocumentSet('/document-sets/set-1?project_id=proj-1');
    expect(await screen.findByRole('heading', { name: 'Unable to verify project association' })).toBeInTheDocument();
  });

  it('shows not found for an unknown document set ID', async () => {
    server.use(
      http.get('/api/document-sets/missing', () =>
        HttpResponse.json({ detail: 'Not found' }, { status: 404 })
      ),
      http.get('/api/document-sets/missing/data-card', () =>
        HttpResponse.json({ detail: 'Not found' }, { status: 404 })
      )
    );

    renderDocumentSet('/document-sets/missing');
    expect(await screen.findByRole('heading', { name: 'Document set not found' })).toBeInTheDocument();
  });
});
