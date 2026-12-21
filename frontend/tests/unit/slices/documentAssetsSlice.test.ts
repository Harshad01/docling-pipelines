import { configureStore } from '@reduxjs/toolkit';
import { http, HttpResponse } from 'msw';
import { afterEach, describe, expect, it, vi } from 'vitest';
import documentAssetsReducer, {
  addLibrarySets,
  containingLibrariesCacheKey,
  fetchContainingLibraries,
  fetchDocumentSet,
  fetchLibrary,
  fetchLibrarySets,
  fetchProjectLibraries,
  fetchProjectSets,
  removeLibrarySets,
  selectContainingLibraries,
  selectLibraryMembers,
  selectProjectLibraries,
  selectProjectSets,
} from '@/slices/documentAssetsSlice';
import type { DocumentLibraryResponse, DocumentSetResponse } from '@/types';
import { server } from '../../mocks/server';

const makeLibrary = (overrides: Partial<DocumentLibraryResponse> = {}): DocumentLibraryResponse => ({
  library_id: 'lib-1',
  name: 'Alpha Library',
  description: null,
  purpose: null,
  original_size: null,
  final_size: null,
  tags: [],
  created_by: null,
  href: null,
  document_set_ids: [],
  project_id: 'proj-1',
  ...overrides,
});

const makeSet = (overrides: Partial<DocumentSetResponse> = {}): DocumentSetResponse => ({
  id: 'set-1',
  name: 'Support Set',
  description: 'Support docs',
  storage_backend: 'duckdb',
  database_path: null,
  table_name: 'support_set',
  total_documents: 3,
  total_size_bytes: 1024,
  total_pages: 10,
  created_at: '2026-04-01T10:00:00Z',
  updated_at: '2026-04-01T11:00:00Z',
  metadata: {},
  ...overrides,
});

const createSliceStore = () =>
  configureStore({
    reducer: { documentAssets: documentAssetsReducer },
  });

describe('documentAssetsSlice normalization and request scoping (3.1)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('keeps unloaded distinct from loaded-empty and scopes project lists independently', async () => {
    const store = createSliceStore();
    expect(selectProjectLibraries(store.getState(), 'proj-a').status).toBe('idle');
    expect(selectProjectSets(store.getState(), 'proj-a').status).toBe('idle');

    server.use(
      http.get('http://localhost:3000/api/document-libraries', ({ request }) => {
        const projectId = new URL(request.url).searchParams.get('project_id');
        if (projectId === 'proj-empty') {
          return HttpResponse.json([]);
        }
        return HttpResponse.json([makeLibrary({ library_id: 'lib-a', project_id: 'proj-a' })]);
      })
    );

    await store.dispatch(fetchProjectLibraries({ projectId: 'proj-empty', limit: 10, offset: 0 }));
    await store.dispatch(fetchProjectLibraries({ projectId: 'proj-a', limit: 10, offset: 0 }));

    expect(selectProjectLibraries(store.getState(), 'proj-empty')).toMatchObject({
      status: 'loaded',
      ids: [],
    });
    expect(selectProjectLibraries(store.getState(), 'proj-a')).toMatchObject({
      status: 'loaded',
      ids: ['lib-a'],
    });
  });

  it('stores one canonical set record shared by two libraries while keeping separate member lists and derivative flags', async () => {
    const store = createSliceStore();
    server.use(
      http.get('http://localhost:3000/api/document-libraries/:libraryId/document-sets', ({ params }) => {
        const libId = String(params.libraryId);
        return HttpResponse.json({
          document_sets: [
            {
              id: 'shared-set',
              name: 'Shared Set',
              container_id: null,
              container_type: null,
              description: 'Shared description',
              documents: { size: 10, count: 1 },
              tags: [],
              propagate_source_acls: libId === 'lib-1',
              is_derivative_available: libId === 'lib-1',
            },
          ],
        });
      })
    );

    await store.dispatch(fetchLibrarySets({ libraryId: 'lib-1' }));
    await store.dispatch(fetchLibrarySets({ libraryId: 'lib-2' }));

    const state = store.getState().documentAssets;
    expect(Object.keys(state.sets)).toEqual(['shared-set']);
    expect(state.libraryMembers['lib-1']?.ids).toEqual(['shared-set']);
    expect(state.libraryMembers['lib-2']?.ids).toEqual(['shared-set']);
    expect(state.libraryMembers['lib-1']?.memberMetaBySetId['shared-set']?.is_derivative_available).toBe(true);
    expect(state.libraryMembers['lib-2']?.memberMetaBySetId['shared-set']?.is_derivative_available).toBe(false);
  });

  it('never mixes rows between projects when switching while a request is pending', async () => {
    const store = createSliceStore();
    let resolveFirst!: () => void;
    const firstGate = new Promise<void>((resolve) => {
      resolveFirst = resolve;
    });

    server.use(
      http.get('http://localhost:3000/api/document-libraries', async ({ request }) => {
        const projectId = new URL(request.url).searchParams.get('project_id');
        if (projectId === 'proj-1') {
          await firstGate;
          return HttpResponse.json([makeLibrary({ library_id: 'lib-p1', project_id: 'proj-1' })]);
        }
        return HttpResponse.json([makeLibrary({ library_id: 'lib-p2', project_id: 'proj-2' })]);
      })
    );

    const first = store.dispatch(fetchProjectLibraries({ projectId: 'proj-1', limit: 10, offset: 0 }));
    const second = store.dispatch(fetchProjectLibraries({ projectId: 'proj-2', limit: 10, offset: 0 }));
    await second;

    expect(selectProjectLibraries(store.getState(), 'proj-2').ids).toEqual(['lib-p2']);
    expect(selectProjectLibraries(store.getState(), 'proj-1').status).toBe('loading');
    expect(selectProjectLibraries(store.getState(), 'proj-1').ids).toEqual([]);

    resolveFirst();
    await first;
    expect(selectProjectLibraries(store.getState(), 'proj-1').ids).toEqual(['lib-p1']);
    expect(selectProjectLibraries(store.getState(), 'proj-2').ids).toEqual(['lib-p2']);
  });

  it('rejects stale responses when an older request finishes after a newer request for the same project', async () => {
    const store = createSliceStore();
    let releaseFirst!: () => void;
    let call = 0;

    server.use(
      http.get('http://localhost:3000/api/document-sets', async () => {
        call += 1;
        if (call === 1) {
          await new Promise<void>((resolve) => {
            releaseFirst = resolve;
          });
          return HttpResponse.json({
            items: [makeSet({ id: 'old-set', name: 'Old' })],
            total: 1,
            limit: 10,
            offset: 0,
          });
        }
        return HttpResponse.json({
          items: [makeSet({ id: 'new-set', name: 'New' })],
          total: 1,
          limit: 10,
          offset: 0,
        });
      })
    );

    const staleReq = store.dispatch(fetchProjectSets({ projectId: 'proj-1', limit: 10, offset: 0 }));
    const freshReq = store.dispatch(fetchProjectSets({ projectId: 'proj-1', limit: 10, offset: 0 }));
    await freshReq;
    releaseFirst();
    await staleReq;

    expect(selectProjectSets(store.getState(), 'proj-1').ids).toEqual(['new-set']);
    expect(store.getState().documentAssets.sets['new-set']?.name).toBe('New');
  });

  it('does not record an error state when a request is aborted', async () => {
    const store = createSliceStore();
    const pending = store.dispatch(fetchLibrary({ libraryId: 'lib-abort' }));
    pending.abort();
    await pending;

    expect(store.getState().documentAssets.libraryDetail['lib-abort']?.error).toBeNull();
    expect(store.getState().documentAssets.libraryDetail['lib-abort']?.status).toBe('idle');
  });

  it('loads document set detail and containing libraries under separate cache keys', async () => {
    const store = createSliceStore();
    server.use(
      http.get('http://localhost:3000/api/document-sets/:id', () => HttpResponse.json(makeSet({ id: 'set-9' }))),
      http.get('http://localhost:3000/api/document-sets/:id/document-libraries', ({ request }) => {
        const projectId = new URL(request.url).searchParams.get('project_id');
        return HttpResponse.json([
          makeLibrary({ library_id: projectId ? 'lib-proj' : 'lib-all', project_id: projectId }),
        ]);
      })
    );

    await store.dispatch(fetchDocumentSet({ documentSetId: 'set-9' }));
    await store.dispatch(fetchContainingLibraries({ documentSetId: 'set-9', projectId: 'proj-1', limit: 10, offset: 0 }));
    await store.dispatch(fetchContainingLibraries({ documentSetId: 'set-9', limit: 10, offset: 0 }));

    const state = store.getState().documentAssets;
    expect(state.sets['set-9']?.total_documents).toBe(3);
    expect(state.containingLibraries[containingLibrariesCacheKey('set-9', 'proj-1')]?.ids).toEqual(['lib-proj']);
    expect(state.containingLibraries[containingLibrariesCacheKey('set-9', null)]?.ids).toEqual(['lib-all']);
  });
});

describe('documentAssetsSlice membership mutations and invalidation (3.2)', () => {
  it('invalidates and refreshes library members (including is_derivative_available) and containing libraries after add', async () => {
    const store = createSliceStore();
    let memberCalls = 0;
    let containingCalls = 0;

    server.use(
      http.get('http://localhost:3000/api/document-libraries/lib-1', () =>
        HttpResponse.json(makeLibrary({ library_id: 'lib-1', document_set_ids: ['set-1'] }))
      ),
      http.get('http://localhost:3000/api/document-libraries/lib-1/document-sets', () => {
        memberCalls += 1;
        if (memberCalls === 1) {
          return HttpResponse.json({
            document_sets: [
              {
                id: 'set-1',
                name: 'Set 1',
                container_id: null,
                container_type: null,
                description: null,
                documents: null,
                tags: [],
                propagate_source_acls: false,
                is_derivative_available: false,
              },
            ],
          });
        }
        return HttpResponse.json({
          document_sets: [
            {
              id: 'set-1',
              name: 'Set 1',
              container_id: null,
              container_type: null,
              description: null,
              documents: null,
              tags: [],
              propagate_source_acls: false,
              is_derivative_available: true,
            },
            {
              id: 'set-2',
              name: 'Set 2',
              container_id: null,
              container_type: null,
              description: null,
              documents: null,
              tags: [],
              propagate_source_acls: true,
              is_derivative_available: true,
            },
          ],
        });
      }),
      http.get('http://localhost:3000/api/document-sets/set-2/document-libraries', () => {
        containingCalls += 1;
        return HttpResponse.json(
          containingCalls === 1 ? [] : [makeLibrary({ library_id: 'lib-1', document_set_ids: ['set-1', 'set-2'] })]
        );
      }),
      http.put('http://localhost:3000/api/document-libraries/lib-1/document-sets', () =>
        new HttpResponse(null, { status: 204 })
      )
    );

    await store.dispatch(fetchLibrary({ libraryId: 'lib-1' }));
    await store.dispatch(fetchLibrarySets({ libraryId: 'lib-1' }));
    await store.dispatch(fetchContainingLibraries({ documentSetId: 'set-2', projectId: 'proj-1' }));

    await store.dispatch(addLibrarySets({ libraryId: 'lib-1', documentSetIds: ['set-2'] }));

    expect(memberCalls).toBe(2);
    expect(containingCalls).toBe(2);
    expect(selectLibraryMembers(store.getState(), 'lib-1').ids).toEqual(['set-1', 'set-2']);
    expect(selectLibraryMembers(store.getState(), 'lib-1').memberMetaBySetId['set-1']?.is_derivative_available).toBe(true);
    expect(selectLibraryMembers(store.getState(), 'lib-1').stale).toBe(false);
    expect(selectContainingLibraries(store.getState(), 'set-2', 'proj-1').ids).toEqual(['lib-1']);
    expect(selectContainingLibraries(store.getState(), 'set-2', 'proj-1').stale).toBe(false);
  });

  it('invalidates and refreshes affected views after remove without deleting the canonical set', async () => {
    const store = createSliceStore();
    let memberCalls = 0;
    let containingCalls = 0;

    server.use(
      http.get('http://localhost:3000/api/document-libraries/lib-1/document-sets', () => {
        memberCalls += 1;
        return HttpResponse.json({
          document_sets:
            memberCalls === 1
              ? [
                  {
                    id: 'set-1',
                    name: 'Set 1',
                    container_id: null,
                    container_type: null,
                    description: null,
                    documents: null,
                    tags: [],
                    propagate_source_acls: true,
                    is_derivative_available: true,
                  },
                ]
              : [],
        });
      }),
      http.get('http://localhost:3000/api/document-sets/set-1/document-libraries', () => {
        containingCalls += 1;
        return HttpResponse.json(containingCalls === 1 ? [makeLibrary({ library_id: 'lib-1' })] : []);
      }),
      http.delete('http://localhost:3000/api/document-libraries/lib-1/document-sets', () =>
        new HttpResponse(null, { status: 204 })
      )
    );

    await store.dispatch(fetchLibrarySets({ libraryId: 'lib-1' }));
    await store.dispatch(fetchContainingLibraries({ documentSetId: 'set-1' }));

    await store.dispatch(removeLibrarySets({ libraryId: 'lib-1', documentSetIds: ['set-1'] }));

    expect(memberCalls).toBe(2);
    expect(containingCalls).toBe(2);
    expect(selectLibraryMembers(store.getState(), 'lib-1').ids).toEqual([]);
    expect(selectContainingLibraries(store.getState(), 'set-1').ids).toEqual([]);
    expect(store.getState().documentAssets.sets['set-1']?.name).toBe('Set 1');
  });

  it('preserves confirmed rows and records mutation error when add or remove fails', async () => {
    const store = createSliceStore();
    server.use(
      http.get('http://localhost:3000/api/document-libraries/lib-1/document-sets', () =>
        HttpResponse.json({
          document_sets: [
            {
              id: 'set-1',
              name: 'Set 1',
              container_id: null,
              container_type: null,
              description: null,
              documents: null,
              tags: [],
              propagate_source_acls: true,
              is_derivative_available: true,
            },
          ],
        })
      ),
      http.put('http://localhost:3000/api/document-libraries/lib-1/document-sets', () =>
        HttpResponse.json({ errors: [{ code: 'document_library_invalid_data', message: 'Wrong project' }] }, { status: 400 })
      ),
      http.delete('http://localhost:3000/api/document-libraries/lib-1/document-sets', () =>
        HttpResponse.json({ errors: [{ code: 'internal_error', message: 'Delete failed' }] }, { status: 500 })
      )
    );

    await store.dispatch(fetchLibrarySets({ libraryId: 'lib-1' }));
    await store.dispatch(addLibrarySets({ libraryId: 'lib-1', documentSetIds: ['set-wrong'] }));
    expect(selectLibraryMembers(store.getState(), 'lib-1').ids).toEqual(['set-1']);
    expect(store.getState().documentAssets.membershipMutations['lib-1']?.error).toMatchObject({
      status: 400,
      code: 'document_library_invalid_data',
    });

    await store.dispatch(removeLibrarySets({ libraryId: 'lib-1', documentSetIds: ['set-1'] }));
    expect(selectLibraryMembers(store.getState(), 'lib-1').ids).toEqual(['set-1']);
    expect(store.getState().documentAssets.membershipMutations['lib-1']?.error).toMatchObject({
      status: 500,
      code: 'internal_error',
    });
  });
});
