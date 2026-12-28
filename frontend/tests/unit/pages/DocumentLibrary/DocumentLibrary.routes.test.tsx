import { describe, it, expect } from 'vitest';
import { screen, waitFor } from '@testing-library/react';
import { Routes, Route } from 'react-router-dom';
import { http, HttpResponse } from 'msw';
import { renderWithProviders } from '../../../utils/renderWithProviders';
import { DocumentLibrary } from '@/pages/DocumentLibrary';
import { server } from '../../../mocks/server';
import { libraryFixture } from '../../../mocks/fixtures/documentAssets.fixture';
import { projectDomainFixture } from '../../../mocks/fixtures/project.fixture';

function renderLibrary(entry: string, preloadedState?: object) {
  return renderWithProviders(
    <Routes>
      <Route path="/document-libraries/:library_id" element={<DocumentLibrary />} />
    </Routes>,
    {
      initialEntries: [entry],
      ...(preloadedState ? { preloadedState } : {}),
    } as Record<string, unknown>
  );
}

describe('DocumentLibrary route and context checks', () => {
  it('loads a library directly and selects Overview tab by default', async () => {
    server.use(
      http.get('/api/document-libraries/lib-1', () =>
        HttpResponse.json(libraryFixture({ library_id: 'lib-1', name: 'Support Library', project_id: 'proj-1' }))
      ),
      http.get('/api/projects/proj-1', () =>
        HttpResponse.json({
          project_id: 'proj-1',
          name: 'Support Project',
          description: '',
          tags: [],
          created_on: '2026-04-01T10:00:00Z',
          modified_on: '2026-04-01T10:00:00Z',
        })
      )
    );

    const { store } = renderLibrary('/document-libraries/lib-1?project_id=proj-1');
    expect(await screen.findByRole('heading', { name: 'Support Library' })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: 'Overview' })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByRole('tab', { name: 'Chat' })).toHaveAttribute('aria-selected', 'false');
    await waitFor(() => {
      expect(store.getState().projects.items['proj-1']?.name).toBe('Support Project');
    });
  });

  it('shows not-found without rendering library details when URL project differs', async () => {
    server.use(
      http.get('/api/document-libraries/lib-1', () =>
        HttpResponse.json(libraryFixture({ library_id: 'lib-1', name: 'Secret Library', project_id: 'proj-1' }))
      )
    );

    renderLibrary('/document-libraries/lib-1?project_id=proj-wrong');
    expect(await screen.findByRole('heading', { name: 'Document library not found' })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Secret Library' })).not.toBeInTheDocument();
  });

  it('shows an unassigned state for a legacy library without a project', async () => {
    server.use(
      http.get('/api/document-libraries/lib-legacy', () =>
        HttpResponse.json(libraryFixture({ library_id: 'lib-legacy', name: 'Legacy Library', project_id: null }))
      )
    );

    renderLibrary('/document-libraries/lib-legacy');
    expect(await screen.findByRole('heading', { name: 'Legacy Library' })).toBeInTheDocument();
    expect(screen.getByText('This library is not assigned to a project.')).toBeInTheDocument();
  });

  it('shows not-found for an unknown library ID', async () => {
    server.use(
      http.get('/api/document-libraries/missing', () =>
        HttpResponse.json({ detail: 'Not found' }, { status: 404 })
      )
    );

    renderLibrary('/document-libraries/missing?project_id=proj-1');
    expect(await screen.findByRole('heading', { name: 'Document library not found' })).toBeInTheDocument();
  });

  it('shows sign-in required on 401 and access denied on 403', async () => {
    server.use(
      http.get('/api/document-libraries/lib-401', () =>
        HttpResponse.json({ detail: 'Unauthorized' }, { status: 401 })
      ),
      http.get('/api/document-libraries/lib-403', () =>
        HttpResponse.json({ detail: 'Forbidden' }, { status: 403 })
      )
    );

    const { unmount } = renderLibrary('/document-libraries/lib-401');
    expect(await screen.findByRole('heading', { name: 'Sign in required' })).toBeInTheDocument();
    unmount();

    renderLibrary('/document-libraries/lib-403', {
      projects: { items: { 'proj-1': projectDomainFixture }, selectedProjectId: null, loading: false, error: null },
    });
    expect(await screen.findByRole('heading', { name: 'Access denied' })).toBeInTheDocument();
  });
});
