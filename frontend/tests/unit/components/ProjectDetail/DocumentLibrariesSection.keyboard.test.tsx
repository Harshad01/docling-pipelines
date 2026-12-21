import { describe, expect, it } from 'vitest';
import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { renderWithProviders } from '../../../utils/renderWithProviders';
import { DocumentLibrariesSection } from '@/components/ProjectDetail/DocumentLibrariesSection';
import { server } from '../../../mocks/server';
import { libraryFixture } from '../../../mocks/fixtures/documentAssets.fixture';

function pagedLibraries() {
  return http.get('/api/document-libraries', ({ request }) => {
    const offset = new URL(request.url).searchParams.get('offset');
    if (offset === '20') {
      return HttpResponse.json([libraryFixture({ library_id: 'lib-21', name: 'Page 2 Lib' })]);
    }
    return HttpResponse.json(
      Array.from({ length: 20 }, (_, i) =>
        libraryFixture({ library_id: `lib-${i + 1}`, name: `Lib ${i + 1}` })
      )
    );
  });
}

describe('DocumentLibrariesSection keyboard operation', () => {
  it('reaches Refresh, library links, and pagination by Tab, each with an accessible name', async () => {
    const user = userEvent.setup();
    server.use(pagedLibraries());
    renderWithProviders(<DocumentLibrariesSection projectId="proj-1" />);
    await screen.findByRole('link', { name: 'Lib 1' });

    const targets = [
      screen.getByRole('button', { name: 'Refresh document libraries' }),
      screen.getByRole('link', { name: 'Lib 1' }),
      screen.getByRole('button', { name: 'Next page' }),
    ];
    const reached = new Set<Element | null>();
    for (let step = 0; step < 60; step += 1) {
      await user.tab();
      reached.add(document.activeElement);
    }
    for (const target of targets) {
      expect(reached.has(target)).toBe(true);
    }
  });

  it('pages forward and back with Enter on the pagination buttons', async () => {
    const user = userEvent.setup();
    server.use(pagedLibraries());
    renderWithProviders(<DocumentLibrariesSection projectId="proj-1" />);
    await screen.findByRole('link', { name: 'Lib 1' });

    screen.getByRole('button', { name: 'Next page' }).focus();
    await user.keyboard('{Enter}');
    expect(await screen.findByRole('link', { name: 'Page 2 Lib' })).toBeInTheDocument();

    screen.getByRole('button', { name: 'Previous page' }).focus();
    await user.keyboard('{Enter}');
    expect(await screen.findByRole('link', { name: 'Lib 1' })).toBeInTheDocument();
  });
});
