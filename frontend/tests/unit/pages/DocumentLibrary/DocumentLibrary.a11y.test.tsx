import type React from 'react';
import { describe, expect, it } from 'vitest';
import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Routes, Route } from 'react-router-dom';
import { http, HttpResponse } from 'msw';
import { renderWithProviders } from '../../../utils/renderWithProviders';
import { DocumentLibrary } from '@/pages/DocumentLibrary';
import { THEME_STORAGE_KEY, THEMES } from '@/config';
import { useTheme } from '@/hooks';
import { server } from '../../../mocks/server';
import {
  agentGraphOnlyFixture,
  agentMixedPartialFixture,
  libraryFixture,
  libraryMemberFixture,
} from '../../../mocks/fixtures/documentAssets.fixture';

function ThemeProbe(): React.JSX.Element {
  const { theme, isDarkMode } = useTheme();
  return <span data-testid="active-theme">{`${theme}:${String(isDarkMode)}`}</span>;
}

describe('Document asset pages tokens, localization, and accessibility', () => {
  it('supports arrow-key tab navigation, live announcements, semantic tables, and unique heading IDs across turns', async () => {
    const user = userEvent.setup();
    let call = 0;

    server.use(
      http.get('/api/document-libraries/lib-1', () => HttpResponse.json(libraryFixture())),
      http.get('/api/document-libraries/lib-1/document-sets', () =>
        HttpResponse.json({ document_sets: [libraryMemberFixture()] })
      ),
      http.post('/api/retrieval/agent/search', () => {
        call += 1;
        return HttpResponse.json({ query_id: `q-${call}`, status: 'pending' }, { status: 202 });
      }),
      http.get('/api/retrieval/agent/search/result/:queryId', () =>
        HttpResponse.json(agentMixedPartialFixture({
          additional_info: {
            ...agentMixedPartialFixture().additional_info,
            graph_evidence: agentGraphOnlyFixture().additional_info.graph_evidence,
          },
        }))
      )
    );

    renderWithProviders(
      <Routes>
        <Route path="/document-libraries/:library_id" element={<DocumentLibrary />} />
      </Routes>,
      { initialEntries: ['/document-libraries/lib-1?project_id=proj-1'] }
    );

    expect(await screen.findByRole('heading', { name: 'Support Library' })).toBeInTheDocument();

    const overviewTab = screen.getByRole('tab', { name: 'Overview' });
    const chatTab = screen.getByRole('tab', { name: 'Chat' });
    await user.click(overviewTab);
    await user.keyboard('{ArrowRight}');
    expect(chatTab).toHaveAttribute('aria-selected', 'true');

    const composer = screen.getByRole('textbox', { name: /Ask a question/i });
    const sendButton = screen.getByRole('button', { name: 'Send' });

    await user.type(composer, 'First question');
    await user.click(sendButton);
    await screen.findAllByText('Two clauses mention termination; the path search was cut short.');

    await user.type(composer, 'Second question');
    await user.click(sendButton);
    expect(await screen.findAllByText('Two clauses mention termination; the path search was cut short.')).toHaveLength(2);

    const liveRegion = screen.getByText('Answer ready.');
    expect(liveRegion).toHaveAttribute('aria-live', 'polite');
    expect(liveRegion).toHaveAttribute('aria-atomic', 'true');

    const sourceToggles = screen.getAllByRole('button', { name: /Sources/i });
    await user.click(sourceToggles[0]!);
    await user.click(sourceToggles[1]!);

    const vectorRegions = screen.getAllByRole('region', { name: 'Vector results' });
    expect(vectorRegions).toHaveLength(2);
    const ids = vectorRegions.map((el) => el.getAttribute('aria-labelledby'));
    expect(new Set(ids).size).toBe(2);

    const table = within(vectorRegions[0]!).getByRole('table');
    const colHeaders = within(table).getAllByRole('columnheader');
    expect(colHeaders.map((th) => th.textContent)).toEqual(['Document ID', 'Score', 'Excerpt']);
    for (const th of colHeaders) {
      expect(th).toHaveAttribute('scope', 'col');
    }

    await user.click(chatTab);
    await user.keyboard('{ArrowLeft}');
    expect(overviewTab).toHaveAttribute('aria-selected', 'true');
  });

  it('propagates stored dark and light theme modes to the library page', async () => {
    server.use(
      http.get('/api/document-libraries/lib-1', () => HttpResponse.json(libraryFixture())),
      http.get('/api/document-libraries/lib-1/document-sets', () =>
        HttpResponse.json({ document_sets: [] })
      )
    );

    localStorage.setItem(THEME_STORAGE_KEY, THEMES.DARK);
    const { unmount } = renderWithProviders(
      <>
        <ThemeProbe />
        <Routes>
          <Route path="/document-libraries/:library_id" element={<DocumentLibrary />} />
        </Routes>
      </>,
      { initialEntries: ['/document-libraries/lib-1?project_id=proj-1'] }
    );
    expect(await screen.findByRole('heading', { name: 'Support Library' })).toBeInTheDocument();
    expect(screen.getByTestId('active-theme')).toHaveTextContent(`${THEMES.DARK}:true`);
    unmount();

    localStorage.setItem(THEME_STORAGE_KEY, THEMES.LIGHT);
    renderWithProviders(
      <>
        <ThemeProbe />
        <Routes>
          <Route path="/document-libraries/:library_id" element={<DocumentLibrary />} />
        </Routes>
      </>,
      { initialEntries: ['/document-libraries/lib-1?project_id=proj-1'] }
    );
    expect(await screen.findByRole('heading', { name: 'Support Library' })).toBeInTheDocument();
    expect(screen.getByTestId('active-theme')).toHaveTextContent(`${THEMES.LIGHT}:false`);
    localStorage.removeItem(THEME_STORAGE_KEY);
  });
});
