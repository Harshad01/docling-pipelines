import { describe, it, expect } from 'vitest';
import { screen, fireEvent, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { renderWithProviders } from '../../../utils/renderWithProviders';
import { DocumentLibrariesSection } from '@/components/ProjectDetail/DocumentLibrariesSection';
import { server } from '../../../mocks/server';
import { libraryFixture } from '../../../mocks/fixtures/documentAssets.fixture';

describe('DocumentLibrariesSection', () => {
  it('fetches and displays only libraries for the given project with Overview links', async () => {
    const requestedUrls: string[] = [];
    server.use(
      http.get('/api/document-libraries', ({ request }) => {
        requestedUrls.push(request.url);
        const url = new URL(request.url);
        if (url.searchParams.get('project_id') === 'proj-1') {
          return HttpResponse.json([
            libraryFixture({ library_id: 'lib-1', name: 'Alpha Lib', description: 'Alpha docs', project_id: 'proj-1' }),
          ]);
        }
        return HttpResponse.json([
          libraryFixture({ library_id: 'lib-2', name: 'Beta Lib', description: 'Beta docs', project_id: 'proj-2' }),
        ]);
      })
    );

    renderWithProviders(<DocumentLibrariesSection projectId="proj-1" />);

    expect(await screen.findByRole('heading', { name: 'Document libraries' })).toBeInTheDocument();
    const link = await screen.findByRole('link', { name: 'Alpha Lib' });
    expect(link).toHaveAttribute('href', '/document-libraries/lib-1?project_id=proj-1');
    expect(screen.getByText('Alpha docs')).toBeInTheDocument();
    expect(screen.queryByText('Beta Lib')).not.toBeInTheDocument();
    expect(requestedUrls.some((u) => u.includes('project_id=proj-1'))).toBe(true);
  });

  it('replaces prior rows with a loading state when switching projects', async () => {
    let resolveSecond: (() => void) | undefined;
    const secondReady = new Promise<void>((resolve) => { resolveSecond = resolve; });

    server.use(
      http.get('/api/document-libraries', async ({ request }) => {
        const url = new URL(request.url);
        if (url.searchParams.get('project_id') === 'proj-1') {
          return HttpResponse.json([
            libraryFixture({ library_id: 'lib-1', name: 'Alpha Lib', project_id: 'proj-1' }),
          ]);
        }
        await secondReady;
        return HttpResponse.json([
          libraryFixture({ library_id: 'lib-2', name: 'Beta Lib', project_id: 'proj-2' }),
        ]);
      })
    );

    const { rerender } = renderWithProviders(<DocumentLibrariesSection projectId="proj-1" />);
    expect(await screen.findByRole('link', { name: 'Alpha Lib' })).toBeInTheDocument();

    rerender(<DocumentLibrariesSection projectId="proj-2" />);
    expect(screen.queryByText('Alpha Lib')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Refresh document libraries' })).toBeDisabled();
    expect(screen.queryByRole('heading', { name: 'No document libraries' })).not.toBeInTheDocument();

    resolveSecond?.();
    expect(await screen.findByRole('link', { name: 'Beta Lib' })).toBeInTheDocument();
  });

  it('shows empty state when a project has no libraries', async () => {
    server.use(
      http.get('/api/document-libraries', () => HttpResponse.json([]))
    );

    renderWithProviders(<DocumentLibrariesSection projectId="proj-empty" />);
    expect(await screen.findByRole('heading', { name: 'No document libraries' })).toBeInTheDocument();
  });

  it('shows error state with retry on fetch failure', async () => {
    let calls = 0;
    server.use(
      http.get('/api/document-libraries', () => {
        calls += 1;
        if (calls === 1) {
          return HttpResponse.json({ detail: 'Server error' }, { status: 500 });
        }
        return HttpResponse.json([
          libraryFixture({ library_id: 'lib-r', name: 'Recovered Lib', project_id: 'proj-1' }),
        ]);
      })
    );

    renderWithProviders(<DocumentLibrariesSection projectId="proj-1" />);
    expect(await screen.findByText('Failed to load document libraries')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await screen.findByRole('link', { name: 'Recovered Lib' })).toBeInTheDocument();
  });

  it('shows sign-in required on 401 and access denied on 403', async () => {
    server.use(
      http.get('/api/document-libraries', ({ request }) => {
        const projectId = new URL(request.url).searchParams.get('project_id');
        return HttpResponse.json(
          { detail: projectId === 'p401' ? 'Unauthorized' : 'Forbidden' },
          { status: projectId === 'p401' ? 401 : 403 }
        );
      })
    );

    const { unmount } = renderWithProviders(<DocumentLibrariesSection projectId="p401" />);
    expect(await screen.findByText('Sign in required')).toBeInTheDocument();
    unmount();

    renderWithProviders(<DocumentLibrariesSection projectId="p403" />);
    expect(await screen.findByText('Access denied')).toBeInTheDocument();
  });

  it('preserves project filter on refresh and pagination', async () => {
    const requestedParams: Array<{ projectId: string | null; offset: string | null }> = [];
    server.use(
      http.get('/api/document-libraries', ({ request }) => {
        const url = new URL(request.url);
        const offset = url.searchParams.get('offset');
        requestedParams.push({
          projectId: url.searchParams.get('project_id'),
          offset,
        });
        if (offset === '20') {
          return HttpResponse.json([
            libraryFixture({ library_id: 'lib-21', name: 'Page 2 Lib', project_id: 'proj-1' }),
          ]);
        }
        return HttpResponse.json(
          Array.from({ length: 20 }, (_, i) =>
            libraryFixture({
              library_id: `lib-${i + 1}`,
              name: `Lib ${i + 1}`,
              project_id: 'proj-1',
            })
          )
        );
      })
    );

    renderWithProviders(<DocumentLibrariesSection projectId="proj-1" />);
    expect(await screen.findByRole('link', { name: 'Lib 1' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Next page' }));
    expect(await screen.findByRole('link', { name: 'Page 2 Lib' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Refresh document libraries' }));
    await waitFor(() => {
      expect(requestedParams.map((entry) => entry.offset)).toEqual(['0', '20', '20']);
    });
    expect(requestedParams.every((entry) => entry.projectId === 'proj-1')).toBe(true);

    fireEvent.click(screen.getByRole('button', { name: 'Previous page' }));
    expect(await screen.findByRole('link', { name: 'Lib 1' })).toBeInTheDocument();
  });
});
