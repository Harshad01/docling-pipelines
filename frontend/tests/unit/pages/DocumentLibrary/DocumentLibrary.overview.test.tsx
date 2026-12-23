import { describe, it, expect } from 'vitest';
import { screen, fireEvent, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Routes, Route } from 'react-router-dom';
import { http, HttpResponse } from 'msw';
import { renderWithProviders } from '../../../utils/renderWithProviders';
import { DocumentLibrary } from '@/pages/DocumentLibrary';
import { server } from '../../../mocks/server';
import {
  documentSetFixture,
  libraryFixture,
  libraryMemberFixture,
} from '../../../mocks/fixtures/documentAssets.fixture';

function renderLibrary(entry = '/document-libraries/lib-1?project_id=proj-1') {
  return renderWithProviders(
    <Routes>
      <Route path="/document-libraries/:library_id" element={<DocumentLibrary />} />
    </Routes>,
    { initialEntries: [entry] }
  );
}

describe('DocumentLibrary Overview and membership dialogs', () => {
  it('renders read-only library details and member links with project context', async () => {
    server.use(
      http.get('/api/document-libraries/lib-1', () =>
        HttpResponse.json(libraryFixture({
          library_id: 'lib-1',
          name: 'Support Library',
          description: null,
          purpose: 'Support QA',
          created_by: 'jane.doe',
          project_id: 'proj-1',
        }))
      ),
      http.get('/api/document-libraries/lib-1/document-sets', () =>
        HttpResponse.json({
          document_sets: [
            libraryMemberFixture({ id: 'set-1', name: 'Support Set', is_derivative_available: true }),
            libraryMemberFixture({ id: 'set-2', name: 'Pending Set', is_derivative_available: false }),
          ],
        })
      )
    );

    renderLibrary();
    expect(await screen.findByText('Support QA')).toBeInTheDocument();
    expect(screen.getByText('Not provided')).toBeInTheDocument();
    expect(screen.getByText('jane.doe')).toBeInTheDocument();

    const setLink = await screen.findByRole('link', { name: 'Support Set' });
    expect(setLink).toHaveAttribute('href', '/document-sets/set-1?project_id=proj-1');
    expect(screen.getByText('Available')).toBeInTheDocument();
    expect(screen.getByText('Unavailable')).toBeInTheDocument();
  });

  it('shows empty state on Overview and no-sets message on Chat when library has zero sets', async () => {
    const user = userEvent.setup();
    server.use(
      http.get('/api/document-libraries/lib-1', () =>
        HttpResponse.json(libraryFixture({ document_set_ids: [] }))
      ),
      http.get('/api/document-libraries/lib-1/document-sets', () =>
        HttpResponse.json({ document_sets: [] })
      )
    );

    renderLibrary();
    expect(await screen.findByRole('heading', { name: 'No document sets in this library' })).toBeInTheDocument();

    const overviewTab = screen.getByRole('tab', { name: 'Overview' });
    await user.click(overviewTab);
    await user.keyboard('{ArrowRight}');
    const chatTab = screen.getByRole('tab', { name: 'Chat' });
    expect(chatTab).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByText('There are no document sets in this library to query.')).toBeInTheDocument();
  });

  it('shows membership load error with retry instead of an empty state', async () => {
    let calls = 0;
    server.use(
      http.get('/api/document-libraries/lib-1', () =>
        HttpResponse.json(libraryFixture())
      ),
      http.get('/api/document-libraries/lib-1/document-sets', () => {
        calls += 1;
        if (calls === 1) {
          return HttpResponse.json({ detail: 'Server error' }, { status: 500 });
        }
        return HttpResponse.json({ document_sets: [libraryMemberFixture()] });
      })
    );

    renderLibrary();
    expect(await screen.findByText('Failed to load document sets')).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'No document sets in this library' })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await screen.findByRole('link', { name: 'Support Set' })).toBeInTheDocument();
  });

  it('adds selected eligible sets via one bulk PUT, excludes existing members, and restores focus', async () => {
    const user = userEvent.setup();
    let capturedProjectId: string | null = null;
    let putQueryIds: string | null = null;
    let memberVersion = 0;

    server.use(
      http.get('/api/document-libraries/lib-1', () =>
        HttpResponse.json(libraryFixture({ document_set_ids: ['set-1'] }))
      ),
      http.get('/api/document-libraries/lib-1/document-sets', () =>
        HttpResponse.json({
          document_sets: memberVersion === 0
            ? [libraryMemberFixture({ id: 'set-1', name: 'Existing Set' })]
            : [
                libraryMemberFixture({ id: 'set-1', name: 'Existing Set' }),
                libraryMemberFixture({ id: 'set-2', name: 'Candidate A', is_derivative_available: false }),
              ],
        })
      ),
      http.get('/api/document-sets', ({ request }) => {
        capturedProjectId = new URL(request.url).searchParams.get('project_id');
        return HttpResponse.json({
          items: [
            documentSetFixture({ id: 'set-1', name: 'Existing Set' }),
            documentSetFixture({ id: 'set-2', name: 'Candidate A' }),
          ],
          total: 2,
          limit: 20,
          offset: 0,
        });
      }),
      http.put('/api/document-libraries/lib-1/document-sets', ({ request }) => {
        putQueryIds = new URL(request.url).searchParams.get('document_sets_ids');
        memberVersion = 1;
        return new HttpResponse(null, { status: 204 });
      })
    );

    renderLibrary();
    expect(await screen.findByRole('link', { name: 'Existing Set' })).toBeInTheDocument();

    const addTrigger = screen.getByRole('button', { name: 'Add document sets' });
    await user.click(addTrigger);

    const dialog = await screen.findByRole('dialog', { name: 'Add document sets' });
    expect(within(dialog).queryByText('Existing Set')).not.toBeInTheDocument();
    const confirmAdd = within(dialog).getByRole('button', { name: 'Add' });
    expect(confirmAdd).toBeDisabled();

    const checkbox = await within(dialog).findByRole('checkbox', { name: /Candidate A/i });
    expect(capturedProjectId).toBe('proj-1');
    await user.click(checkbox);
    expect(confirmAdd).toBeEnabled();

    await user.click(confirmAdd);
    await waitFor(() => {
      expect(putQueryIds).toBe('set-2');
      expect(screen.queryByRole('dialog', { name: 'Add document sets' })).not.toBeInTheDocument();
    });
    expect(await screen.findByRole('link', { name: 'Candidate A' })).toBeInTheDocument();
    await waitFor(() => {
      expect(addTrigger).toHaveFocus();
    });
  });

  it('traps keyboard focus inside the Add dialog and restores focus on cancel', async () => {
    const user = userEvent.setup();
    server.use(
      http.get('/api/document-libraries/lib-1', () => HttpResponse.json(libraryFixture())),
      http.get('/api/document-libraries/lib-1/document-sets', () =>
        HttpResponse.json({ document_sets: [libraryMemberFixture({ id: 'set-1', name: 'Existing Set' })] })
      ),
      http.get('/api/document-sets', () =>
        HttpResponse.json({
          items: [documentSetFixture({ id: 'set-2', name: 'Candidate Trap' })],
          total: 1,
          limit: 20,
          offset: 0,
        })
      )
    );

    renderLibrary();
    expect(await screen.findByRole('link', { name: 'Existing Set' })).toBeInTheDocument();

    const addTrigger = screen.getByRole('button', { name: 'Add document sets' });
    await user.click(addTrigger);

    const dialog = await screen.findByRole('dialog', { name: 'Add document sets' });
    const checkbox = await within(dialog).findByRole('checkbox', { name: /Candidate Trap/i });
    checkbox.focus();
    expect(dialog.contains(document.activeElement)).toBe(true);

    for (let step = 0; step < 6; step += 1) {
      await user.tab();
      expect(dialog.contains(document.activeElement)).toBe(true);
    }

    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    await waitFor(() => {
      expect(screen.queryByRole('dialog', { name: 'Add document sets' })).not.toBeInTheDocument();
      expect(addTrigger).toHaveFocus();
    });
  });

  it('keeps add dialog open with error and preserves membership when PUT fails', async () => {
    const user = userEvent.setup();
    server.use(
      http.get('/api/document-libraries/lib-1', () => HttpResponse.json(libraryFixture())),
      http.get('/api/document-libraries/lib-1/document-sets', () =>
        HttpResponse.json({ document_sets: [libraryMemberFixture({ id: 'set-1', name: 'Existing Set' })] })
      ),
      http.get('/api/document-sets', () =>
        HttpResponse.json({
          items: [documentSetFixture({ id: 'set-2', name: 'Candidate B' })],
          total: 1,
          limit: 20,
          offset: 0,
        })
      ),
      http.put('/api/document-libraries/lib-1/document-sets', () =>
        HttpResponse.json({ detail: 'Cannot add mismatched project set' }, { status: 400 })
      )
    );

    renderLibrary();
    expect(await screen.findByRole('link', { name: 'Existing Set' })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Add document sets' }));
    const dialog = await screen.findByRole('dialog', { name: 'Add document sets' });
    await user.click(await within(dialog).findByRole('checkbox', { name: /Candidate B/i }));
    await user.click(within(dialog).getByRole('button', { name: 'Add' }));

    expect(await within(dialog).findByText('Cannot add mismatched project set')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Existing Set' })).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Candidate B' })).not.toBeInTheDocument();
  });

  it('restores focus to the remove button when canceling removal', async () => {
    const user = userEvent.setup();
    server.use(
      http.get('/api/document-libraries/lib-1', () => HttpResponse.json(libraryFixture())),
      http.get('/api/document-libraries/lib-1/document-sets', () =>
        HttpResponse.json({ document_sets: [libraryMemberFixture({ id: 'set-1', name: 'Support Set' })] })
      )
    );

    renderLibrary();
    expect(await screen.findByRole('link', { name: 'Support Set' })).toBeInTheDocument();

    const removeButton = screen.getByRole('button', { name: 'Remove Support Set' });
    await user.click(removeButton);
    const dialog = await screen.findByRole('dialog');
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }));

    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
      expect(removeButton).toHaveFocus();
    });
  });

  it('confirms membership removal, handles failure without removing row, removes on 204, and restores focus', async () => {
    const user = userEvent.setup();
    let deleteAttempt = 0;
    let deletedIds: string | null = null;
    let removed = false;

    server.use(
      http.get('/api/document-libraries/lib-1', () => HttpResponse.json(libraryFixture())),
      http.get('/api/document-libraries/lib-1/document-sets', () =>
        HttpResponse.json({
          document_sets: removed ? [] : [libraryMemberFixture({ id: 'set-1', name: 'Support Set' })],
        })
      ),
      http.delete('/api/document-libraries/lib-1/document-sets', ({ request }) => {
        deleteAttempt += 1;
        deletedIds = new URL(request.url).searchParams.get('document_sets_ids');
        if (deleteAttempt === 1) {
          return HttpResponse.json({ detail: 'Removal failed' }, { status: 500 });
        }
        removed = true;
        return new HttpResponse(null, { status: 204 });
      })
    );

    renderLibrary();
    expect(await screen.findByRole('link', { name: 'Support Set' })).toBeInTheDocument();
    const addTrigger = screen.getByRole('button', { name: 'Add document sets' });

    await user.click(screen.getByRole('button', { name: 'Remove Support Set' }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('Remove document set')).toBeInTheDocument();
    expect(within(dialog).getByText(/remains stored/i)).toBeInTheDocument();

    await user.click(within(dialog).getByRole('button', { name: 'Remove' }));
    expect(await within(dialog).findByText('Removal failed')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Support Set' })).toBeInTheDocument();

    await user.click(within(dialog).getByRole('button', { name: 'Remove' }));
    await waitFor(() => {
      expect(deletedIds).toBe('set-1');
      expect(screen.queryByRole('link', { name: 'Support Set' })).not.toBeInTheDocument();
      expect(addTrigger).toHaveFocus();
    });
  });

  it('keeps pagination reachable when all sets on the first candidate page are already members', async () => {
    server.use(
      http.get('/api/document-libraries/lib-1', () => HttpResponse.json(libraryFixture())),
      http.get('/api/document-libraries/lib-1/document-sets', () =>
        HttpResponse.json({
          document_sets: Array.from({ length: 20 }, (_, i) =>
            libraryMemberFixture({ id: `set-${i + 1}`, name: `Member ${i + 1}` })
          ),
        })
      ),
      http.get('/api/document-sets', ({ request }) => {
        const offset = new URL(request.url).searchParams.get('offset');
        if (offset === '20') {
          return HttpResponse.json({
            items: [documentSetFixture({ id: 'set-21', name: 'Page Two Candidate' })],
            total: 1,
            limit: 20,
            offset: 20,
          });
        }
        return HttpResponse.json({
          items: Array.from({ length: 20 }, (_, i) =>
            documentSetFixture({ id: `set-${i + 1}`, name: `Member ${i + 1}` })
          ),
          total: 20,
          limit: 20,
          offset: 0,
        });
      })
    );

    renderLibrary();
    expect(await screen.findByText('Member 1')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Add document sets' }));
    const dialog = await screen.findByRole('dialog', { name: 'Add document sets' });
    expect(await within(dialog).findByText('All document sets on this page are already in this library.')).toBeInTheDocument();

    fireEvent.click(within(dialog).getByRole('button', { name: 'Next page' }));
    expect(await within(dialog).findByRole('checkbox', { name: /Page Two Candidate/i })).toBeInTheDocument();
  }, 15000);
});
