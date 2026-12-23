import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Routes, Route, useNavigate } from 'react-router-dom';
import { http, HttpResponse } from 'msw';
import { renderWithProviders } from '../../../utils/renderWithProviders';
import { DocumentLibrary } from '@/pages/DocumentLibrary';
import { apiClient, configureApiClient, resetAuthRedirectLatch } from '@/services/api/client';
import { clearSession, loginUser } from '@/slices/authSlice';
import { server } from '../../../mocks/server';
import {
  agentGraphOnlyFixture,
  agentMixedPartialFixture,
  libraryFixture,
  libraryMemberFixture,
} from '../../../mocks/fixtures/documentAssets.fixture';
import { authStateFixture } from '../../../mocks/fixtures/store.fixture';

function setupLibraryHandlers(libraryId = 'lib-1', memberSets = [libraryMemberFixture()]): void {
  server.use(
    http.get(`/api/document-libraries/${libraryId}`, () =>
      HttpResponse.json(libraryFixture({ library_id: libraryId, name: libraryId === 'lib-1' ? 'Support Library' : 'Billing Library' }))
    ),
    http.get(`/api/document-libraries/${libraryId}/document-sets`, () =>
      HttpResponse.json({ document_sets: memberSets })
    )
  );
}

function LibrarySwitcher({ children }: { readonly children: React.ReactNode }) {
  const navigate = useNavigate();
  return (
    <>
      <button type="button" onClick={() => { void navigate('/document-libraries/lib-2?project_id=proj-1'); }}>
        Switch library
      </button>
      {children}
    </>
  );
}

function renderLibrary(
  preloadedState?: NonNullable<Parameters<typeof renderWithProviders>[1]>['preloadedState'],
  withSwitcher = false
) {
  const routes = (
    <Routes>
      <Route path="/document-libraries/:library_id" element={<DocumentLibrary />} />
    </Routes>
  );
  const result = renderWithProviders(
    withSwitcher ? <LibrarySwitcher>{routes}</LibrarySwitcher> : routes,
    {
      initialEntries: ['/document-libraries/lib-1?project_id=proj-1'],
      preloadedState,
    }
  );
  configureApiClient({ store: result.store });
  return result;
}

async function openChatTab(user: ReturnType<typeof userEvent.setup>, heading = 'Support Library'): Promise<void> {
  expect(await screen.findByRole('heading', { name: heading })).toBeInTheDocument();
  await user.click(screen.getByRole('tab', { name: 'Chat' }));
}

describe('DocumentLibrary Chat', () => {
  const originalLocation = window.location;
  const mockAssign = vi.fn();

  beforeEach(() => {
    mockAssign.mockClear();
    resetAuthRedirectLatch();
    vi.stubGlobal('location', {
      ...originalLocation,
      pathname: '/ui/document-libraries/lib-1',
      search: '?project_id=proj-1',
      assign: mockAssign,
    });
  });

  afterEach(() => {
    vi.unstubAllGlobals();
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
        return HttpResponse.json(
          agentGraphOnlyFixture({ generated_text: 'Renewals occur on 1 January 2027.' }),
          { status: 200 }
        );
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
      await screen.findByText('Renewals occur on 1 January 2027.', { selector: 'p' })
    ).toBeInTheDocument();

    expect(capturedSubmitHeader).toBe('XMLHttpRequest');
    expect(capturedPollHeader).toBe('XMLHttpRequest');
    expect(capturedBody).toEqual({
      document_library_id: 'lib-1',
      query: 'When does the agreement renew?',
    });
    expect(pollCount).toBe(2);
    expect(composer).toHaveFocus();
    expect(screen.getByText(/each question is answered on its own/i)).toBeInTheDocument();
    expect(screen.getByText(/running search may still finish/i)).toBeInTheDocument();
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

  it('disables Send when the library has no document sets', async () => {
    const user = userEvent.setup();
    setupLibraryHandlers('lib-1', []);

    renderLibrary();
    await openChatTab(user);

    expect(screen.getByText('There are no document sets in this library to query.')).toBeInTheDocument();
    await user.type(screen.getByRole('textbox', { name: /Ask a question/i }), 'Hello');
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
              graph_coverage: { incomplete: true, reasons: ['unavailable'], calls: [] },
            },
          })
        )
      ),
      http.get('/api/retrieval/agent/search/result/q-2', () =>
        HttpResponse.json(agentGraphOnlyFixture({ generated_text: null, results: [] }))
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

  it('shows unavailable and busy messages for 501 and 503 responses', async () => {
    const user = userEvent.setup();
    setupLibraryHandlers();
    let submitCount = 0;

    server.use(
      http.post('/api/retrieval/agent/search', () => {
        submitCount += 1;
        return submitCount === 1
          ? HttpResponse.json({ detail: 'Disabled' }, { status: 501 })
          : HttpResponse.json({ detail: 'Busy' }, { status: 503 });
      })
    );

    renderLibrary();
    await openChatTab(user);
    const composer = screen.getByRole('textbox', { name: /Ask a question/i });
    const sendButton = screen.getByRole('button', { name: 'Send' });

    await user.type(composer, 'First attempt');
    await user.click(sendButton);
    expect(await screen.findByText(/chat service is currently unavailable/i)).toBeInTheDocument();
    expect(sendButton).toBeDisabled();

    await user.type(composer, 'Second attempt');
    await user.click(sendButton);
    expect(await screen.findByText(/chat service is currently busy/i)).toBeInTheDocument();
  });

  it('stops polling on 404 expired result and submits again only on explicit click', async () => {
    const user = userEvent.setup();
    setupLibraryHandlers();
    let submitCount = 0;

    server.use(
      http.post('/api/retrieval/agent/search', () => {
        submitCount += 1;
        return HttpResponse.json({ query_id: submitCount === 1 ? 'q-exp' : 'q-ok', status: 'pending' }, { status: 202 });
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
    await user.type(screen.getByRole('textbox', { name: /Ask a question/i }), 'Expiring question');
    await user.click(screen.getByRole('button', { name: 'Send' }));

    expect(await screen.findByText(/result is unavailable or expired/i)).toBeInTheDocument();
    expect(submitCount).toBe(1);

    await user.click(screen.getByRole('button', { name: 'Submit again' }));
    expect(await screen.findByText('Recovered answer')).toBeInTheDocument();
    expect(submitCount).toBe(2);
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
      expect(mockAssign).toHaveBeenCalledWith(expect.stringContaining('/ui/login?return_to='));
      expect(store.getState().auth.user).toBeNull();
    });
    expect(await screen.findByText('Sign in required')).toBeInTheDocument();
  });

  it('clears transcript and ignores late response on New session', async () => {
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
        return new Promise<Response>((resolve) => { resolveDelayed = resolve; });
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
    expect(pollCalls).toBe(1);
  });

  it('stops polling and discards late response when leaving the Chat tab', async () => {
    const user = userEvent.setup();
    setupLibraryHandlers();
    let resolveDelayed: ((value: Response) => void) | null = null;
    let pollCalls = 0;

    server.use(
      http.post('/api/retrieval/agent/search', () =>
        HttpResponse.json({ query_id: 'q-tab', status: 'pending' }, { status: 202 })
      ),
      http.get('/api/retrieval/agent/search/result/q-tab', () => {
        pollCalls += 1;
        return new Promise<Response>((resolve) => { resolveDelayed = resolve; });
      })
    );

    const { store } = renderLibrary({ auth: authStateFixture({ username: 'alice' }) });
    await openChatTab(user);
    await user.type(screen.getByRole('textbox', { name: /Ask a question/i }), 'Tab switch question');
    await user.click(screen.getByRole('button', { name: 'Send' }));
    await waitFor(() => { expect(pollCalls).toBe(1); });

    await user.click(screen.getByRole('tab', { name: 'Overview' }));
    act(() => {
      resolveDelayed?.(HttpResponse.json({ query_id: 'q-tab', status: 'pending' }, { status: 202 }));
    });
    await new Promise((resolve) => { setTimeout(resolve, 60); });
    expect(pollCalls).toBe(1);
    expect(store.getState().documentAssets.chat.turns).toHaveLength(0);
  });

  it('clears chat transcript when switching to another library', async () => {
    const user = userEvent.setup();
    setupLibraryHandlers('lib-1');
    setupLibraryHandlers('lib-2');
    server.use(
      http.post('/api/retrieval/agent/search', () =>
        HttpResponse.json({ query_id: 'q-lib1', status: 'pending' }, { status: 202 })
      ),
      http.get('/api/retrieval/agent/search/result/q-lib1', () =>
        HttpResponse.json(agentGraphOnlyFixture({ generated_text: 'Lib 1 answer' }))
      )
    );

    renderLibrary({ auth: authStateFixture({ username: 'alice' }) }, true);
    await openChatTab(user, 'Support Library');
    await user.type(screen.getByRole('textbox', { name: /Ask a question/i }), 'Lib 1 question');
    await user.click(screen.getByRole('button', { name: 'Send' }));
    expect(await screen.findByText('Lib 1 answer')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Switch library' }));
    expect(await screen.findByRole('heading', { name: 'Billing Library' })).toBeInTheDocument();
    expect(screen.queryByText('Lib 1 question')).not.toBeInTheDocument();
    expect(screen.queryByText('Lib 1 answer')).not.toBeInTheDocument();
  });

  it('clears chat transcript on sign-out and on identity change from user A to user B', async () => {
    const user = userEvent.setup();
    setupLibraryHandlers();
    let call = 0;

    server.use(
      http.post('/api/retrieval/agent/search', () => {
        call += 1;
        return HttpResponse.json({ query_id: `q-id-${call}`, status: 'pending' }, { status: 202 });
      }),
      http.get('/api/retrieval/agent/search/result/:queryId', ({ params }) =>
        HttpResponse.json(agentGraphOnlyFixture({ generated_text: `Answer ${String(params.queryId)}` }))
      )
    );

    const { store } = renderLibrary({ auth: authStateFixture({ username: 'alice' }) });
    await openChatTab(user);
    await user.type(screen.getByRole('textbox', { name: /Ask a question/i }), 'Alice question');
    await user.click(screen.getByRole('button', { name: 'Send' }));
    expect(await screen.findByText('Answer q-id-1')).toBeInTheDocument();

    act(() => {
      store.dispatch(
        loginUser.fulfilled(
          { username: 'bob', email: '', full_name: 'Bob', roles: ['viewer'] },
          'req-bob',
          { username: 'bob', password: '' }
        )
      );
    });
    expect(await screen.findByText('Ask a question about the document sets in this library.')).toBeInTheDocument();
    expect(screen.queryByText('Alice question')).not.toBeInTheDocument();
    expect(screen.queryByText('Answer q-id-1')).not.toBeInTheDocument();

    await user.type(screen.getByRole('textbox', { name: /Ask a question/i }), 'Bob question');
    await user.click(screen.getByRole('button', { name: 'Send' }));
    expect(await screen.findByText('Answer q-id-2')).toBeInTheDocument();

    act(() => {
      store.dispatch(clearSession());
    });
    expect(await screen.findByText('Sign in required')).toBeInTheDocument();
    expect(screen.queryByText('Bob question')).not.toBeInTheDocument();
  });

  it('sends on Enter, inserts newline on Shift+Enter, ignores Enter while IME composing, and keeps question plain text', async () => {
    const user = userEvent.setup();
    setupLibraryHandlers();
    const sentQueries: string[] = [];

    server.use(
      http.post('/api/retrieval/agent/search', async ({ request }) => {
        const body = (await request.json()) as { query: string };
        sentQueries.push(body.query);
        return HttpResponse.json({ query_id: `q-${sentQueries.length}`, status: 'pending' }, { status: 202 });
      }),
      http.get('/api/retrieval/agent/search/result/:queryId', ({ params }) =>
        HttpResponse.json(agentGraphOnlyFixture({ generated_text: `Reply ${String(params.queryId)}` }))
      )
    );

    renderLibrary();
    await openChatTab(user);

    const composer = screen.getByRole('textbox', { name: /Ask a question/i });

    await user.type(composer, '**plain** [[doc:raw]');
    // IME composition Enter must not submit.
    fireEvent.keyDown(composer, { key: 'Enter', isComposing: true });
    expect(sentQueries).toHaveLength(0);

    // Shift+Enter inserts a newline without submitting.
    await user.keyboard('{Shift>}{Enter}{/Shift}line two');
    expect(sentQueries).toHaveLength(0);

    // Plain Enter submits.
    await user.keyboard('{Enter}');
    expect(await screen.findByText('Reply q-1')).toBeInTheDocument();
    expect(sentQueries).toEqual(['**plain** [doc:raw]\nline two']);
    expect(screen.getByText(/\*\*plain\*\* \[doc:raw\]/)).toBeInTheDocument();
    expect(screen.getByText('Question')).toBeInTheDocument();
    expect(screen.getByText('Answer')).toBeInTheDocument();
  });

  it('scrolls to bottom when at end and preserves scroll position when scrolled up', async () => {
    const user = userEvent.setup();
    setupLibraryHandlers();
    let resolveAnswer: ((value: Response) => void) | null = null;
    let call = 0;

    server.use(
      http.post('/api/retrieval/agent/search', () => {
        call += 1;
        return HttpResponse.json({ query_id: `q-scroll-${call}`, status: 'pending' }, { status: 202 });
      }),
      http.get('/api/retrieval/agent/search/result/q-scroll-1', () =>
        HttpResponse.json(agentGraphOnlyFixture({ generated_text: 'First answer' }))
      ),
      http.get('/api/retrieval/agent/search/result/q-scroll-2', () =>
        new Promise<Response>((resolve) => { resolveAnswer = resolve; })
      )
    );

    const { container } = renderLibrary();
    await openChatTab(user);

    const composer = screen.getByRole('textbox', { name: /Ask a question/i });
    const sendButton = screen.getByRole('button', { name: 'Send' });

    await user.type(composer, 'First');
    await user.click(sendButton);
    expect(await screen.findByText('First answer')).toBeInTheDocument();

    const transcriptList = container.querySelector('ol');
    const scrollArea = transcriptList?.parentElement?.parentElement;
    expect(scrollArea).not.toBeNull();

    Object.defineProperty(scrollArea!, 'scrollHeight', { value: 1200, configurable: true });
    Object.defineProperty(scrollArea!, 'clientHeight', { value: 400, configurable: true });

    await user.type(composer, 'Second');
    await user.click(sendButton);
    await waitFor(() => { expect(resolveAnswer).not.toBeNull(); });

    // Reader scrolls up before the second answer arrives.
    scrollArea!.scrollTop = 120;
    fireEvent.scroll(scrollArea!);

    act(() => {
      resolveAnswer?.(HttpResponse.json(agentGraphOnlyFixture({ generated_text: 'Second answer' })));
    });
    expect(await screen.findByText('Second answer')).toBeInTheDocument();
    expect(scrollArea!.scrollTop).toBe(120);
  });
});
