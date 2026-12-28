/**
 * Normalized Redux state for document libraries, document sets, data cards,
 * derivatives, containing-library lookups, and membership mutations.
 * Thunks live in `./documentAssetsThunks`; ephemeral chat state lives in `./documentAssetsChat`.
 */

import {
  createSlice,
  type ActionReducerMapBuilder,
  type AsyncThunk,
  type Draft,
  type UnknownAction,
} from '@reduxjs/toolkit';
import type {
  CanonicalDocumentSet,
  ContainingLibrariesState,
  DocumentAssetsState,
  DocumentLibraryResponse,
  LibraryMemberMeta,
  LibraryMembersState,
  NormalizedApiError,
  PagedIdListState,
  ResourceRequestState,
  ResourceValueState,
} from '@/types';
import { chatReducer, initialChatSession } from './documentAssetsChat';
import {
  addLibrarySets,
  fetchContainingLibraries,
  fetchDataCard,
  fetchDocumentSet,
  fetchLibrary,
  fetchLibrarySets,
  fetchProjectLibraries,
  fetchProjectSets,
  fetchSetDerivatives,
  removeLibrarySets,
  type DocumentAssetsSliceState,
  type MembershipThunk,
} from './documentAssetsThunks';

const DEFAULT_PAGE_LIMIT = 100;

type RequestMetaAction = { meta: { aborted?: boolean }; payload?: NormalizedApiError };

const emptyPagedList = (limit = DEFAULT_PAGE_LIMIT, offset = 0): PagedIdListState => ({
  status: 'idle', ids: [], limit, offset, total: null, error: null, requestId: null,
});

const emptyRequestState = (): ResourceRequestState => ({
  status: 'idle', error: null, requestId: null,
});

const emptyValueState = <T>(): ResourceValueState<T> => ({
  status: 'idle', data: null, error: null, requestId: null,
});

const emptyLibraryMembers = (): LibraryMembersState => ({
  status: 'idle', ids: [], memberMetaBySetId: {}, stale: false, error: null, requestId: null,
});

const emptyContainingLibraries = (
  documentSetId: string,
  projectId: string | null,
  limit = DEFAULT_PAGE_LIMIT,
  offset = 0
): ContainingLibrariesState => ({
  status: 'idle', documentSetId, projectId, ids: [], limit, offset, stale: false, error: null, requestId: null,
});

export const containingLibrariesCacheKey = (
  documentSetId: string,
  projectId?: string | null
): string => `${encodeURIComponent(documentSetId)}::${projectId ? encodeURIComponent(projectId) : '__all__'}`;

export const initialDocumentAssetsState: DocumentAssetsState = {
  libraries: {},
  sets: {},
  projectLibraries: {},
  projectSets: {},
  libraryDetail: {},
  libraryMembers: {},
  membershipMutations: {},
  setDetail: {},
  dataCards: {},
  derivatives: {},
  containingLibraries: {},
  chat: initialChatSession(),
};

const mergeCanonicalSet = (
  existing: CanonicalDocumentSet | undefined,
  incoming: CanonicalDocumentSet
): CanonicalDocumentSet => (existing ? { ...existing, ...incoming } : incoming);

const indexLibraries = (
  libraries: readonly DocumentLibraryResponse[]
): { ids: string[]; byId: Record<string, DocumentLibraryResponse> } => {
  const ids: string[] = [];
  const byId: Record<string, DocumentLibraryResponse> = {};
  for (const library of libraries) {
    if (library.library_id === null) {
      continue;
    }
    byId[library.library_id] = library;
    ids.push(library.library_id);
  }
  return { ids, byId };
};

const isAbortedAction = (action: RequestMetaAction): boolean =>
  Boolean(action.meta.aborted) || action.payload?.code === 'aborted';

const isCurrentRequest = <T extends ResourceRequestState>(
  entry: T | undefined,
  requestId: string
): entry is T => entry?.requestId === requestId;

const withPending = <T extends ResourceRequestState>(entry: T, requestId: string): T => ({
  ...entry,
  status: 'loading',
  error: null,
  requestId,
});

const withLoaded = <T extends ResourceRequestState>(entry: T): T => ({
  ...entry,
  status: 'loaded',
  error: null,
});

const withFailed = <T extends ResourceRequestState>(
  entry: T,
  action: RequestMetaAction,
  hasData: boolean
): T => {
  if (isAbortedAction(action)) {
    return { ...entry, status: hasData ? 'loaded' : 'idle', error: null };
  }
  return { ...entry, status: 'error', error: action.payload ?? null };
};

const withStaleContaining = (
  containing: Record<string, ContainingLibrariesState>,
  affectedIds: ReadonlySet<string>
): Record<string, ContainingLibrariesState> => {
  const next: Record<string, ContainingLibrariesState> = {};
  for (const [key, entry] of Object.entries(containing)) {
    next[key] = affectedIds.has(entry.documentSetId) && entry.status !== 'loaded'
      ? { ...entry, stale: true }
      : entry;
  }
  return next;
};

const addResourceCases = <Returned, Arg, Entry extends ResourceRequestState>(
  builder: ActionReducerMapBuilder<DocumentAssetsState>,
  thunk: AsyncThunk<Returned, Arg, { rejectValue: NormalizedApiError }>,
  opts: {
    getMap: (state: Draft<DocumentAssetsState>) => Record<string, Draft<Entry>>;
    getKey: (arg: Arg) => string;
    createEmpty: (arg: Arg) => Draft<Entry>;
    pendingPatch?: (entry: Draft<Entry>, arg: Arg) => Partial<Draft<Entry>>;
    applyFulfilled: (
      state: Draft<DocumentAssetsState>,
      entry: Draft<Entry>,
      payload: Returned,
      arg: Arg
    ) => Partial<Draft<Entry>>;
    hasData: (state: Draft<DocumentAssetsState>, entry: Draft<Entry>, arg: Arg) => boolean;
  }
): void => {
  builder
    .addCase(thunk.pending, (state, { meta }) => {
      const map = opts.getMap(state);
      const key = opts.getKey(meta.arg);
      const base = map[key] ?? opts.createEmpty(meta.arg);
      const patch = opts.pendingPatch?.(base, meta.arg);
      map[key] = withPending(patch ? { ...base, ...patch } : base, meta.requestId);
    })
    .addCase(thunk.fulfilled, (state, { meta, payload }) => {
      const map = opts.getMap(state);
      const key = opts.getKey(meta.arg);
      const entry = map[key];
      if (!isCurrentRequest(entry, meta.requestId)) {
        return;
      }
      const patch = opts.applyFulfilled(state, entry, payload, meta.arg);
      map[key] = withLoaded({ ...entry, ...patch });
    })
    .addCase(thunk.rejected, (state, action) => {
      const map = opts.getMap(state);
      const key = opts.getKey(action.meta.arg);
      const entry = map[key];
      if (isCurrentRequest(entry, action.meta.requestId)) {
        map[key] = withFailed(entry, action, opts.hasData(state, entry, action.meta.arg));
      }
    });
};

const addMembershipCases = (
  builder: ActionReducerMapBuilder<DocumentAssetsState>,
  thunk: MembershipThunk,
  onFulfilled: (state: Draft<DocumentAssetsState>, libraryId: string, documentSetIds: string[]) => void
): void => {
  builder
    .addCase(thunk.pending, (state, { meta }) => {
      state.membershipMutations[meta.arg.libraryId] = { loading: true, error: null };
    })
    .addCase(thunk.fulfilled, (state, { payload }) => {
      state.membershipMutations[payload.libraryId] = { loading: false, error: null };
      onFulfilled(state, payload.libraryId, payload.documentSetIds);
      state.containingLibraries = withStaleContaining(state.containingLibraries, new Set(payload.documentSetIds));
    })
    .addCase(thunk.rejected, (state, action) => {
      state.membershipMutations[action.meta.arg.libraryId] = {
        loading: false,
        error: isAbortedAction(action) ? null : (action.payload ?? null),
      };
    });
};

const assetSlice = createSlice({
  name: 'documentAssets',
  initialState: initialDocumentAssetsState,
  reducers: {},
  extraReducers: (builder) => {
    addResourceCases(builder, fetchProjectLibraries, {
      getMap: (s) => s.projectLibraries,
      getKey: (a) => a.projectId,
      createEmpty: (a) => emptyPagedList(a.limit, a.offset),
      pendingPatch: (_e, a) => ({ limit: a.limit ?? DEFAULT_PAGE_LIMIT, offset: a.offset ?? 0 }),
      applyFulfilled: (state, _e, payload) => {
        const { ids, byId } = indexLibraries(payload);
        state.libraries = { ...state.libraries, ...byId };
        // The list endpoint returns a bare array without a server total.
        return { ids, total: null };
      },
      hasData: (_s, e) => e.ids.length > 0,
    });
    addResourceCases(builder, fetchProjectSets, {
      getMap: (s) => s.projectSets,
      getKey: (a) => a.projectId,
      createEmpty: (a) => emptyPagedList(a.limit, a.offset),
      pendingPatch: (_e, a) => ({ limit: a.limit ?? DEFAULT_PAGE_LIMIT, offset: a.offset ?? 0 }),
      applyFulfilled: (state, _e, payload) => {
        const ids = payload.items.map((setRecord) => {
          state.sets[setRecord.id] = mergeCanonicalSet(state.sets[setRecord.id], setRecord);
          return setRecord.id;
        });
        return { ids, limit: payload.limit, offset: payload.offset, total: payload.total };
      },
      hasData: (_s, e) => e.ids.length > 0,
    });
    addResourceCases(builder, fetchLibrary, {
      getMap: (s) => s.libraryDetail,
      getKey: (a) => a.libraryId,
      createEmpty: emptyRequestState,
      applyFulfilled: (state, _e, payload) => {
        if (payload.library_id !== null) {
          state.libraries[payload.library_id] = payload;
        }
        return {};
      },
      hasData: (s, _e, a) => Boolean(s.libraries[a.libraryId]),
    });
    addResourceCases(builder, fetchLibrarySets, {
      getMap: (s) => s.libraryMembers,
      getKey: (a) => a.libraryId,
      createEmpty: emptyLibraryMembers,
      applyFulfilled: (state, _e, payload) => {
        for (const setRecord of payload.canonicalSets) {
          state.sets[setRecord.id] = mergeCanonicalSet(state.sets[setRecord.id], setRecord);
        }
        const memberMetaBySetId: Record<string, LibraryMemberMeta> = {};
        const ids = payload.members.map((member) => {
          memberMetaBySetId[member.id] = member;
          return member.id;
        });
        const library = state.libraries[payload.libraryId];
        if (library) {
          library.document_set_ids = [...ids];
        }
        return { ids, memberMetaBySetId, stale: false };
      },
      hasData: (_s, e) => e.ids.length > 0,
    });
    addResourceCases(builder, fetchDocumentSet, {
      getMap: (s) => s.setDetail,
      getKey: (a) => a.documentSetId,
      createEmpty: emptyRequestState,
      applyFulfilled: (state, _e, payload) => {
        state.sets[payload.id] = mergeCanonicalSet(state.sets[payload.id], payload);
        return {};
      },
      hasData: (s, _e, a) => Boolean(s.sets[a.documentSetId]),
    });
    addResourceCases(builder, fetchDataCard, {
      getMap: (s) => s.dataCards,
      getKey: (a) => a.documentSetId,
      createEmpty: emptyValueState,
      applyFulfilled: (_s, _e, payload) => ({ data: payload }),
      hasData: (_s, e) => e.data !== null,
    });
    addResourceCases(builder, fetchSetDerivatives, {
      getMap: (s) => s.derivatives,
      getKey: (a) => a.documentSetId,
      createEmpty: emptyValueState,
      applyFulfilled: (_s, _e, payload) => ({ data: payload }),
      hasData: (_s, e) => e.data !== null,
    });
    addResourceCases(builder, fetchContainingLibraries, {
      getMap: (s) => s.containingLibraries,
      getKey: (a) => containingLibrariesCacheKey(a.documentSetId, a.projectId ?? null),
      createEmpty: (a) => emptyContainingLibraries(a.documentSetId, a.projectId ?? null, a.limit, a.offset),
      pendingPatch: (_e, a) => ({ limit: a.limit ?? DEFAULT_PAGE_LIMIT, offset: a.offset ?? 0 }),
      applyFulfilled: (state, _e, payload) => {
        const { ids, byId } = indexLibraries(payload);
        state.libraries = { ...state.libraries, ...byId };
        return { ids, stale: false };
      },
      hasData: (_s, e) => e.ids.length > 0,
    });
    addMembershipCases(builder, addLibrarySets, (s, libraryId, setIds) => {
      const members = s.libraryMembers[libraryId];
      if (members && members.status !== 'loaded') {
        members.stale = true;
      }
      const library = s.libraries[libraryId];
      if (!library) {
        return;
      }
      const nextIds = new Set([...library.document_set_ids, ...setIds]);
      library.document_set_ids = [...nextIds];
    });
    addMembershipCases(builder, removeLibrarySets, (s, libraryId, setIds) => {
      const removed = new Set(setIds);
      const members = s.libraryMembers[libraryId];
      if (members) {
        const nextMeta: Record<string, LibraryMemberMeta> = {};
        for (const [id, meta] of Object.entries(members.memberMetaBySetId)) {
          if (!removed.has(id)) {
            nextMeta[id] = meta;
          }
        }
        members.ids = members.ids.filter((id) => !removed.has(id));
        members.memberMetaBySetId = nextMeta;
        if (members.status !== 'loaded') {
          members.stale = true;
        }
      }
      const library = s.libraries[libraryId];
      if (library) {
        library.document_set_ids = library.document_set_ids.filter((id) => !removed.has(id));
      }
    });
  },
});

export function documentAssetsReducer(
  state: DocumentAssetsState | undefined,
  action: UnknownAction
): DocumentAssetsState {
  const next = assetSlice.reducer(state, action);
  const nextChat = chatReducer(next.chat, action);
  return nextChat === next.chat ? next : { ...next, chat: nextChat };
}

export const selectProjectLibraries = (state: DocumentAssetsSliceState, projectId: string): PagedIdListState =>
  state.documentAssets.projectLibraries[projectId] ?? emptyPagedList();

export const selectProjectSets = (state: DocumentAssetsSliceState, projectId: string): PagedIdListState =>
  state.documentAssets.projectSets[projectId] ?? emptyPagedList();

export const selectLibraryMembers = (state: DocumentAssetsSliceState, libraryId: string): LibraryMembersState =>
  state.documentAssets.libraryMembers[libraryId] ?? emptyLibraryMembers();

export const selectContainingLibraries = (
  state: DocumentAssetsSliceState,
  documentSetId: string,
  projectId?: string | null
): ContainingLibrariesState =>
  state.documentAssets.containingLibraries[containingLibrariesCacheKey(documentSetId, projectId)] ??
  emptyContainingLibraries(documentSetId, projectId ?? null);

export {
  addLibrarySets, fetchContainingLibraries, fetchDataCard, fetchDocumentSet,
  fetchLibrary, fetchLibrarySets, fetchProjectLibraries, fetchProjectSets,
  fetchSetDerivatives, removeLibrarySets,
} from './documentAssetsThunks';
export {
  activateChatSession, buildChatSessionKey, clearChatSession, initialChatSession,
  resetChatSession, runAgentTurn, selectChatSession, type RunAgentTurnArgs,
} from './documentAssetsChat';
export default documentAssetsReducer;
