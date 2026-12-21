import { configureStore } from '@reduxjs/toolkit';
import { http, HttpResponse } from 'msw';
import { afterEach, describe, expect, it, vi } from 'vitest';
import documentAssetsReducer, {
  activateChatSession,
  buildChatSessionKey,
  clearChatSession,
  resetChatSession,
  runAgentTurn,
  selectChatSession,
} from '@/slices/documentAssetsSlice';
import type { AgentSearchResponse } from '@/types';
import { server } from '../../mocks/server';

const completedAnswer = (text: string): AgentSearchResponse => ({
  request_id: 'req-1',
  generated_text: text,
  results: [],
  status: 'success',
  execution_time: 150,
  additional_info: {
    agent_trace: [],
    agent_budget: {
      llm_calls: 1,
      max_llm_calls: 8,
      tool_calls: 0,
      max_tool_calls: 12,
      input_tokens: 100,
      output_tokens: 20,
      elapsed_ms: 150,
      max_elapsed_ms: 60000,
    },
  },
});

const createSliceStore = () =>
  configureStore({
    reducer: { documentAssets: documentAssetsReducer },
  });

describe('documentAssetsSlice ephemeral chat session state (3.3)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    window.localStorage.clear();
    window.sessionStorage.clear();
  });

  it('keys sessions by principal and library, keeps no history/conversation_id, and never writes browser storage', async () => {
    const store = createSliceStore();
    const localSet = vi.spyOn(Storage.prototype, 'setItem');

    store.dispatch(activateChatSession({ principalKey: 'alice', libraryId: 'lib-1' }));
    const session = selectChatSession(store.getState());
    expect(session.sessionKey).toBe(buildChatSessionKey('alice', 'lib-1'));
    expect(session).not.toHaveProperty('history');
    expect(session).not.toHaveProperty('conversation_id');
    expect(session.turns).toEqual([]);

    let receivedBody: Record<string, unknown> = {};
    server.use(
      http.post('http://localhost:3000/api/retrieval/agent/search', async ({ request }) => {
        receivedBody = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({ query_id: 'q-1', status: 'pending' }, { status: 202 });
      }),
      http.get('http://localhost:3000/api/retrieval/agent/search/result/q-1', () =>
        HttpResponse.json(completedAnswer('Renewal is Jan 2027.'), { status: 200 })
      )
    );

    await store.dispatch(
      runAgentTurn({
        libraryId: 'lib-1',
        principalKey: 'alice',
        query: 'When does it renew?',
        pollIntervalMs: 0,
      })
    );

    expect(receivedBody).toEqual({
      document_library_id: 'lib-1',
      query: 'When does it renew?',
    });
    expect(localSet).not.toHaveBeenCalled();
    expect(selectChatSession(store.getState()).turns[0]).toMatchObject({
      queryId: 'q-1',
      status: 'completed',
      answer: { generated_text: 'Renewal is Jan 2027.' },
      error: null,
    });
  });

  it('polls pending 202 responses sequentially and keeps at most one pending turn per session', async () => {
    const store = createSliceStore();
    store.dispatch(activateChatSession({ principalKey: 'alice', libraryId: 'lib-1' }));

    let polls = 0;
    let releaseFirstPoll!: () => void;
    let submitCount = 0;

    server.use(
      http.post('http://localhost:3000/api/retrieval/agent/search', () => {
        submitCount += 1;
        return HttpResponse.json({ query_id: 'q-seq', status: 'pending' }, { status: 202 });
      }),
      http.get('http://localhost:3000/api/retrieval/agent/search/result/q-seq', async () => {
        polls += 1;
        if (polls === 1) {
          await new Promise<void>((resolve) => {
            releaseFirstPoll = resolve;
          });
          return HttpResponse.json({ query_id: 'q-seq', status: 'pending' }, { status: 202 });
        }
        return HttpResponse.json(completedAnswer('Done after two polls.'), { status: 200 });
      })
    );

    const first = store.dispatch(
      runAgentTurn({
        libraryId: 'lib-1',
        principalKey: 'alice',
        query: 'First question',
        pollIntervalMs: 0,
      })
    );

    // Wait briefly until first poll is in flight.
    await vi.waitFor(() => expect(polls).toBe(1));
    expect(selectChatSession(store.getState()).pendingTurnId).not.toBeNull();
    expect(selectChatSession(store.getState()).turns[0]).toMatchObject({
      queryId: 'q-seq',
      status: 'pending',
    });

    // Second submit while pending is ignored so only one turn runs per session.
    await store.dispatch(
      runAgentTurn({
        libraryId: 'lib-1',
        principalKey: 'alice',
        query: 'Second question',
        pollIntervalMs: 0,
      })
    );
    expect(submitCount).toBe(1);

    releaseFirstPoll();
    await first;

    expect(polls).toBe(2);
    expect(selectChatSession(store.getState()).pendingTurnId).toBeNull();
    expect(selectChatSession(store.getState()).isPolling).toBe(false);
    expect(selectChatSession(store.getState()).turns).toHaveLength(1);
    expect(selectChatSession(store.getState()).turns[0]).toMatchObject({
      status: 'completed',
      queryId: 'q-seq',
    });
  });

  it('discards a late answer arriving after resetChatSession (New session)', async () => {
    const store = createSliceStore();
    store.dispatch(activateChatSession({ principalKey: 'alice', libraryId: 'lib-1' }));

    let releasePoll!: () => void;
    server.use(
      http.post('http://localhost:3000/api/retrieval/agent/search', () =>
        HttpResponse.json({ query_id: 'q-reset', status: 'pending' }, { status: 202 })
      ),
      http.get('http://localhost:3000/api/retrieval/agent/search/result/q-reset', async () => {
        await new Promise<void>((resolve) => {
          releasePoll = resolve;
        });
        return HttpResponse.json(completedAnswer('Late secret answer'), { status: 200 });
      })
    );

    const turnPromise = store.dispatch(
      runAgentTurn({
        libraryId: 'lib-1',
        principalKey: 'alice',
        query: 'Question before reset',
        pollIntervalMs: 0,
      })
    );

    await vi.waitFor(() => expect(releasePoll).toBeDefined());
    const genBefore = selectChatSession(store.getState()).generation;

    store.dispatch(resetChatSession());
    expect(selectChatSession(store.getState()).generation).toBeGreaterThan(genBefore);
    expect(selectChatSession(store.getState()).turns).toEqual([]);
    expect(selectChatSession(store.getState()).pendingTurnId).toBeNull();

    releasePoll();
    await turnPromise;

    expect(selectChatSession(store.getState()).turns).toEqual([]);
    expect(selectChatSession(store.getState()).pendingTurnId).toBeNull();
  });

  it('clears the transcript and discards in-flight responses on identity or library change', async () => {
    const store = createSliceStore();
    store.dispatch(activateChatSession({ principalKey: 'alice', libraryId: 'lib-1' }));

    let releasePoll!: () => void;
    server.use(
      http.post('http://localhost:3000/api/retrieval/agent/search', () =>
        HttpResponse.json({ query_id: 'q-id', status: 'pending' }, { status: 202 })
      ),
      http.get('http://localhost:3000/api/retrieval/agent/search/result/q-id', async () => {
        await new Promise<void>((resolve) => {
          releasePoll = resolve;
        });
        return HttpResponse.json(completedAnswer('Alice only answer'), { status: 200 });
      })
    );

    const turnPromise = store.dispatch(
      runAgentTurn({
        libraryId: 'lib-1',
        principalKey: 'alice',
        query: 'Alice question',
        pollIntervalMs: 0,
      })
    );

    await vi.waitFor(() => expect(releasePoll).toBeDefined());

    // Identity switch from alice to bob.
    store.dispatch(activateChatSession({ principalKey: 'bob', libraryId: 'lib-1' }));
    expect(selectChatSession(store.getState()).principalKey).toBe('bob');
    expect(selectChatSession(store.getState()).turns).toEqual([]);

    releasePoll();
    await turnPromise;

    expect(selectChatSession(store.getState()).turns).toEqual([]);

    store.dispatch(clearChatSession());
    expect(selectChatSession(store.getState()).sessionKey).toBeNull();
    expect(selectChatSession(store.getState()).turns).toEqual([]);
  });

  it('stops polling and records normalized terminal error on 503', async () => {
    const store = createSliceStore();
    store.dispatch(activateChatSession({ principalKey: 'alice', libraryId: 'lib-1' }));
    let polls = 0;

    server.use(
      http.post('http://localhost:3000/api/retrieval/agent/search', () =>
        HttpResponse.json({ query_id: 'q-err', status: 'pending' }, { status: 202 })
      ),
      http.get('http://localhost:3000/api/retrieval/agent/search/result/q-err', () => {
        polls += 1;
        return HttpResponse.json(
          { errors: [{ code: 'retrieval_disabled', message: 'Retrieval is not available.' }], status_code: 503 },
          { status: 503 }
        );
      })
    );

    await store.dispatch(
      runAgentTurn({
        libraryId: 'lib-1',
        principalKey: 'alice',
        query: 'Will fail',
        pollIntervalMs: 0,
      })
    );

    expect(polls).toBe(1);
    expect(selectChatSession(store.getState()).isPolling).toBe(false);
    expect(selectChatSession(store.getState()).pendingTurnId).toBeNull();
    expect(selectChatSession(store.getState()).turns[0]).toMatchObject({
      status: 'failed',
      error: { status: 503, code: 'retrieval_disabled', retriable: true },
    });
  });
});
