import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import axios, { AxiosError, type AxiosResponse } from 'axios';
import { routes as documentLibraryRoutes } from '../../../server/controllers/document-library-controller';
import { routes as documentSetRoutes } from '../../../server/controllers/document-set-controller';
import { routes as retrievalAgentRoutes } from '../../../server/controllers/retrieval-agent-controller';
import { collectHandlers, makeReq, makeRes } from '../../utils/bffControllerHarness';

type UpstreamCall = { url: string; headers: Record<string, string> };

const NEW_ROUTES = [
  { name: 'library list', register: documentLibraryRoutes, key: 'GET /document-libraries' },
  { name: 'library membership PUT', register: documentLibraryRoutes, key: 'PUT /document-libraries/:libraryId/document-sets' },
  { name: 'library membership DELETE', register: documentLibraryRoutes, key: 'DELETE /document-libraries/:libraryId/document-sets' },
  { name: 'set data card', register: documentSetRoutes, key: 'GET /document-sets/:documentSetId/data-card' },
  { name: 'set derivatives', register: documentSetRoutes, key: 'GET /document-sets/:documentSetId/derivatives' },
  { name: 'agent submit', register: retrievalAgentRoutes, key: 'POST /retrieval/agent/search' },
  { name: 'agent poll', register: retrievalAgentRoutes, key: 'GET /retrieval/agent/search/result/:query_id' },
];

const requestFor = (headers: Record<string, string>) =>
  makeReq({
    headers,
    params: { libraryId: 'lib-1', documentSetId: 'set-1', query_id: 'q-1' },
    query: { document_sets_ids: 'set-1' },
    body: { document_library_id: 'lib-1', query: 'question' },
  });

const upstreamCalls = (spy: ReturnType<typeof vi.spyOn>): UpstreamCall[] =>
  spy.mock.calls.map((call: unknown[]) => call[0] as UpstreamCall);

describe('document asset and agent routes across sessions', () => {
  let requestSpy: ReturnType<typeof vi.spyOn>;

  beforeEach(() => {
    process.env.BACKEND_API_URL = 'http://backend.test';
    requestSpy = vi.spyOn(axios, 'request').mockResolvedValue({ status: 200, data: {} } as AxiosResponse);
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it.each(NEW_ROUTES)('sends no credential or CSRF header for a local request without them: $name', async ({ register, key }) => {
    await collectHandlers(register).get(key)!(requestFor({}), makeRes());

    const [call] = upstreamCalls(requestSpy);
    expect(call.headers).not.toHaveProperty('Cookie');
    expect(call.headers).not.toHaveProperty('Authorization');
    expect(call.headers).not.toHaveProperty('X-Requested-With');
  });

  it('keeps two concurrent cookie sessions and a bearer caller apart on library, set and agent routes', async () => {
    const library = collectHandlers(documentLibraryRoutes).get('PUT /document-libraries/:libraryId/document-sets')!;
    const dataCard = collectHandlers(documentSetRoutes).get('GET /document-sets/:documentSetId/data-card')!;
    const submit = collectHandlers(retrievalAgentRoutes).get('POST /retrieval/agent/search')!;
    const sessionA = { cookie: 'docpipe_access_token=session-a', 'x-requested-with': 'XMLHttpRequest' };
    const sessionB = { cookie: 'docpipe_access_token=session-b', 'x-requested-with': 'XMLHttpRequest' };

    await Promise.all([
      library(requestFor(sessionA), makeRes()),
      dataCard(requestFor(sessionB), makeRes()),
      submit(requestFor({ authorization: 'Bearer caller-c' }), makeRes()),
    ]);

    const [libraryCall, dataCardCall, submitCall] = upstreamCalls(requestSpy);
    expect(libraryCall.headers.Cookie).toBe('docpipe_access_token=session-a');
    expect(libraryCall.headers).not.toHaveProperty('Authorization');
    expect(dataCardCall.headers.Cookie).toBe('docpipe_access_token=session-b');
    expect(dataCardCall.headers).not.toHaveProperty('Authorization');
    expect(submitCall.headers.Authorization).toBe('Bearer caller-c');
    expect(submitCall.headers).not.toHaveProperty('Cookie');
    expect(axios.defaults.headers.common).not.toHaveProperty('Cookie');
    expect(axios.defaults.headers.common).not.toHaveProperty('Authorization');
  });

  it('does not carry the credentials of an earlier request into a later one on the same route', async () => {
    const poll = collectHandlers(retrievalAgentRoutes).get('GET /retrieval/agent/search/result/:query_id')!;

    await poll(requestFor({ authorization: 'Bearer caller-a', cookie: 'docpipe_access_token=session-a' }), makeRes());
    await poll(requestFor({}), makeRes());

    const [first, second] = upstreamCalls(requestSpy);
    expect(first.headers.Authorization).toBe('Bearer caller-a');
    expect(first.headers.Cookie).toBe('docpipe_access_token=session-a');
    expect(second.headers).not.toHaveProperty('Authorization');
    expect(second.headers).not.toHaveProperty('Cookie');
  });

  it.each([
    { name: 'agent submit', register: retrievalAgentRoutes, key: 'POST /retrieval/agent/search' },
    { name: 'membership PUT', register: documentLibraryRoutes, key: 'PUT /document-libraries/:libraryId/document-sets' },
    { name: 'data card', register: documentSetRoutes, key: 'GET /document-sets/:documentSetId/data-card' },
  ])('relays the backend 401 and 403 bodies unchanged without adding credentials: $name', async ({ register, key }) => {
    const handler = collectHandlers(register).get(key)!;

    for (const status of [401, 403]) {
      const body = { errors: [{ code: status === 401 ? 'unauthorized' : 'forbidden', message: 'Refused.' }] };
      requestSpy.mockRejectedValueOnce(Object.assign(new AxiosError('refused'), { response: { status, data: body } }));
      const res = makeRes();

      await handler(requestFor({}), res);

      expect(res.status).toHaveBeenCalledWith(status);
      expect(res.json).toHaveBeenCalledWith(body);
    }
    for (const call of upstreamCalls(requestSpy)) {
      expect(call.headers).not.toHaveProperty('Cookie');
      expect(call.headers).not.toHaveProperty('Authorization');
    }
  });
});
