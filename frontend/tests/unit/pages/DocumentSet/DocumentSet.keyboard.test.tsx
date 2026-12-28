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

    expect(await screen.findByRole('heading', { level: 1, name: 'Support Set' })).toBeInTheDocument();
    expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1);

    expect(screen.getByRole('region', { name: 'Provenance' })).toBeInTheDocument();
    expect(screen.getByRole('region', { name: 'Data card' })).toBeInTheDocument();
    const outputs = screen.getByRole('region', { name: 'Outputs' });
    expect(screen.getByRole('region', { name: 'Containing libraries' })).toBeInTheDocument();

    await within(outputs).findAllByRole('row');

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

    const flowLink = await screen.findByRole('link', { name: 'support-ingest' });
    const runLink = screen.getByRole('link', { name: 'run-1' });
    const libLink = screen.getByRole('link', { name: 'Support Lib A' });

    expect(flowLink.compareDocumentPosition(runLink) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(runLink.compareDocumentPosition(libLink) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

    await user.tab();
    expect(document.activeElement).toBe(flowLink);

    await user.tab();
    expect(document.activeElement).toBe(runLink);

    await user.tab();
    expect(document.activeElement).toBe(libLink);

    await user.tab();
    expect(document.activeElement).not.toBe(libLink);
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
