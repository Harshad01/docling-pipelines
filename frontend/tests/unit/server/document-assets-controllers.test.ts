import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import axios from 'axios';
import { routes as documentLibraryRoutes } from '../../../server/controllers/document-library-controller';
import { routes as documentSetRoutes } from '../../../server/controllers/document-set-controller';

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
    sent: false,
    status: vi.fn((code: number) => {
      res.statusCode = code;
      return res;
    }),
    json: vi.fn((body: unknown) => {
      res.body = body;
      return res;
    }),
    send: vi.fn(() => {
      res.sent = true;
      return res;
    }),
  };
  return res;
};

const BROWSER_HEADERS = {
  cookie: 'docpipe_access_token=sess-1',
  'x-requested-with': 'XMLHttpRequest',
  'x-transaction-id': 'tx-asset-1',
  'x-forwarded-for': '203.0.113.5',
  'x-forwarded-proto': 'https',
};

const makeReq = (overrides: Record<string, unknown> = {}) => ({
  headers: BROWSER_HEADERS,
  params: {},
  query: {},
  body: undefined,
  ...overrides,
});

const lastCall = (spy: ReturnType<typeof vi.spyOn>) =>
  spy.mock.calls[spy.mock.calls.length - 1]?.[0] as {
    method: string;
    url: string;
    headers: Record<string, string>;
  };

describe('document-library-controller', () => {
  let requestSpy: ReturnType<typeof vi.spyOn>;

  beforeEach(() => {
    process.env.BACKEND_API_URL = 'http://backend.test';
    requestSpy = vi.spyOn(axios, 'request').mockResolvedValue({ status: 200, data: [] } as never);
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('forwards project_id, document_set_id, limit, and offset when listing libraries', async () => {
    const handler = collectHandlers(documentLibraryRoutes).get('GET /document-libraries')!;
    const res = makeRes();
    const libraries = [{ library_id: 'lib-1', name: 'Alpha', project_id: 'proj-1' }];
    requestSpy.mockResolvedValue({ status: 200, data: libraries } as never);

    await handler(
      makeReq({
        query: { project_id: 'proj-1', document_set_id: 'set-1', limit: '20', offset: '40' },
      }),
      res
    );

    const call = lastCall(requestSpy);
    expect(call.method).toBe('GET');
    expect(call.url).toBe(
      'http://backend.test/api/v1/document-libraries?project_id=proj-1&document_set_id=set-1&limit=20&offset=40'
    );
    expect(call.headers.Cookie).toBe('docpipe_access_token=sess-1');
    expect(call.headers['X-Transaction-ID']).toBe('tx-asset-1');
    expect(call.headers).not.toHaveProperty('Authorization');
    expect(call.headers).not.toHaveProperty('X-Forwarded-For');
    expect(call.headers).not.toHaveProperty('X-Forwarded-Proto');
    expect(res.status).not.toHaveBeenCalled();
    expect(res.json).toHaveBeenCalledWith(libraries);
  });

  it('percent-encodes libraryId on detail and member-set reads', async () => {
    const handlers = collectHandlers(documentLibraryRoutes);
    const detailHandler = handlers.get('GET /document-libraries/:libraryId')!;
    const setsHandler = handlers.get('GET /document-libraries/:libraryId/document-sets')!;
    const res = makeRes();

    await detailHandler(makeReq({ params: { libraryId: 'lib/a?x=1' } }), res);
    expect(lastCall(requestSpy).url).toBe('http://backend.test/api/v1/document-libraries/lib%2Fa%3Fx%3D1');

    requestSpy.mockResolvedValue({ status: 200, data: { document_sets: [] } } as never);
    await setsHandler(makeReq({ params: { libraryId: 'lib/b' } }), res);
    expect(lastCall(requestSpy).url).toBe('http://backend.test/api/v1/document-libraries/lib%2Fb/document-sets');
  });

  it('preserves 204 with empty body and forwards Cookie + X-Requested-With on membership PUT and DELETE', async () => {
    const handlers = collectHandlers(documentLibraryRoutes);
    const putHandler = handlers.get('PUT /document-libraries/:libraryId/document-sets')!;
    const deleteHandler = handlers.get('DELETE /document-libraries/:libraryId/document-sets')!;
    requestSpy.mockResolvedValue({ status: 204, data: '' } as never);

    const putRes = makeRes();
    await putHandler(
      makeReq({ params: { libraryId: 'lib-1' }, query: { document_sets_ids: 'set-a,set-b' } }),
      putRes
    );
    const putCall = lastCall(requestSpy);
    expect(putCall.method).toBe('PUT');
    expect(putCall.url).toBe(
      'http://backend.test/api/v1/document-libraries/lib-1/document-sets?document_sets_ids=set-a%2Cset-b'
    );
    expect(putCall.headers.Cookie).toBe('docpipe_access_token=sess-1');
    expect(putCall.headers['X-Requested-With']).toBe('XMLHttpRequest');
    expect(putCall.headers['X-Transaction-ID']).toBe('tx-asset-1');
    expect(putCall.headers).not.toHaveProperty('Authorization');
    expect(putRes.status).toHaveBeenCalledWith(204);
    expect(putRes.send).toHaveBeenCalledTimes(1);
    expect(putRes.json).not.toHaveBeenCalled();

    const deleteRes = makeRes();
    await deleteHandler(
      makeReq({ params: { libraryId: 'lib-1' }, query: { document_sets_ids: 'set-a,set-b' } }),
      deleteRes
    );
    const deleteCall = lastCall(requestSpy);
    expect(deleteCall.method).toBe('DELETE');
    expect(deleteCall.url).toBe(
      'http://backend.test/api/v1/document-libraries/lib-1/document-sets?document_sets_ids=set-a%2Cset-b'
    );
    expect(deleteCall.headers.Cookie).toBe('docpipe_access_token=sess-1');
    expect(deleteCall.headers['X-Requested-With']).toBe('XMLHttpRequest');
    expect(deleteCall.headers['X-Transaction-ID']).toBe('tx-asset-1');
    expect(deleteRes.status).toHaveBeenCalledWith(204);
    expect(deleteRes.send).toHaveBeenCalledTimes(1);
    expect(deleteRes.json).not.toHaveBeenCalled();
  });

  it('keeps default 200 JSON relay when membership PUT returns a non-204 body', async () => {
    const putHandler = collectHandlers(documentLibraryRoutes).get('PUT /document-libraries/:libraryId/document-sets')!;
    const res = makeRes();
    requestSpy.mockResolvedValue({ status: 200, data: { updated: true } } as never);

    await putHandler(makeReq({ params: { libraryId: 'lib-1' }, query: { document_sets_ids: 'set-a' } }), res);

    expect(res.status).not.toHaveBeenCalled();
    expect(res.json).toHaveBeenCalledWith({ updated: true });
  });

  it('relays backend errors with their status and body and rejects unsafe path segments with 400', async () => {
    const handler = collectHandlers(documentLibraryRoutes).get('GET /document-libraries/:libraryId')!;
    const res = makeRes();
    requestSpy.mockRejectedValue(
      Object.assign(new axios.AxiosError('not found'), {
        response: { status: 404, data: { errors: [{ code: 'document_library_not_found', message: 'Missing' }] } },
      })
    );

    await handler(makeReq({ params: { libraryId: 'missing' } }), res);
    expect(res.status).toHaveBeenCalledWith(404);
    expect(res.json).toHaveBeenCalledWith({
      errors: [{ code: 'document_library_not_found', message: 'Missing' }],
    });

    const badRes = makeRes();
    await handler(makeReq({ params: { libraryId: '..' } }), badRes);
    expect(badRes.status).toHaveBeenCalledWith(400);
    expect(badRes.json).toHaveBeenCalledWith({ error: 'Invalid request path' });
  });
});

describe('document-set-controller', () => {
  let requestSpy: ReturnType<typeof vi.spyOn>;

  beforeEach(() => {
    process.env.BACKEND_API_URL = 'http://backend.test';
    requestSpy = vi.spyOn(axios, 'request').mockResolvedValue({ status: 200, data: {} } as never);
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('forwards project_id, limit, and offset when listing document sets', async () => {
    const handler = collectHandlers(documentSetRoutes).get('GET /document-sets')!;
    const res = makeRes();
    const payload = { items: [], total: 0, limit: 5, offset: 10 };
    requestSpy.mockResolvedValue({ status: 200, data: payload } as never);

    await handler(makeReq({ query: { project_id: 'proj-1', limit: '5', offset: '10' } }), res);

    const call = lastCall(requestSpy);
    expect(call.method).toBe('GET');
    expect(call.url).toBe('http://backend.test/api/v1/document-sets?project_id=proj-1&limit=5&offset=10');
    expect(call.headers.Cookie).toBe('docpipe_access_token=sess-1');
    expect(call.headers['X-Transaction-ID']).toBe('tx-asset-1');
    expect(res.json).toHaveBeenCalledWith(payload);
  });

  it('proxies set detail, data-card, derivatives, and containing libraries with encoded IDs', async () => {
    const handlers = collectHandlers(documentSetRoutes);
    const res = makeRes();

    await handlers.get('GET /document-sets/:documentSetId')!(makeReq({ params: { documentSetId: 'set/1' } }), res);
    expect(lastCall(requestSpy).url).toBe('http://backend.test/api/v1/document-sets/set%2F1');

    await handlers.get('GET /document-sets/:documentSetId/data-card')!(
      makeReq({ params: { documentSetId: 'set/1' } }),
      res
    );
    expect(lastCall(requestSpy).url).toBe('http://backend.test/api/v1/document-sets/set%2F1/data-card');

    await handlers.get('GET /document-sets/:documentSetId/derivatives')!(
      makeReq({ params: { documentSetId: 'set/1' } }),
      res
    );
    expect(lastCall(requestSpy).url).toBe('http://backend.test/api/v1/document-sets/set%2F1/derivatives');

    await handlers.get('GET /document-sets/:documentSetId/document-libraries')!(
      makeReq({ params: { documentSetId: 'set/1' }, query: { project_id: 'proj-2', limit: '10', offset: '0' } }),
      res
    );
    expect(lastCall(requestSpy).url).toBe(
      'http://backend.test/api/v1/document-sets/set%2F1/document-libraries?project_id=proj-2&limit=10&offset=0'
    );
  });

  it('omits unset filters so context-free containing-library calls omit project_id', async () => {
    const handler = collectHandlers(documentSetRoutes).get('GET /document-sets/:documentSetId/document-libraries')!;
    const res = makeRes();

    await handler(makeReq({ params: { documentSetId: 'set-1' }, query: {} }), res);

    expect(lastCall(requestSpy).url).toBe('http://backend.test/api/v1/document-sets/set-1/document-libraries');
  });

  it('preserves empty string project_id so the backend rejects it instead of falling back globally', async () => {
    const handler = collectHandlers(documentSetRoutes).get('GET /document-sets')!;
    const res = makeRes();

    await handler(makeReq({ query: { project_id: '' } }), res);

    expect(lastCall(requestSpy).url).toBe('http://backend.test/api/v1/document-sets?project_id=');
  });
});
