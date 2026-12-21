import { describe, expect, it } from 'vitest';
import { screen, waitFor } from '@testing-library/react';
import { Routes, Route } from 'react-router-dom';
import { http, HttpResponse } from 'msw';
import { renderWithProviders } from '../../../utils/renderWithProviders';
import { ProjectDetail } from '@/pages/ProjectDetail/ProjectDetail';
import { server } from '../../../mocks/server';
import { libraryFixture } from '../../../mocks/fixtures/documentAssets.fixture';
import type { Project } from '@/types';

const PROJECT: Project = {
  id: 'proj-1',
  name: 'My Project',
  description: '',
  tags: [],
  flowCount: 0,
  createdOn: '2024-01-01T00:00:00Z',
  modifiedOn: '2024-06-01T00:00:00Z',
  createdBy: null,
  modifiedBy: null,
};

function renderProject() {
  return renderWithProviders(
    <Routes>
      <Route path="/projects/:project_id" element={<ProjectDetail />} />
    </Routes>,
    {
      initialEntries: ['/projects/proj-1'],
      preloadedState: {
        projects: { loading: false, error: null, items: { 'proj-1': PROJECT }, selectedProjectId: null },
      },
    }
  );
}

describe('ProjectDetail Document libraries section', () => {
  it('lists the project libraries with project-scoped Overview links', async () => {
    let capturedProjectId: string | null = null;
    server.use(
      http.get('/api/projects/:id/flows', () => HttpResponse.json({ flows: [], count: 0 })),
      http.get('/api/document-libraries', ({ request }) => {
        capturedProjectId = new URL(request.url).searchParams.get('project_id');
        return HttpResponse.json([libraryFixture({ library_id: 'lib-1', name: 'Alpha Lib', project_id: 'proj-1' })]);
      })
    );
    renderProject();

    expect(await screen.findByRole('heading', { name: 'Document libraries' })).toBeInTheDocument();
    expect(capturedProjectId).toBe('proj-1');
    expect(await screen.findByRole('link', { name: 'Alpha Lib' })).toHaveAttribute(
      'href',
      '/document-libraries/lib-1?project_id=proj-1'
    );
  });

  it('shows an error with Retry and keeps the project page rendered when the libraries request fails', async () => {
    server.use(
      http.get('/api/projects/:id/flows', () => HttpResponse.json({ flows: [], count: 0 })),
      http.get('/api/document-libraries', () => HttpResponse.json({ detail: 'down' }, { status: 500 }))
    );
    renderProject();

    expect(await screen.findByRole('heading', { name: 'Document libraries' })).toBeInTheDocument();
    expect(await screen.findByRole('button', { name: 'Retry' })).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'My Project' })).toBeInTheDocument();
    });
  });
});
