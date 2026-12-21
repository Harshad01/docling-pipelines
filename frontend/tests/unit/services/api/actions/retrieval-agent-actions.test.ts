import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { http, HttpResponse } from 'msw';
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  pollAgentResult,
  submitAgentQuestion,
} from '@/services/api/actions/retrieval-agent-actions';
import type { AgentSearchResponse } from '@/types';
import { logUtil } from '@/utils/logger';
import {
  SENSITIVE_CHAT_ERROR_BODY,
  SENSITIVE_CHAT_MARKERS,
} from '../../../../mocks/fixtures/sensitiveChatError.fixture';
import { server } from '../../../../mocks/server';

const loadBackendFixture = <T>(name: string): T => {
  const filePath = resolve(__dirname, '../../../../../../tests/fixtures/document_library_pages', name);
  return JSON.parse(readFileSync(filePath, 'utf-8')) as T;
};

describe('retrieval-agent-actions', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('submits a question via POST with X-Requested-With and returns 202 job response without putting query in URL', async () => {
    let capturedUrl = '';
    let capturedCsrf: string | null = null;
    let capturedBody: unknown;
    server.use(
      http.post('http://localhost:3000/api/retrieval/agent/search', async ({ request }) => {
        capturedUrl = request.url;
        capturedCsrf = request.headers.get('X-Requested-With');
        capturedBody = await request.json();
        return HttpResponse.json({ query_id: 'q-99', status: 'pending' }, { status: 202 });
      })
    );

    const response = await submitAgentQuestion({
      document_library_id: 'lib-1',
      query: 'When does the agreement renew?',
    });

    expect(response.status).toBe(202);
    expect(response.data).toEqual({ query_id: 'q-99', status: 'pending' });
    expect(capturedUrl).toBe('http://localhost:3000/api/retrieval/agent/search');
    expect(capturedUrl).not.toContain('agreement');
    expect(capturedCsrf).toBe('XMLHttpRequest');
    expect(capturedBody).toEqual({
      document_library_id: 'lib-1',
      query: 'When does the agreement renew?',
    });
  });

  it('polls pending 202 and completed 200 graph-only responses preserving typed graph evidence', async () => {
    const graphAnswer = loadBackendFixture<AgentSearchResponse>('agent_graph_only.json');
    let attempt = 0;
    server.use(
      http.get('http://localhost:3000/api/retrieval/agent/search/result/:queryId', () => {
        attempt += 1;
        if (attempt === 1) {
          return HttpResponse.json({ query_id: 'q-99', status: 'pending' }, { status: 202 });
        }
        return HttpResponse.json(graphAnswer, { status: 200 });
      })
    );

    const pending = await pollAgentResult('q-99');
    expect(pending.status).toBe(202);
    expect(pending.data).toEqual({ query_id: 'q-99', status: 'pending' });

    const done = await pollAgentResult('q-99');
    expect(done.status).toBe(200);
    expect(done.data).toEqual(graphAnswer);
  });

  it('re-throws sensitive chat errors without logging payload, raw exception, query, answer, evidence, or tokens', async () => {
    const errorLogSpy = vi.spyOn(logUtil, 'error').mockImplementation(() => undefined);
    server.use(
      http.post('http://localhost:3000/api/retrieval/agent/search', () =>
        HttpResponse.json(SENSITIVE_CHAT_ERROR_BODY, { status: 500 })
      ),
      http.get('http://localhost:3000/api/retrieval/agent/search/result/:queryId', () =>
        HttpResponse.json(SENSITIVE_CHAT_ERROR_BODY, { status: 500 })
      )
    );

    let submitPayload: unknown;
    try {
      await submitAgentQuestion({
        document_library_id: 'lib-1',
        query: SENSITIVE_CHAT_MARKERS.query,
      });
    } catch (err) {
      submitPayload = (err as { response?: { data?: unknown } }).response?.data;
    }

    let pollPayload: unknown;
    try {
      await pollAgentResult(SENSITIVE_CHAT_MARKERS.queryId);
    } catch (err) {
      pollPayload = (err as { response?: { data?: unknown } }).response?.data;
    }

    expect(submitPayload).toEqual(SENSITIVE_CHAT_ERROR_BODY);
    expect(pollPayload).toEqual(SENSITIVE_CHAT_ERROR_BODY);
    expect(errorLogSpy).toHaveBeenCalled();

    const serialized = JSON.stringify(errorLogSpy.mock.calls);
    Object.values(SENSITIVE_CHAT_MARKERS).forEach((marker) => {
      expect(serialized).not.toContain(marker);
    });
  });

  it('does not log error when polling is aborted', async () => {
    const errorLogSpy = vi.spyOn(logUtil, 'error').mockImplementation(() => undefined);
    const controller = new AbortController();
    controller.abort();

    await expect(pollAgentResult('q-99', { signal: controller.signal })).rejects.toThrow();
    expect(errorLogSpy).not.toHaveBeenCalled();
  });
});
