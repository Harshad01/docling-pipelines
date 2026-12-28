import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Routes, Route } from 'react-router-dom';
import { http, HttpResponse } from 'msw';
import { renderWithProviders } from '../../../utils/renderWithProviders';
import { DocumentLibrary } from '@/pages/DocumentLibrary';
import { configureApiClient, resetAuthRedirectLatch } from '@/services/api/client';
import { server } from '../../../mocks/server';
import {
  agentGraphOnlyFixture,
  documentSetFixture,
  libraryFixture,
  libraryMemberFixture,
} from '../../../mocks/fixtures/documentAssets.fixture';
import { authStateFixture } from '../../../mocks/fixtures/store.fixture';

type RenderOptions = NonNullable<Parameters<typeof renderWithProviders>[1]>;

interface CapturedRequest {
  readonly method: string;
  readonly authorization: string | null;
  readonly csrf: string | null;
}

function renderLibrary(preloadedState?: RenderOptions['preloadedState']) {
  const result = renderWithProviders(
    <Routes>
      <Route path="/document-libraries/:library_id" element={<DocumentLibrary />} />
    </Routes>,
    { initialEntries: ['/document-libraries/lib-1?project_id=proj-1'], preloadedState }
  );
  configureApiClient({ store: result.store });
  return result;
}

function recordRequests(captured: CapturedRequest[]): void {
  server.events.on('request:start', ({ request }) => {
    if (!new URL(request.url).pathname.startsWith('/api/')) { return; }
    captured.push({
      method: request.method,
      authorization: request.headers.get('Authorization'),
      csrf: request.headers.get('X-Requested-With'),
    });
  });
}

function useLibraryAndAgentHandlers(): void {
  server.use(
    http.get('/api/document-libraries/lib-1', () => HttpResponse.json(libraryFixture())),
    http.get('/api/document-libraries/lib-1/document-sets', () =>
      HttpResponse.json({ document_sets: [libraryMemberFixture({ id: 'set-1', name: 'Support Set' })] })
    ),
    http.post('/api/retrieval/agent/search', () =>
      HttpResponse.json({ query_id: 'q-1', status: 'pending' }, { status: 202 })
    ),
    http.get('/api/retrieval/agent/search/result/q-1', () =>
      HttpResponse.json(agentGraphOnlyFixture({ generated_text: 'The agreement renews yearly.' }))
    )
  );
}

async function askQuestion(user: ReturnType<typeof userEvent.setup>): Promise<void> {
  await user.click(await screen.findByRole('tab', { name: 'Chat' }));
  await user.type(screen.getByRole('textbox', { name: /Ask a question/i }), 'When does it renew?');
  await user.click(screen.getByRole('button', { name: 'Send' }));
}

describe('DocumentLibrary under local single-user and cookie-session operation', () => {
  const mockAssign = vi.fn();

  beforeEach(() => {
    mockAssign.mockClear();
    resetAuthRedirectLatch();
    vi.stubGlobal('location', {
      ...window.location,
      pathname: '/ui/document-libraries/lib-1',
      search: '?project_id=proj-1',
      assign: mockAssign,
    });
  });

  afterEach(() => {
    server.events.removeAllListeners();
    vi.unstubAllGlobals();
    resetAuthRedirectLatch();
  });

  it('answers a question in local single-user mode without a sign-in step or a token', async () => {
    const user = userEvent.setup();
    const captured: CapturedRequest[] = [];
    recordRequests(captured);
    useLibraryAndAgentHandlers();

    const { store } = renderLibrary();
    await askQuestion(user);

    expect(await screen.findByText('The agreement renews yearly.', { selector: 'p' })).toBeInTheDocument();
    expect(store.getState().auth.authEnabled).toBe(false);
    expect(screen.queryByText('Sign in required')).not.toBeInTheDocument();
    expect(mockAssign).not.toHaveBeenCalled();
    expect(captured.length).toBeGreaterThanOrEqual(4);
    expect(captured.filter(({ authorization }) => authorization !== null)).toEqual([]);
  });

  it('answers a question for a cookie session with the CSRF header on the submit and no bearer token', async () => {
    const user = userEvent.setup();
    const captured: CapturedRequest[] = [];
    recordRequests(captured);
    useLibraryAndAgentHandlers();

    renderLibrary({ auth: authStateFixture({ username: 'alice', role: 'viewer' }) });
    await askQuestion(user);

    expect(await screen.findByText('The agreement renews yearly.', { selector: 'p' })).toBeInTheDocument();
    expect(captured.filter(({ authorization }) => authorization !== null)).toEqual([]);
    const submits = captured.filter(({ method }) => method === 'POST');
    expect(submits).toHaveLength(1);
    expect(submits[0]?.csrf).toBe('XMLHttpRequest');
  });

  it('keeps the confirmed members and the dialog open when adding is refused with 403', async () => {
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
        HttpResponse.json({ errors: [{ code: 'forbidden', message: 'Not allowed to change this library.' }] }, { status: 403 })
      )
    );

    const { store } = renderLibrary({ auth: authStateFixture({ username: 'vera', role: 'viewer' }) });
    await user.click(await screen.findByRole('button', { name: 'Add document sets' }));
    const dialog = await screen.findByRole('dialog', { name: 'Add document sets' });
    await user.click(await within(dialog).findByRole('checkbox', { name: /Candidate B/i }));
    await user.click(within(dialog).getByRole('button', { name: 'Add' }));

    expect(await within(dialog).findByText(/access denied|not allowed to change/i)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Existing Set' })).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Candidate B' })).not.toBeInTheDocument();
    expect(store.getState().auth.user?.username).toBe('vera');
  });
});
