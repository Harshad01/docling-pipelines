import { describe, expect, it } from 'vitest';
import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Routes, Route } from 'react-router-dom';
import { http, HttpResponse } from 'msw';
import { renderWithProviders } from '../../../utils/renderWithProviders';
import { DocumentSet } from '@/pages/DocumentSet';
import { server } from '../../../mocks/server';
import {
  dataCardFixture,
  documentSetFixture,
  libraryFixture,
  producerFlowHandler,
  setDerivativesFixture,
} from '../../../mocks/fixtures/documentAssets.fixture';

function renderSet() {
  return renderWithProviders(
    <Routes>
      <Route path="/document-sets/:document_set_id" element={<DocumentSet />} />
    </Routes>,
    { initialEntries: ['/document-sets/set-1?project_id=proj-1'] }
  );
}

function useSetHandlers(derivatives: () => Response | Promise<Response>) {
  server.use(
    http.get('/api/document-sets/set-1', () => HttpResponse.json(documentSetFixture())),
    http.get('/api/document-sets/set-1/data-card', () => HttpResponse.json(dataCardFixture())),
    producerFlowHandler('proj-1'),
    http.get('/api/document-sets/set-1/derivatives', derivatives),
    http.get('/api/document-sets/set-1/document-libraries', () =>
      HttpResponse.json([libraryFixture({ library_id: 'lib-1', name: 'Support Lib A', project_id: 'proj-1' })])
    )
  );
}

describe('DocumentSet keyboard and semantic structure', () => {
  it('names the page heading, region headings, outputs columns, and links', async () => {
    useSetHandlers(() => HttpResponse.json(setDerivativesFixture()));
    renderSet();

    const outputs = await screen.findByRole('region', { name: 'Outputs' });
    await within(outputs).findAllByRole('row');

    expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1);
    expect(screen.getByRole('heading', { level: 1, name: 'Support Set' })).toBeInTheDocument();

    const headers = within(outputs).getAllByRole('columnheader');
    expect(headers.length).toBeGreaterThan(0);
    for (const header of headers) {
      expect(header.textContent?.trim()).toBeTruthy();
    }

    for (const link of screen.getAllByRole('link')) {
      expect(link).toHaveAccessibleName();
    }
    expect(screen.getByRole('link', { name: 'Support Lib A' })).toBeInTheDocument();
  });

  it('walks links in document order with Tab and never traps focus', async () => {
    const user = userEvent.setup();
    useSetHandlers(() => HttpResponse.json(setDerivativesFixture()));
    renderSet();
    await screen.findByRole('link', { name: 'Support Lib A' });

    const visited: Element[] = [];
    for (let step = 0; step < 12; step += 1) {
      await user.tab();
      visited.push(document.activeElement as Element);
    }

    expect(new Set(visited).size).toBeGreaterThan(2);
    expect(visited).toContain(screen.getByRole('link', { name: 'Support Lib A' }));
  });

  it('reaches Retry by keyboard after an Outputs failure and recovers on Enter', async () => {
    const user = userEvent.setup();
    let attempts = 0;
    useSetHandlers(() => {
      attempts += 1;
      return attempts === 1
        ? HttpResponse.json({ detail: 'Outputs failed' }, { status: 500 })
        : HttpResponse.json(setDerivativesFixture({ vector_stores: [], graph_stores: [], conflicts: [] }));
    });
    renderSet();

    const outputs = await screen.findByRole('region', { name: 'Outputs' });
    await within(outputs).findByText('Failed to load outputs');
    const retry = within(outputs).getByRole('button', { name: 'Retry' });

    for (let step = 0; step < 30 && document.activeElement !== retry; step += 1) {
      await user.tab();
    }
    expect(retry).toHaveFocus();

    await user.keyboard('{Enter}');
    expect(await within(outputs).findByText('No derivative outputs recorded.')).toBeInTheDocument();
  });
});
