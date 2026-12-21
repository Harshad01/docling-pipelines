import { http, HttpResponse } from 'msw';
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  addLibraryDocumentSets,
  getDocumentLibraries,
  getDocumentLibrary,
  getDocumentSet,
  getDocumentSetDataCard,
  getDocumentSetDerivatives,
  getDocumentSetLibraries,
  getDocumentSets,
  getLibraryDocumentSets,
  removeLibraryDocumentSets,
} from '@/services/api/actions/document-assets-actions';
import { logUtil } from '@/utils/logger';
import { server } from '../../../../mocks/server';

describe('document-assets-actions', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('lists libraries with project_id, document_set_id, limit, and offset', async () => {
    let capturedUrl = '';
    server.use(
      http.get('http://localhost:3000/api/document-libraries', ({ request }) => {
        capturedUrl = request.url;
        return HttpResponse.json([{ library_id: 'lib-1', name: 'Alpha', project_id: 'p-1', document_set_ids: [] }]);
      })
    );

    const response = await getDocumentLibraries({
      projectId: 'p-1',
      documentSetId: 's-1',
      limit: 25,
      offset: 50,
    });

    const parsed = new URL(capturedUrl);
    expect(parsed.pathname).toBe('/api/document-libraries');
    expect(parsed.searchParams.get('project_id')).toBe('p-1');
    expect(parsed.searchParams.get('document_set_id')).toBe('s-1');
    expect(parsed.searchParams.get('limit')).toBe('25');
    expect(parsed.searchParams.get('offset')).toBe('50');
    expect(response.data[0]?.library_id).toBe('lib-1');
  });

  it('encodes resource IDs for library and set reads', async () => {
    const requestedPaths: string[] = [];
    server.use(
      http.get('http://localhost:3000/api/document-libraries/:libraryId', ({ request }) => {
        requestedPaths.push(new URL(request.url).pathname);
        return HttpResponse.json({ library_id: 'lib/1', name: 'L', document_set_ids: [], project_id: null });
      }),
      http.get('http://localhost:3000/api/document-libraries/:libraryId/document-sets', ({ request }) => {
        requestedPaths.push(new URL(request.url).pathname);
        return HttpResponse.json({ document_sets: [] });
      }),
      http.get('http://localhost:3000/api/document-sets', ({ request }) => {
        requestedPaths.push(`${new URL(request.url).pathname}${new URL(request.url).search}`);
        return HttpResponse.json({ items: [], total: 0, limit: 10, offset: 0 });
      }),
      http.get('http://localhost:3000/api/document-sets/:documentSetId', ({ request }) => {
        requestedPaths.push(new URL(request.url).pathname);
        return HttpResponse.json({ id: 'set/1', name: 'S', storage_backend: 'duckdb', total_documents: 0, total_size_bytes: 0, total_pages: 0, created_at: '', updated_at: '', metadata: {} });
      }),
      http.get('http://localhost:3000/api/document-sets/:documentSetId/data-card', ({ request }) => {
        requestedPaths.push(new URL(request.url).pathname);
        return HttpResponse.json({ propagate_source_acls: null, flows: [] });
      }),
      http.get('http://localhost:3000/api/document-sets/:documentSetId/derivatives', ({ request }) => {
        requestedPaths.push(new URL(request.url).pathname);
        return HttpResponse.json({ vector_stores: [], graph_stores: [], acl_state: 'unknown', acl_protected: true, conflicts: [] });
      }),
      http.get('http://localhost:3000/api/document-sets/:documentSetId/document-libraries', ({ request }) => {
        requestedPaths.push(`${new URL(request.url).pathname}${new URL(request.url).search}`);
        return HttpResponse.json([]);
      })
    );

    await getDocumentLibrary('lib/1');
    await getLibraryDocumentSets('lib/1');
    await getDocumentSets({ projectId: 'proj-1', limit: 10, offset: 0 });
    await getDocumentSet('set/1');
    await getDocumentSetDataCard('set/1');
    await getDocumentSetDerivatives('set/1');
    await getDocumentSetLibraries('set/1', { projectId: 'proj-1', limit: 5, offset: 0 });

    expect(requestedPaths).toEqual([
      '/api/document-libraries/lib%2F1',
      '/api/document-libraries/lib%2F1/document-sets',
      '/api/document-sets?project_id=proj-1&limit=10&offset=0',
      '/api/document-sets/set%2F1',
      '/api/document-sets/set%2F1/data-card',
      '/api/document-sets/set%2F1/derivatives',
      '/api/document-sets/set%2F1/document-libraries?project_id=proj-1&limit=5&offset=0',
    ]);
  });

  it('sends document_sets_ids and X-Requested-With on membership PUT and DELETE and accepts 204', async () => {
    const captured: Array<{ method: string; query: string | null; csrf: string | null }> = [];
    server.use(
      http.put('http://localhost:3000/api/document-libraries/:libraryId/document-sets', ({ request }) => {
        captured.push({
          method: 'PUT',
          query: new URL(request.url).searchParams.get('document_sets_ids'),
          csrf: request.headers.get('X-Requested-With'),
        });
        return new HttpResponse(null, { status: 204 });
      }),
      http.delete('http://localhost:3000/api/document-libraries/:libraryId/document-sets', ({ request }) => {
        captured.push({
          method: 'DELETE',
          query: new URL(request.url).searchParams.get('document_sets_ids'),
          csrf: request.headers.get('X-Requested-With'),
        });
        return new HttpResponse(null, { status: 204 });
      })
    );

    const putRes = await addLibraryDocumentSets('lib-1', ['set-a', 'set-b']);
    const delRes = await removeLibraryDocumentSets('lib-1', ['set-a']);

    expect(putRes.status).toBe(204);
    expect(delRes.status).toBe(204);
    expect(captured).toEqual([
      { method: 'PUT', query: 'set-a,set-b', csrf: 'XMLHttpRequest' },
      { method: 'DELETE', query: 'set-a', csrf: 'XMLHttpRequest' },
    ]);
  });

  it('does not log an error when a request is aborted via AbortController', async () => {
    const errorLogSpy = vi.spyOn(logUtil, 'error').mockImplementation(() => undefined);
    const controller = new AbortController();
    controller.abort();

    await expect(getDocumentLibrary('lib-1', { signal: controller.signal })).rejects.toThrow();
    expect(errorLogSpy).not.toHaveBeenCalled();
  });
});
