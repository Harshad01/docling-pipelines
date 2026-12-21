import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import axios, { AxiosError, type AxiosResponse } from 'axios';
import { routes as retrievalAgentRoutes } from '../../../server/controllers/retrieval-agent-controller';

type Handler = (req: unknown, res: unknown) => Promise<unknown> | unknown;
type Verb = 'get' | 'post' | 'put' | 'patch' | 'delete';

const collectHandlers = (register: (router: never) => void): Map<string, Handler> => {
  const handlers = new Map<string, Handler>();
  const router = {} as Record<Verb, (path: string, handler: Handler) => void>;
  (['get', 'post', 'put', 'patch', 'delete'] as Verb[]).forEach((verb) => {
    router[verb] = (path, handler) => {
      handlers.set(`${verb.toUpperCase()} ${path}`, handler);
    };
  });
  register(router as never);
  return handlers;
};

const makeRes = () => {
  const res = {
    statusCode: 200,
    body: undefined as unknown,
    status: vi.fn((code: number) => {
      res.statusCode = code;
      return res;
    }),
    json: vi.fn((body: unknown) => {
      res.body = body;
      return res;
    }),
  };
  return res;
};

const makeReq = (overrides: Record<string, unknown> = {}) => ({
  headers: {},
  params: {},
  query: {},
  body: undefined,
  ...overrides,
});

const callAt = (spy: ReturnType<typeof vi.spyOn>, index = 0) =>
  spy.mock.calls[index]?.[0] as {
    method: string;
    url: string;
    data: unknown;
    headers: Record<string, string>;
  };

describe('retrieval-agent-controller', () => {
  let requestSpy: ReturnType<typeof vi.spyOn>;

  beforeEach(() => {
    process.env.BACKEND_API_URL = 'http://backend.test';
    requestSpy = vi.spyOn(axios, 'request');
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('maps POST /retrieval/agent/search to /v2/retrieval/agent/search and preserves 202 with bearer token', async () => {
    const handler = collectHandlers(retrievalAgentRoutes).get('POST /retrieval/agent/search')!;
    const payload = { document_library_id: 'lib-1', query: 'What is the renewal date?' };
    const accepted = { query_id: 'q-123', status: 'pending' };
    requestSpy.mockResolvedValue({ status: 202, data: accepted } as AxiosResponse);
    const res = makeRes();

    await handler(
      makeReq({
        headers: {
          authorization: 'Bearer caller-a',
          'x-requested-with': 'XMLHttpRequest',
          'x-transaction-id': 'tx-agent-1',
          'x-forwarded-for': '203.0.113.10',
          'x-forwarded-proto': 'https',
        },
        body: payload,
      }),
      res
    );

    const call = callAt(requestSpy);
    expect(call.method).toBe('POST');
    expect(call.url).toBe('http://backend.test/v2/retrieval/agent/search');
    expect(call.data).toEqual(payload);
    expect(call.headers.Accept).toBe('application/json');
    expect(call.headers['Content-Type']).toBe('application/json');
    expect(call.headers.Authorization).toBe('Bearer caller-a');
    expect(call.headers['X-Requested-With']).toBe('XMLHttpRequest');
    expect(call.headers['X-Transaction-ID']).toBe('tx-agent-1');
    expect(call.headers).not.toHaveProperty('X-Forwarded-For');
    expect(call.headers).not.toHaveProperty('X-Forwarded-Proto');
    expect(res.status).toHaveBeenCalledWith(202);
    expect(res.json).toHaveBeenCalledWith(accepted);
  });

  it('forwards Cookie and X-Requested-With on cookie-authenticated submit and poll without Authorization', async () => {
    const handlers = collectHandlers(retrievalAgentRoutes);
    const submit = handlers.get('POST /retrieval/agent/search')!;
    const poll = handlers.get('GET /retrieval/agent/search/result/:query_id')!;

    requestSpy.mockResolvedValueOnce({ status: 202, data: { query_id: 'q-cookie', status: 'pending' } } as AxiosResponse);
    const submitRes = makeRes();
    await submit(
      makeReq({
        headers: { cookie: 'docpipe_access_token=c1', 'x-requested-with': 'XMLHttpRequest' },
        body: { document_library_id: 'lib-1', query: 'policy?' },
      }),
      submitRes
    );
    expect(callAt(requestSpy, 0).headers.Cookie).toBe('docpipe_access_token=c1');
    expect(callAt(requestSpy, 0).headers['X-Requested-With']).toBe('XMLHttpRequest');
    expect(callAt(requestSpy, 0).headers).not.toHaveProperty('Authorization');
    expect(submitRes.status).toHaveBeenCalledWith(202);

    requestSpy.mockResolvedValueOnce({ status: 202, data: { query_id: 'q-cookie', status: 'pending' } } as AxiosResponse);
    const pollRes = makeRes();
    await poll(
      makeReq({
        headers: { cookie: 'docpipe_access_token=c1' },
        params: { query_id: 'q/cookie?x=1' },
      }),
      pollRes
    );
    expect(callAt(requestSpy, 1).method).toBe('GET');
    expect(callAt(requestSpy, 1).url).toBe('http://backend.test/v2/retrieval/agent/search/result/q%2Fcookie%3Fx%3D1');
    expect(callAt(requestSpy, 1).headers.Cookie).toBe('docpipe_access_token=c1');
    expect(callAt(requestSpy, 1).headers).not.toHaveProperty('Authorization');
    expect(pollRes.status).toHaveBeenCalledWith(202);
    expect(pollRes.json).toHaveBeenCalledWith({ query_id: 'q-cookie', status: 'pending' });
  });

  it('preserves 200 completed answer on poll and isolates concurrent caller Authorization headers', async () => {
    const handler = collectHandlers(retrievalAgentRoutes).get('POST /retrieval/agent/search')!;
    const poll = collectHandlers(retrievalAgentRoutes).get('GET /retrieval/agent/search/result/:query_id')!;

    requestSpy
      .mockResolvedValueOnce({ status: 202, data: { query_id: 'q-1', status: 'pending' } } as AxiosResponse)
      .mockResolvedValueOnce({ status: 202, data: { query_id: 'q-2', status: 'pending' } } as AxiosResponse)
      .mockResolvedValueOnce({ status: 202, data: { query_id: 'q-3', status: 'pending' } } as AxiosResponse)
      .mockResolvedValueOnce({
        status: 200,
        data: { request_id: 'r-1', generated_text: 'ok', results: [], status: 'success', execution_time: 10 },
      } as AxiosResponse);

    await Promise.all([
      handler(makeReq({ headers: { authorization: 'Bearer token-alpha' }, body: { document_library_id: 'l', query: 'a' } }), makeRes()),
      handler(makeReq({ headers: { authorization: 'Bearer token-beta' }, body: { document_library_id: 'l', query: 'b' } }), makeRes()),
      handler(makeReq({ headers: {}, body: { document_library_id: 'l', query: 'c' } }), makeRes()),
    ]);

    const authHeaders = [0, 1, 2].map((idx) => callAt(requestSpy, idx).headers.Authorization);
    expect(authHeaders).toEqual(['Bearer token-alpha', 'Bearer token-beta', undefined]);
    expect(axios.defaults.headers.common).not.toHaveProperty('Authorization');

    const pollRes = makeRes();
    await poll(makeReq({ headers: {}, params: { query_id: 'q-1' } }), pollRes);
    expect(pollRes.status).toHaveBeenCalledWith(200);
    expect(pollRes.json).toHaveBeenCalledWith({
      request_id: 'r-1',
      generated_text: 'ok',
      results: [],
      status: 'success',
      execution_time: 10,
    });
  });

  it.each([400, 401, 403, 404, 500, 501, 503])(
    'preserves backend status %i and error payload without adding credentials',
    async (status) => {
      const handler = collectHandlers(retrievalAgentRoutes).get('GET /retrieval/agent/search/result/:query_id')!;
      const body = { errors: [{ code: 'internal_error', message: `status ${status}` }], status_code: status };
      requestSpy.mockRejectedValue(
        Object.assign(new AxiosError('upstream failure'), {
          response: { status, data: body },
        })
      );
      const res = makeRes();

      await handler(makeReq({ headers: {}, params: { query_id: 'q-err' } }), res);

      expect(callAt(requestSpy).headers).not.toHaveProperty('Authorization');
      expect(callAt(requestSpy).headers).not.toHaveProperty('Cookie');
      expect(res.status).toHaveBeenCalledWith(status);
      expect(res.json).toHaveBeenCalledWith(body);
    }
  );
});
