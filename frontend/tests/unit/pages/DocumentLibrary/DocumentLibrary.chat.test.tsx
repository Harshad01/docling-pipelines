import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Routes, Route } from 'react-router-dom';
import { http, HttpResponse } from 'msw';
import { renderWithProviders } from '../../../utils/renderWithProviders';
import { DocumentLibrary } from '@/pages/DocumentLibrary';
import { apiClient, configureApiClient, resetAuthRedirectLatch } from '@/services/api/client';
import { clearSession } from '@/slices/authSlice';
import { server } from '../../../mocks/server';
import {
  agentGraphOnlyFixture,
  agentMixedPartialFixture,
  libraryFixture,
  libraryMemberFixture,
} from '../../../mocks/fixtures/documentAssets.fixture';
import { authStateFixture } from '../../../mocks/fixtures/store.fixture';

function setupLibraryHandlers(memberSets = [libraryMemberFixture()]): void {
  server.use(
    http.get('/api/document-libraries/lib-1', () => HttpResponse.json(libraryFixture())),
    http.get('/api/document-libraries/lib-1/document-sets', () =>
      HttpResponse.json({ document_sets: memberSets })
    )
  );
}

function renderLibrary(preloadedState?: NonNullable<Parameters<typeof renderWithProviders>[1]>['preloadedState']) {
  const result = renderWithProviders(
    <Routes>
      <Route path="/document-libraries/:library_id" element={<DocumentLibrary />} />
    </Routes>,
    {
      initialEntries: ['/document-libraries/lib-1?project_id=proj-1'],
      preloadedState,
    }
  );
  configureApiClient({ store: result.store });
  return result;
}

async function openChatTab(user: ReturnType<typeof userEvent.setup>): Promise<void> {
  expect(await screen.findByRole('heading', { name: 'Support Library' })).toBeInTheDocument();
  await user.click(screen.getByRole('tab', { name: 'Chat' }));
}

describe('DocumentLibrary Chat', () => {
  const originalLocation = window.location;
  const mockAssign = vi.fn();

  beforeEach(() => {
    mockAssign.mockClear();
    resetAuthRedirectLatch();
    delete (window as unknown as { location?: Location }).location;
    (window as unknown as { location: Location }).location = {
      ...originalLocation,
      pathname: '/ui/document-libraries/lib-1',
      search: '?project_id=proj-1',
      assign: mockAssign,
    } as Location;
  });

  afterEach(() => {
    (window as unknown as { location: Location }).location = originalLocation;
    resetAuthRedirectLatch();
  });

  it('submits cookie-authenticated question with X-Requested-With, polls 202 to 200, and keeps composer focus', async () => {
    const user = userEvent.setup();
    setupLibraryHandlers();

    let capturedBody: Record<string, unknown> | null = null;
    let capturedSubmitHeader: string | null = null;
    let capturedPollHeader: string | null = null;
    let pollCount = 0;

    server.use(
      http.post('/api/retrieval/agent/search', async ({ request }) => {
        capturedSubmitHeader = request.headers.get('X-Requested-With');
        capturedBody = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({ query_id: 'q-1', status: 'pending' }, { status: 202 });
      }),
      http.get('/api/retrieval/agent/search/result/q-1', ({ request }) => {
        capturedPollHeader = request.headers.get('X-Requested-With');
        pollCount += 1;
        if (pollCount === 1) {
          return HttpResponse.json({ query_id: 'q-1', status: 'pending' }, { status: 202 });
        }
        return HttpResponse.json(agentGraphOnlyFixture(), { status: 200 });
      })
    );

    expect(apiClient.defaults.withCredentials).toBe(true);
    renderLibrary();
    await openChatTab(user);

    const composer = screen.getByRole('textbox', { name: /Ask a question/i });
    const sendButton = screen.getByRole('button', { name: 'Send' });

    expect(sendButton).toBeDisabled();
    await user.type(composer, '   ');
    expect(sendButton).toBeDisabled();

    await user.clear(composer);
    await user.type(composer, 'When does the agreement renew?');
    expect(sendButton).toBeEnabled();

    await user.click(sendButton);
    expect(await screen.findByText('When does the agreement renew?')).toBeInTheDocument();
    expect(
      await screen.findByText('The supplier agreement renews on 1 January 2027.', { selector: 'p[class*="answerText"]' })
    ).toBeInTheDocument();

    expect(capturedSubmitHeader).toBe('XMLHttpRequest');
    expect(capturedPollHeader).toBe('XMLHttpRequest');
    expect(capturedBody).toEqual({
      document_library_id: 'lib-1',
      query: 'When does the agreement renew?',
    });
    expect(pollCount).toBe(2);
    expect(composer).toHaveFocus();
    expect(screen.getByText(/each question is independent/i)).toBeInTheDocument();
    expect(screen.getByText(/does not cancel server work/i)).toBeInTheDocument();
    expect(screen.getByText('Answer ready.')).toHaveAttribute('role', 'status');
  });

  it('keeps independent follow-up turns visible without sending history or conversation_id', async () => {
    const user = userEvent.setup();
    setupLibraryHandlers();
    const bodies: Array<Record<string, unknown>> = [];
    let nextId = 0;

    server.use(
      http.post('/api/retrieval/agent/search', async ({ request }) => {
        bodies.push((await request.json()) as Record<string, unknown>);
        nextId += 1;
        return HttpResponse.json({ query_id: `q-${nextId}`, status: 'pending' }, { status: 202 });
      }),
      http.get('/api/retrieval/agent/search/result/:queryId', ({ params }) =>
        HttpResponse.json(
          agentGraphOnlyFixture({
            generated_text: `Answer for ${String(params.queryId)}`,
          })
        )
      )
    );

    renderLibrary();
    await openChatTab(user);

    const composer = screen.getByRole('textbox', { name: /Ask a question/i });
    const sendButton = screen.getByRole('button', { name: 'Send' });

    await user.type(composer, 'First question');
    await user.click(sendButton);
    expect(await screen.findByText('Answer for q-1')).toBeInTheDocument();

    await user.type(composer, 'Second question');
    await user.click(sendButton);
    expect(await screen.findByText('Answer for q-2')).toBeInTheDocument();

    expect(screen.getByText('First question')).toBeInTheDocument();
    expect(screen.getByText('Answer for q-1')).toBeInTheDocument();
    expect(bodies).toEqual([
      { document_library_id: 'lib-1', query: 'First question' },
      { document_library_id: 'lib-1', query: 'Second question' },
    ]);
  });

  it('disables Send while a turn is pending and when the library has no document sets', async () => {
    const user = userEvent.setup();
    setupLibraryHandlers([]);

    renderLibrary();
    await openChatTab(user);

    expect(screen.getByText('There are no document sets in this library to query.')).toBeInTheDocument();
    const composer = screen.getByRole('textbox', { name: /Ask a question/i });
    await user.type(composer, 'Hello');
    expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled();
  });

  it('shows no-answer state only when text, vector results, and graph evidence are all absent', async () => {
    const user = userEvent.setup();
    setupLibraryHandlers();
    let call = 0;

    server.use(
      http.post('/api/retrieval/agent/search', () => {
        call += 1;
        return HttpResponse.json({ query_id: `q-${call}`, status: 'pending' }, { status: 202 });
      }),
      http.get('/api/retrieval/agent/search/result/q-1', () =>
        HttpResponse.json(
          agentGraphOnlyFixture({
            generated_text: null,
            results: [],
            additional_info: {
              ...agentGraphOnlyFixture().additional_info,
              graph_evidence: [],
              graph_coverage: {
                incomplete: true,
                reasons: ['unavailable'],
                calls: [],
              },
            },
          })
        )
      ),
      http.get('/api/retrieval/agent/search/result/q-2', () =>
        HttpResponse.json(
          agentGraphOnlyFixture({
            generated_text: null,
            results: [],
          })
        )
      )
    );

    renderLibrary();
    await openChatTab(user);
    const composer = screen.getByRole('textbox', { name: /Ask a question/i });
    const sendButton = screen.getByRole('button', { name: 'Send' });

    await user.type(composer, 'Empty result question');
    await user.click(sendButton);
    expect(await screen.findByText('No answer or supporting evidence was returned.')).toBeInTheDocument();
    expect(screen.getByText(/incomplete results/i)).toBeInTheDocument();
    expect(screen.getByText(/graph source unavailable/i)).toBeInTheDocument();

    await user.type(composer, 'Evidence only question');
    await user.click(sendButton);
    expect(await screen.findByText('Answer text is unavailable.')).toBeInTheDocument();
    expect(screen.getAllByText('No answer or supporting evidence was returned.')).toHaveLength(1);
  });

  it('shows incomplete notice with plain-text reasons for partial mixed responses', async () => {
    const user = userEvent.setup();
    setupLibraryHandlers();

    server.use(
      http.post('/api/retrieval/agent/search', () =>
        HttpResponse.json({ query_id: 'q-mixed', status: 'pending' }, { status: 202 })
      ),
      http.get('/api/retrieval/agent/search/result/q-mixed', () =>
        HttpResponse.json(agentMixedPartialFixture())
      )
    );

    renderLibrary();
    await openChatTab(user);
    await user.type(screen.getByRole('textbox', { name: /Ask a question/i }), 'Termination clauses?');
    await user.click(screen.getByRole('button', { name: 'Send' }));

    expect(
      await screen.findByText('Two clauses mention termination; the path search was cut short.')
    ).toBeInTheDocument();
    expect(screen.getByText(/incomplete results/i)).toBeInTheDocument();
    expect(screen.getByText(/fan-out limit reached/i)).toBeInTheDocument();
  });

  it('handles 501, 503, 404 expired poll, and explicit retry without duplicate submissions', async () => {
    const user = userEvent.setup();
    setupLibraryHandlers();
    let submitCount = 0;

    server.use(
      http.post('/api/retrieval/agent/search', () => {
        submitCount += 1;
        if (submitCount === 1) {
          return HttpResponse.json({ detail: 'Disabled' }, { status: 501 });
        }
        if (submitCount === 2) {
          return HttpResponse.json({ detail: 'Busy' }, { status: 503 });
        }
        if (submitCount === 3) {
          return HttpResponse.json({ query_id: 'q-exp', status: 'pending' }, { status: 202 });
        }
        return HttpResponse.json({ query_id: 'q-ok', status: 'pending' }, { status: 202 });
      }),
      http.get('/api/retrieval/agent/search/result/q-exp', () =>
        HttpResponse.json({ detail: 'Not found' }, { status: 404 })
      ),
      http.get('/api/retrieval/agent/search/result/q-ok', () =>
        HttpResponse.json(agentGraphOnlyFixture({ generated_text: 'Recovered answer' }))
      )
    );

    renderLibrary();
    await openChatTab(user);
    const composer = screen.getByRole('textbox', { name: /Ask a question/i });
    const sendButton = screen.getByRole('button', { name: 'Send' });

    await user.type(composer, 'First attempt');
    await user.click(sendButton);
    expect(await screen.findByText(/chat service is currently unavailable/i)).toBeInTheDocument();
    expect(sendButton).toBeDisabled(); // composer cleared

    await user.type(composer, 'Second attempt');
    await user.click(sendButton);
    expect(await screen.findByText(/chat service is currently busy/i)).toBeInTheDocument();

    await user.type(composer, 'Third attempt');
    await user.click(sendButton);
    expect(await screen.findByText(/result is unavailable or expired/i)).toBeInTheDocument();
    expect(submitCount).toBe(3);

    await user.click(screen.getByRole('button', { name: 'Submit again' }));
    expect(await screen.findByText('Recovered answer')).toBeInTheDocument();
    expect(submitCount).toBe(4);
  });

  it('preserves 401 and 403 handling on chat calls', async () => {
    const user = userEvent.setup();
    setupLibraryHandlers();
    let mode: '403' | '401' = '403';

    server.use(
      http.post('/api/retrieval/agent/search', () =>
        mode === '403'
          ? HttpResponse.json({ detail: 'Forbidden' }, { status: 403 })
          : HttpResponse.json({ detail: 'Unauthorized' }, { status: 401 })
      )
    );

    const { store } = renderLibrary({ auth: authStateFixture({ username: 'alice' }) });
    await openChatTab(user);

    await user.type(screen.getByRole('textbox', { name: /Ask a question/i }), 'Forbidden question');
    await user.click(screen.getByRole('button', { name: 'Send' }));
    expect(await screen.findByText(/access denied/i)).toBeInTheDocument();

    mode = '401';
    await user.type(screen.getByRole('textbox', { name: /Ask a question/i }), 'Unauth question');
    await user.click(screen.getByRole('button', { name: 'Send' }));
    await waitFor(() => {
      expect(mockAssign).toHaveBeenCalledWith(
        expect.stringContaining('/ui/login?return_to=')
      );
      expect(store.getState().auth.user).toBeNull();
    });
    expect(await screen.findByText('Sign in required')).toBeInTheDocument();
  });

  it('stops polling and clears transcript on New session, leaving Chat, and identity change', async () => {
    const user = userEvent.setup();
    setupLibraryHandlers();
    let resolveDelayed: ((value: Response) => void) | null = null;
    let pollCalls = 0;

    server.use(
      http.post('/api/retrieval/agent/search', () =>
        HttpResponse.json({ query_id: 'q-slow', status: 'pending' }, { status: 202 })
      ),
      http.get('/api/retrieval/agent/search/result/q-slow', () => {
        pollCalls += 1;
        return new Promise<Response>((resolve) => {
          resolveDelayed = resolve;
        });
      })
    );

    const { store } = renderLibrary({ auth: authStateFixture({ username: 'alice' }) });
    await openChatTab(user);

    await user.type(screen.getByRole('textbox', { name: /Ask a question/i }), 'Slow question');
    await user.click(screen.getByRole('button', { name: 'Send' }));
    await waitFor(() => { expect(pollCalls).toBe(1); });

    await user.click(screen.getByRole('button', { name: 'New session' }));
    expect(screen.queryByText('Slow question')).not.toBeInTheDocument();

    act(() => {
      resolveDelayed?.(HttpResponse.json(agentGraphOnlyFixture({ generated_text: 'Late answer' })));
    });
    await waitFor(() => {
      expect(store.getState().documentAssets.chat.turns).toHaveLength(0);
    });
    expect(screen.queryByText('Late answer')).not.toBeInTheDocument();

    // Switching back to Overview unmounts Chat and stops polling
    await user.type(screen.getByRole('textbox', { name: /Ask a question/i }), 'Tab switch question');
    await user.click(screen.getByRole('button', { name: 'Send' }));
    await waitFor(() => { expect(pollCalls).toBe(2); });

    await user.click(screen.getByRole('tab', { name: 'Overview' }));
    act(() => {
      resolveDelayed?.(HttpResponse.json(agentGraphOnlyFixture({ generated_text: 'Post-nav answer' })));
    });
    await waitFor(() => {
      expect(store.getState().documentAssets.chat.turns).toHaveLength(0);
    });

    // Identity change clears prior transcript
    await user.click(screen.getByRole('tab', { name: 'Chat' }));
    await user.type(screen.getByRole('textbox', { name: /Ask a question/i }), 'Alice question');
    await user.click(screen.getByRole('button', { name: 'Send' }));
    await waitFor(() => { expect(pollCalls).toBe(3); });

    act(() => {
      store.dispatch(clearSession());
    });
    expect(await screen.findByText('Sign in required')).toBeInTheDocument();
    expect(screen.queryByText('Alice question')).not.toBeInTheDocument();
  });
});
