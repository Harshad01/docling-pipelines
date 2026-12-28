import { describe, expect, it } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Routes, Route } from 'react-router-dom';
import { http, HttpResponse } from 'msw';
import { renderWithProviders } from '../../../utils/renderWithProviders';
import { DocumentLibrary } from '@/pages/DocumentLibrary';
import { server } from '../../../mocks/server';
import {
  agentMixedPartialFixture,
  documentSetFixture,
  libraryFixture,
  libraryMemberFixture,
} from '../../../mocks/fixtures/documentAssets.fixture';

type User = ReturnType<typeof userEvent.setup>;

function renderLibrary() {
  return renderWithProviders(
    <Routes>
      <Route path="/document-libraries/:library_id" element={<DocumentLibrary />} />
    </Routes>,
    { initialEntries: ['/document-libraries/lib-1?project_id=proj-1'] }
  );
}

function useLibraryHandlers(members = [libraryMemberFixture({ id: 'set-1', name: 'Support Set' })]) {
  server.use(
    http.get('/api/document-libraries/lib-1', () => HttpResponse.json(libraryFixture())),
    http.get('/api/document-libraries/lib-1/document-sets', () =>
      HttpResponse.json({ document_sets: members })
    ),
    http.get('/api/document-sets', () =>
      HttpResponse.json({
        items: [documentSetFixture({ id: 'set-2', name: 'Candidate Set' })],
        total: 1,
        limit: 20,
        offset: 0,
      })
    )
  );
}

async function askQuestion(user: User, question: string): Promise<void> {
  await user.click(screen.getByRole('tab', { name: 'Chat' }));
  await user.type(screen.getByRole('textbox', { name: /Ask a question/i }), question);
  await user.click(screen.getByRole('button', { name: 'Send' }));
}

describe('DocumentLibrary keyboard operation', () => {
  it('closes the Add dialog with Escape and returns focus to its trigger', async () => {
    const user = userEvent.setup();
    useLibraryHandlers();
    renderLibrary();
    await screen.findByRole('link', { name: 'Support Set' });

    const addTrigger = screen.getByRole('button', { name: 'Add document sets' });
    await user.click(addTrigger);
    await screen.findByRole('dialog', { name: 'Add document sets' });

    await user.keyboard('{Escape}');

    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
      expect(addTrigger).toHaveFocus();
    });
  });

  it('closes the Remove dialog with Escape, keeps the member, and returns focus to its trigger', async () => {
    const user = userEvent.setup();
    useLibraryHandlers();
    renderLibrary();
    await screen.findByRole('link', { name: 'Support Set' });

    const removeTrigger = screen.getByRole('button', { name: 'Remove Support Set' });
    await user.click(removeTrigger);
    const dialog = await screen.findByRole('dialog');
    // Focus starts on the header close button, whose tooltip takes the first Escape.
    within(dialog).getByRole('button', { name: 'Cancel' }).focus();

    await user.keyboard('{Escape}');

    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
      expect(removeTrigger).toHaveFocus();
    });
    expect(screen.getByRole('link', { name: 'Support Set' })).toBeInTheDocument();
  });

  it('keeps Add disabled until a set is selected and enables it from the keyboard', async () => {
    const user = userEvent.setup();
    useLibraryHandlers();
    renderLibrary();
    await screen.findByRole('link', { name: 'Support Set' });

    await user.click(screen.getByRole('button', { name: 'Add document sets' }));
    const dialog = await screen.findByRole('dialog', { name: 'Add document sets' });
    const confirmAdd = within(dialog).getByRole('button', { name: 'Add' });
    expect(confirmAdd).toBeDisabled();

    const candidate = await within(dialog).findByRole('checkbox', { name: /Candidate Set/i });
    candidate.focus();
    await user.keyboard(' ');

    expect(candidate).toBeChecked();
    expect(confirmAdd).toBeEnabled();
  });

  it('opens the Remove dialog from the keyboard and moves focus into it', async () => {
    const user = userEvent.setup();
    useLibraryHandlers();
    renderLibrary();
    await screen.findByRole('link', { name: 'Support Set' });

    screen.getByRole('button', { name: 'Remove Support Set' }).focus();
    await user.keyboard('{Enter}');

    const dialog = await screen.findByRole('dialog');
    await waitFor(() => expect(dialog.contains(document.activeElement)).toBe(true));
  });

  it('labels the member table columns and every remove control with the set name', async () => {
    useLibraryHandlers([
      libraryMemberFixture({ id: 'set-1', name: 'Support Set' }),
      libraryMemberFixture({ id: 'set-2', name: 'Pending Set' }),
    ]);
    renderLibrary();
    await screen.findByRole('link', { name: 'Support Set' });

    const table = screen.getByRole('table');
    const headers = within(table).getAllByRole('columnheader');
    expect(headers.length).toBeGreaterThan(0);
    for (const header of headers) {
      expect(header.textContent?.trim()).toBeTruthy();
    }
    expect(screen.getByRole('button', { name: 'Remove Support Set' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Remove Pending Set' })).toBeInTheDocument();
  });

  it('reaches the chat composer and Send button by Tab without a focus trap', async () => {
    const user = userEvent.setup();
    useLibraryHandlers();
    renderLibrary();
    await screen.findByRole('link', { name: 'Support Set' });
    await user.click(screen.getByRole('tab', { name: 'Chat' }));

    const composer = screen.getByRole('textbox', { name: /Ask a question/i });
    const send = screen.getByRole('button', { name: 'Send' });
    composer.focus();
    await user.type(composer, 'Where does focus go?');

    const visited = new Set<Element | null>();
    for (let step = 0; step < 8; step += 1) {
      await user.tab();
      visited.add(document.activeElement);
    }
    expect(visited.has(send)).toBe(true);
    expect(visited.size).toBeGreaterThan(1);
  });

  it('toggles the Sources disclosure with Enter and Space and keeps aria-expanded in step', async () => {
    const user = userEvent.setup();
    useLibraryHandlers();
    server.use(
      http.post('/api/retrieval/agent/search', () =>
        HttpResponse.json({ query_id: 'q-1', status: 'pending' }, { status: 202 })
      ),
      http.get('/api/retrieval/agent/search/result/:queryId', () =>
        HttpResponse.json(agentMixedPartialFixture())
      )
    );
    renderLibrary();
    await screen.findByRole('link', { name: 'Support Set' });
    await askQuestion(user, 'Termination clauses?');

    const toggle = await screen.findByRole('button', { name: /Sources/i });
    expect(toggle).toHaveAttribute('aria-expanded', 'false');

    toggle.focus();
    await user.keyboard('{Enter}');
    expect(toggle).toHaveAttribute('aria-expanded', 'true');

    await user.keyboard(' ');
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
  });

  it('retries a failed member load by keyboard', async () => {
    const user = userEvent.setup();
    let calls = 0;
    server.use(
      http.get('/api/document-libraries/lib-1', () => HttpResponse.json(libraryFixture())),
      http.get('/api/document-libraries/lib-1/document-sets', () => {
        calls += 1;
        if (calls === 1) {
          return HttpResponse.json({ detail: 'Server error' }, { status: 500 });
        }
        return HttpResponse.json({ document_sets: [libraryMemberFixture()] });
      })
    );
    renderLibrary();
    await screen.findByText('Failed to load document sets');

    const retry = screen.getByRole('button', { name: 'Retry' });
    retry.focus();
    expect(retry).toHaveFocus();
    await user.keyboard('{Enter}');

    expect(await screen.findByRole('link', { name: 'Support Set' })).toBeInTheDocument();
  });
});
