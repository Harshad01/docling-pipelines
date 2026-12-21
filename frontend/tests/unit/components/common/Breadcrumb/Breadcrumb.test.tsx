import { describe, it, expect } from 'vitest';
import { screen } from '@testing-library/react';
import { renderWithProviders } from '../../../../utils/renderWithProviders';
import { Breadcrumb } from '@/components/common/Breadcrumb';
import { initialDocumentAssetsState } from '@/slices/documentAssetsSlice';
import { libraryFixture } from '../../../../mocks/fixtures/documentAssets.fixture';
import { projectDomainFixture } from '../../../../mocks/fixtures/project.fixture';

describe('Breadcrumb', () => {
  it('renders null on top-level /projects route with no actions', () => {
    const { container } = renderWithProviders(<Breadcrumb />, {
      initialEntries: ['/projects'],
    });
    expect(container.firstChild).toBeNull();
  });

  it('renders null on /home route', () => {
    const { container } = renderWithProviders(<Breadcrumb />, {
      initialEntries: ['/home'],
    });
    expect(container.firstChild).toBeNull();
  });

  it('renders without crashing on /projects/:id route', () => {
    // /projects/abc-123 has only one crumb (the project itself), which is the
    // current page and gets sliced off — component returns null. Just ensure no crash.
    const { container } = renderWithProviders(<Breadcrumb />, {
      initialEntries: ['/projects/abc-123'],
    });
    expect(container).toBeTruthy();
  });

  it('renders null on unknown route when no parent crumbs resolve', () => {
    const { container } = renderWithProviders(<Breadcrumb />, {
      initialEntries: ['/unknown-route-xyz'],
    });
    expect(container.firstChild).toBeNull();
  });

  it('shows Projects and project link on a matching library route', () => {
    renderWithProviders(<Breadcrumb />, {
      initialEntries: ['/document-libraries/lib-1?project_id=proj-1'],
      preloadedState: {
        projects: {
          items: { 'proj-1': { ...projectDomainFixture, id: 'proj-1', name: 'Support Project' } },
          selectedProjectId: null,
          loading: false,
          error: null,
        },
        documentAssets: {
          ...initialDocumentAssetsState,
          libraries: { 'lib-1': libraryFixture({ project_id: 'proj-1' }) },
        },
      },
    });
    expect(screen.getByRole('link', { name: 'Projects' })).toHaveAttribute('href', '/projects');
    expect(screen.getByRole('link', { name: 'Support Project' })).toHaveAttribute('href', '/projects/proj-1');
  });

  it('resolves project breadcrumb from loaded library when URL has no project_id', () => {
    renderWithProviders(<Breadcrumb />, {
      initialEntries: ['/document-libraries/lib-1'],
      preloadedState: {
        projects: {
          items: { 'proj-1': { ...projectDomainFixture, id: 'proj-1', name: 'Support Project' } },
          selectedProjectId: null,
          loading: false,
          error: null,
        },
        documentAssets: {
          ...initialDocumentAssetsState,
          libraries: { 'lib-1': libraryFixture({ project_id: 'proj-1' }) },
        },
      },
    });
    expect(screen.getByRole('link', { name: 'Support Project' })).toHaveAttribute('href', '/projects/proj-1');
  });

  it('hides project breadcrumb on wrong-project library mismatch', () => {
    const { container } = renderWithProviders(<Breadcrumb />, {
      initialEntries: ['/document-libraries/lib-1?project_id=proj-other'],
      preloadedState: {
        projects: {
          items: {
            'proj-1': { ...projectDomainFixture, id: 'proj-1', name: 'Support Project' },
            'proj-other': { ...projectDomainFixture, id: 'proj-other', name: 'Other Project' },
          },
          selectedProjectId: null,
          loading: false,
          error: null,
        },
        documentAssets: {
          ...initialDocumentAssetsState,
          libraries: { 'lib-1': libraryFixture({ project_id: 'proj-1' }) },
        },
      },
    });
    expect(container.firstChild).toBeNull();
  });

  it('renders no project breadcrumb for unassigned library or context-free document set', () => {
    const { container: libContainer } = renderWithProviders(<Breadcrumb />, {
      initialEntries: ['/document-libraries/lib-unassigned'],
      preloadedState: {
        documentAssets: {
          ...initialDocumentAssetsState,
          libraries: { 'lib-unassigned': libraryFixture({ library_id: 'lib-unassigned', project_id: null }) },
        },
      },
    });
    expect(libContainer.firstChild).toBeNull();

    const { container: setContainer } = renderWithProviders(<Breadcrumb />, {
      initialEntries: ['/document-sets/set-1'],
    });
    expect(setContainer.firstChild).toBeNull();
  });

  it('renders originating project breadcrumb on a project-scoped document set route', () => {
    renderWithProviders(<Breadcrumb />, {
      initialEntries: ['/document-sets/set-1?project_id=proj-p'],
      preloadedState: {
        projects: {
          items: { 'proj-p': { ...projectDomainFixture, id: 'proj-p', name: 'Project P' } },
          selectedProjectId: null,
          loading: false,
          error: null,
        },
      },
    });
    expect(screen.getByRole('link', { name: 'Projects' })).toHaveAttribute('href', '/projects');
    expect(screen.getByRole('link', { name: 'Project P' })).toHaveAttribute('href', '/projects/proj-p');
  });
});
