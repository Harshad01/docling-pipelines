/**
 * Normalized Redux state for document libraries, document sets, data cards,
 * derivatives, containing-library lookups, and ephemeral retrieval-agent chat.
 */

import { createAsyncThunk, createSlice, type PayloadAction } from '@reduxjs/toolkit';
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
import { pollAgentResult, submitAgentQuestion } from '@/services/api/actions/retrieval-agent-actions';
import {
  isAbortError,
  normalizeApiError,
  toCanonicalDocumentSet,
  toCanonicalSetFromSummary,
  toLibraryMemberMeta,
} from '@/services/api/mappers/document-assets-mapper';
import type {
  AgentSearchResponse,
  CanonicalDocumentSet,
  ChatSessionState,
  ContainingLibrariesState,
  DataCardResponse,
  DocumentAssetsState,
  DocumentLibraryResponse,
  DocumentSetDerivativesResponse,
  LibraryMembersState,
  NormalizedApiError,
  PagedIdListState,
  ResourceRequestState,
  ResourceValueState,
} from '@/types';

const DEFAULT_PAGE_LIMIT = 100;
const DEFAULT_POLL_INTERVAL_MS = 1000;

const emptyPagedList = (limit = DEFAULT_PAGE_LIMIT, offset = 0): PagedIdListState => ({
  status: 'idle',
  ids: [],
  limit,
  offset,
  total: null,
  error: null,
  requestId: null,
});

const emptyRequestState = (): ResourceRequestState => ({
  status: 'idle',
  error: null,
  requestId: null,
});

const emptyValueState = <T>(): ResourceValueState<T> => ({
  status: 'idle',
  data: null,
  error: null,
  requestId: null,
});

const emptyLibraryMembers = (): LibraryMembersState => ({
  status: 'idle',
  ids: [],
  memberMetaBySetId: {},
  stale: false,
  error: null,
  requestId: null,
});

const emptyContainingLibraries = (
  documentSetId: string,
  projectId: string | null,
  limit = DEFAULT_PAGE_LIMIT,
  offset = 0
): ContainingLibrariesState => ({
  status: 'idle',
  documentSetId,
  projectId,
  ids: [],
  limit,
  offset,
  stale: false,
  error: null,
  requestId: null,
});

export const initialChatSession = (generation = 0): ChatSessionState => ({
  sessionKey: null,
  principalKey: null,
  libraryId: null,
  generation,
  turns: [],
  pendingTurnId: null,
  isPolling: false,
});

export const containingLibrariesCacheKey = (
  documentSetId: string,
  projectId?: string | null
): string => `${encodeURIComponent(documentSetId)}::${projectId ? encodeURIComponent(projectId) : '__all__'}`;

export const buildChatSessionKey = (principalKey: string, libraryId: string): string =>
  `${encodeURIComponent(principalKey)}::${encodeURIComponent(libraryId)}`;

const delayWithAbort = (ms: number, signal: AbortSignal): Promise<void> =>
  new Promise((resolve, reject) => {
    if (signal.aborted) {
      reject(new DOMException('Aborted', 'AbortError'));
      return;
    }
    const timer = setTimeout(() => {
      signal.removeEventListener('abort', onAbort);
      resolve();
    }, ms);
    const onAbort = (): void => {
      clearTimeout(timer);
      reject(new DOMException('Aborted', 'AbortError'));
    };
    signal.addEventListener('abort', onAbort, { once: true });
  });

const isActiveChatGeneration = (
  chat: ChatSessionState,
  sessionKey: string,
  generation: number
): boolean => chat.sessionKey === sessionKey && chat.generation === generation;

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
): CanonicalDocumentSet => {
  if (!existing) {
    return incoming;
  }
  return { ...existing, ...incoming };
};

const rejectOrIgnoreAbort = (
  error: unknown,
  rejectWithValue: (value: NormalizedApiError) => unknown
): unknown => {
  if (isAbortError(error)) {
    return rejectWithValue({
      status: null,
      code: 'aborted',
      message: 'Request cancelled',
      retriable: false,
    });
  }
  return rejectWithValue(normalizeApiError(error));
};

const isAbortedMeta = (action: { meta: { aborted?: boolean; requestStatus?: string }; payload?: unknown }): boolean =>
  Boolean(action.meta.aborted) || (action.payload as NormalizedApiError | undefined)?.code === 'aborted';

export const fetchProjectLibraries = createAsyncThunk<
  DocumentLibraryResponse[],
  { projectId: string; limit?: number; offset?: number },
  { rejectValue: NormalizedApiError }
>('documentAssets/fetchProjectLibraries', async ({ projectId, limit, offset }, { signal, rejectWithValue }) => {
  try {
    const response = await getDocumentLibraries({ projectId, limit, offset, signal });
    return response.data;
  } catch (error) {
    return rejectOrIgnoreAbort(error, rejectWithValue) as ReturnType<typeof rejectWithValue>;
  }
});

export const fetchProjectSets = createAsyncThunk<
  { items: CanonicalDocumentSet[]; total: number; limit: number; offset: number },
  { projectId: string; limit?: number; offset?: number },
  { rejectValue: NormalizedApiError }
>('documentAssets/fetchProjectSets', async ({ projectId, limit, offset }, { signal, rejectWithValue }) => {
  try {
    const response = await getDocumentSets({ projectId, limit, offset, signal });
    return {
      items: response.data.items.map(toCanonicalDocumentSet),
      total: response.data.total,
      limit: response.data.limit,
      offset: response.data.offset,
    };
  } catch (error) {
    return rejectOrIgnoreAbort(error, rejectWithValue) as ReturnType<typeof rejectWithValue>;
  }
});

export const fetchLibrary = createAsyncThunk<
  DocumentLibraryResponse,
  { libraryId: string },
  { rejectValue: NormalizedApiError }
>('documentAssets/fetchLibrary', async ({ libraryId }, { signal, rejectWithValue }) => {
  try {
    const response = await getDocumentLibrary(libraryId, { signal });
    return response.data;
  } catch (error) {
    return rejectOrIgnoreAbort(error, rejectWithValue) as ReturnType<typeof rejectWithValue>;
  }
});

export const fetchLibrarySets = createAsyncThunk<
  {
    libraryId: string;
    canonicalSets: CanonicalDocumentSet[];
    members: ReturnType<typeof toLibraryMemberMeta>[];
  },
  { libraryId: string },
  { rejectValue: NormalizedApiError }
>('documentAssets/fetchLibrarySets', async ({ libraryId }, { signal, rejectWithValue }) => {
  try {
    const response = await getLibraryDocumentSets(libraryId, { signal });
    const valid = response.data.document_sets.filter((item) => item.id !== null);
    return {
      libraryId,
      canonicalSets: valid.map(toCanonicalSetFromSummary),
      members: valid.map(toLibraryMemberMeta),
    };
  } catch (error) {
    return rejectOrIgnoreAbort(error, rejectWithValue) as ReturnType<typeof rejectWithValue>;
  }
});

export const fetchDocumentSet = createAsyncThunk<
  CanonicalDocumentSet,
  { documentSetId: string },
  { rejectValue: NormalizedApiError }
>('documentAssets/fetchDocumentSet', async ({ documentSetId }, { signal, rejectWithValue }) => {
  try {
    const response = await getDocumentSet(documentSetId, { signal });
    return toCanonicalDocumentSet(response.data);
  } catch (error) {
    return rejectOrIgnoreAbort(error, rejectWithValue) as ReturnType<typeof rejectWithValue>;
  }
});

export const fetchDataCard = createAsyncThunk<
  DataCardResponse,
  { documentSetId: string },
  { rejectValue: NormalizedApiError }
>('documentAssets/fetchDataCard', async ({ documentSetId }, { signal, rejectWithValue }) => {
  try {
    const response = await getDocumentSetDataCard(documentSetId, { signal });
    return response.data;
  } catch (error) {
    return rejectOrIgnoreAbort(error, rejectWithValue) as ReturnType<typeof rejectWithValue>;
  }
});

export const fetchSetDerivatives = createAsyncThunk<
  DocumentSetDerivativesResponse,
  { documentSetId: string },
  { rejectValue: NormalizedApiError }
>('documentAssets/fetchSetDerivatives', async ({ documentSetId }, { signal, rejectWithValue }) => {
  try {
    const response = await getDocumentSetDerivatives(documentSetId, { signal });
    return response.data;
  } catch (error) {
    return rejectOrIgnoreAbort(error, rejectWithValue) as ReturnType<typeof rejectWithValue>;
  }
});

export const fetchContainingLibraries = createAsyncThunk<
  DocumentLibraryResponse[],
  { documentSetId: string; projectId?: string | null; limit?: number; offset?: number },
  { rejectValue: NormalizedApiError }
>('documentAssets/fetchContainingLibraries', async ({ documentSetId, projectId, limit, offset }, { signal, rejectWithValue }) => {
  try {
    const response = await getDocumentSetLibraries(documentSetId, {
      projectId: projectId ?? undefined,
      limit,
      offset,
      signal,
    });
    return response.data;
  } catch (error) {
    return rejectOrIgnoreAbort(error, rejectWithValue) as ReturnType<typeof rejectWithValue>;
  }
});

const refreshAfterMembershipChange = async (
  libraryId: string,
  documentSetIds: readonly string[],
  dispatch: (action: unknown) => unknown,
  getState: () => { documentAssets: DocumentAssetsState }
): Promise<void> => {
  const affectedSetIds = new Set(documentSetIds);
  const cachedContaining = Object.values(getState().documentAssets.containingLibraries).filter((entry) =>
    affectedSetIds.has(entry.documentSetId)
  );
  const refreshes: Array<Promise<unknown>> = [
    dispatch(fetchLibrarySets({ libraryId })) as Promise<unknown>,
    ...cachedContaining.map(
      (entry) =>
        dispatch(
          fetchContainingLibraries({
            documentSetId: entry.documentSetId,
            projectId: entry.projectId,
            limit: entry.limit,
            offset: entry.offset,
          })
        ) as Promise<unknown>
    ),
  ];
  await Promise.allSettled(refreshes);
};

export const addLibrarySets = createAsyncThunk<
  { libraryId: string; documentSetIds: string[] },
  { libraryId: string; documentSetIds: string[] },
  { state: { documentAssets: DocumentAssetsState }; rejectValue: NormalizedApiError }
>('documentAssets/addLibrarySets', async ({ libraryId, documentSetIds }, { dispatch, getState, signal, rejectWithValue }) => {
  try {
    await addLibraryDocumentSets(libraryId, documentSetIds, { signal });
    await refreshAfterMembershipChange(libraryId, documentSetIds, dispatch, getState);
    return { libraryId, documentSetIds };
  } catch (error) {
    return rejectOrIgnoreAbort(error, rejectWithValue) as ReturnType<typeof rejectWithValue>;
  }
});

export const removeLibrarySets = createAsyncThunk<
  { libraryId: string; documentSetIds: string[] },
  { libraryId: string; documentSetIds: string[] },
  { state: { documentAssets: DocumentAssetsState }; rejectValue: NormalizedApiError }
>('documentAssets/removeLibrarySets', async ({ libraryId, documentSetIds }, { dispatch, getState, signal, rejectWithValue }) => {
  try {
    await removeLibraryDocumentSets(libraryId, documentSetIds, { signal });
    await refreshAfterMembershipChange(libraryId, documentSetIds, dispatch, getState);
    return { libraryId, documentSetIds };
  } catch (error) {
    return rejectOrIgnoreAbort(error, rejectWithValue) as ReturnType<typeof rejectWithValue>;
  }
});

interface ChatTurnRef {
  sessionKey: string;
  generation: number;
  turnId: string;
}

const documentAssetsSlice = createSlice({
  name: 'documentAssets',
  initialState: initialDocumentAssetsState,
  reducers: {
    activateChatSession: (
      state,
      action: PayloadAction<{ principalKey: string; libraryId: string }>
    ) => {
      const { principalKey, libraryId } = action.payload;
      const nextKey = buildChatSessionKey(principalKey, libraryId);
      if (state.chat.sessionKey === nextKey) {
        return;
      }
      state.chat = {
        sessionKey: nextKey,
        principalKey,
        libraryId,
        generation: state.chat.generation + 1,
        turns: [],
        pendingTurnId: null,
        isPolling: false,
      };
    },
    resetChatSession: (state) => {
      state.chat.generation += 1;
      state.chat.turns = [];
      state.chat.pendingTurnId = null;
      state.chat.isPolling = false;
    },
    clearChatSession: (state) => {
      state.chat = initialChatSession(state.chat.generation + 1);
    },
    chatTurnStarted: (state, action: PayloadAction<ChatTurnRef & { query: string }>) => {
      const { sessionKey, generation, turnId, query } = action.payload;
      if (!isActiveChatGeneration(state.chat, sessionKey, generation)) {
        return;
      }
      state.chat.turns.push({
        turnId,
        query,
        queryId: null,
        status: 'submitting',
        answer: null,
        error: null,
      });
      state.chat.pendingTurnId = turnId;
      state.chat.isPolling = false;
    },
    chatTurnAccepted: (state, action: PayloadAction<ChatTurnRef & { queryId: string }>) => {
      const { sessionKey, generation, turnId, queryId } = action.payload;
      if (!isActiveChatGeneration(state.chat, sessionKey, generation)) {
        return;
      }
      const turn = state.chat.turns.find((item) => item.turnId === turnId);
      if (!turn) {
        return;
      }
      turn.queryId = queryId;
      turn.status = 'pending';
      state.chat.isPolling = true;
    },
    chatTurnCompleted: (
      state,
      action: PayloadAction<ChatTurnRef & { answer: AgentSearchResponse }>
    ) => {
      const { sessionKey, generation, turnId, answer } = action.payload;
      if (!isActiveChatGeneration(state.chat, sessionKey, generation)) {
        return;
      }
      const turn = state.chat.turns.find((item) => item.turnId === turnId);
      if (!turn) {
        return;
      }
      turn.status = 'completed';
      turn.answer = answer;
      turn.error = null;
      state.chat.pendingTurnId = null;
      state.chat.isPolling = false;
    },
    chatTurnFailed: (
      state,
      action: PayloadAction<ChatTurnRef & { error: NormalizedApiError }>
    ) => {
      const { sessionKey, generation, turnId, error } = action.payload;
      if (!isActiveChatGeneration(state.chat, sessionKey, generation)) {
        return;
      }
      const turn = state.chat.turns.find((item) => item.turnId === turnId);
      if (!turn) {
        return;
      }
      turn.status = 'failed';
      turn.error = error;
      state.chat.pendingTurnId = null;
      state.chat.isPolling = false;
    },
  },
  extraReducers: (builder) => {
    builder
      .addCase(fetchProjectLibraries.pending, (state, action) => {
        const { projectId, limit = DEFAULT_PAGE_LIMIT, offset = 0 } = action.meta.arg;
        const entry = state.projectLibraries[projectId] ?? emptyPagedList(limit, offset);
        entry.status = 'loading';
        entry.limit = limit;
        entry.offset = offset;
        entry.error = null;
        entry.requestId = action.meta.requestId;
        state.projectLibraries[projectId] = entry;
      })
      .addCase(fetchProjectLibraries.fulfilled, (state, action) => {
        const { projectId } = action.meta.arg;
        const entry = state.projectLibraries[projectId];
        if (!entry || entry.requestId !== action.meta.requestId) {
          return;
        }
        const ids: string[] = [];
        for (const library of action.payload) {
          if (library.library_id === null) {
            continue;
          }
          state.libraries[library.library_id] = library;
          ids.push(library.library_id);
        }
        entry.status = 'loaded';
        entry.ids = ids;
        entry.total = ids.length;
        entry.error = null;
      })
      .addCase(fetchProjectLibraries.rejected, (state, action) => {
        const { projectId } = action.meta.arg;
        const entry = state.projectLibraries[projectId];
        if (!entry || entry.requestId !== action.meta.requestId) {
          return;
        }
        if (isAbortedMeta(action)) {
          entry.status = entry.ids.length > 0 ? 'loaded' : 'idle';
          entry.error = null;
          return;
        }
        entry.status = 'error';
        entry.error = action.payload ?? null;
      })
      .addCase(fetchProjectSets.pending, (state, action) => {
        const { projectId, limit = DEFAULT_PAGE_LIMIT, offset = 0 } = action.meta.arg;
        const entry = state.projectSets[projectId] ?? emptyPagedList(limit, offset);
        entry.status = 'loading';
        entry.limit = limit;
        entry.offset = offset;
        entry.error = null;
        entry.requestId = action.meta.requestId;
        state.projectSets[projectId] = entry;
      })
      .addCase(fetchProjectSets.fulfilled, (state, action) => {
        const { projectId } = action.meta.arg;
        const entry = state.projectSets[projectId];
        if (!entry || entry.requestId !== action.meta.requestId) {
          return;
        }
        const ids: string[] = [];
        for (const setRecord of action.payload.items) {
          state.sets[setRecord.id] = mergeCanonicalSet(state.sets[setRecord.id], setRecord);
          ids.push(setRecord.id);
        }
        entry.status = 'loaded';
        entry.ids = ids;
        entry.limit = action.payload.limit;
        entry.offset = action.payload.offset;
        entry.total = action.payload.total;
        entry.error = null;
      })
      .addCase(fetchProjectSets.rejected, (state, action) => {
        const { projectId } = action.meta.arg;
        const entry = state.projectSets[projectId];
        if (!entry || entry.requestId !== action.meta.requestId) {
          return;
        }
        if (isAbortedMeta(action)) {
          entry.status = entry.ids.length > 0 ? 'loaded' : 'idle';
          entry.error = null;
          return;
        }
        entry.status = 'error';
        entry.error = action.payload ?? null;
      })
      .addCase(fetchLibrary.pending, (state, action) => {
        const { libraryId } = action.meta.arg;
        const entry = state.libraryDetail[libraryId] ?? emptyRequestState();
        entry.status = 'loading';
        entry.error = null;
        entry.requestId = action.meta.requestId;
        state.libraryDetail[libraryId] = entry;
      })
      .addCase(fetchLibrary.fulfilled, (state, action) => {
        const { libraryId } = action.meta.arg;
        const entry = state.libraryDetail[libraryId];
        if (!entry || entry.requestId !== action.meta.requestId) {
          return;
        }
        if (action.payload.library_id !== null) {
          state.libraries[action.payload.library_id] = action.payload;
        }
        entry.status = 'loaded';
        entry.error = null;
      })
      .addCase(fetchLibrary.rejected, (state, action) => {
        const { libraryId } = action.meta.arg;
        const entry = state.libraryDetail[libraryId];
        if (!entry || entry.requestId !== action.meta.requestId) {
          return;
        }
        if (isAbortedMeta(action)) {
          entry.status = state.libraries[libraryId] ? 'loaded' : 'idle';
          entry.error = null;
          return;
        }
        entry.status = 'error';
        entry.error = action.payload ?? null;
      })
      .addCase(fetchLibrarySets.pending, (state, action) => {
        const { libraryId } = action.meta.arg;
        const entry = state.libraryMembers[libraryId] ?? emptyLibraryMembers();
        entry.status = 'loading';
        entry.error = null;
        entry.requestId = action.meta.requestId;
        state.libraryMembers[libraryId] = entry;
      })
      .addCase(fetchLibrarySets.fulfilled, (state, action) => {
        const { libraryId, canonicalSets, members } = action.payload;
        const entry = state.libraryMembers[libraryId];
        if (!entry || entry.requestId !== action.meta.requestId) {
          return;
        }
        for (const setRecord of canonicalSets) {
          state.sets[setRecord.id] = mergeCanonicalSet(state.sets[setRecord.id], setRecord);
        }
        const memberMetaBySetId: LibraryMembersState['memberMetaBySetId'] = {};
        const ids: string[] = [];
        for (const member of members) {
          memberMetaBySetId[member.id] = member;
          ids.push(member.id);
        }
        entry.status = 'loaded';
        entry.ids = ids;
        entry.memberMetaBySetId = memberMetaBySetId;
        entry.stale = false;
        entry.error = null;
        const library = state.libraries[libraryId];
        if (library) {
          library.document_set_ids = [...ids];
        }
      })
      .addCase(fetchLibrarySets.rejected, (state, action) => {
        const { libraryId } = action.meta.arg;
        const entry = state.libraryMembers[libraryId];
        if (!entry || entry.requestId !== action.meta.requestId) {
          return;
        }
        if (isAbortedMeta(action)) {
          entry.status = entry.ids.length > 0 ? 'loaded' : 'idle';
          entry.error = null;
          return;
        }
        entry.status = 'error';
        entry.error = action.payload ?? null;
      })
      .addCase(fetchDocumentSet.pending, (state, action) => {
        const { documentSetId } = action.meta.arg;
        const entry = state.setDetail[documentSetId] ?? emptyRequestState();
        entry.status = 'loading';
        entry.error = null;
        entry.requestId = action.meta.requestId;
        state.setDetail[documentSetId] = entry;
      })
      .addCase(fetchDocumentSet.fulfilled, (state, action) => {
        const { documentSetId } = action.meta.arg;
        const entry = state.setDetail[documentSetId];
        if (!entry || entry.requestId !== action.meta.requestId) {
          return;
        }
        state.sets[action.payload.id] = mergeCanonicalSet(state.sets[action.payload.id], action.payload);
        entry.status = 'loaded';
        entry.error = null;
      })
      .addCase(fetchDocumentSet.rejected, (state, action) => {
        const { documentSetId } = action.meta.arg;
        const entry = state.setDetail[documentSetId];
        if (!entry || entry.requestId !== action.meta.requestId) {
          return;
        }
        if (isAbortedMeta(action)) {
          entry.status = state.sets[documentSetId] ? 'loaded' : 'idle';
          entry.error = null;
          return;
        }
        entry.status = 'error';
        entry.error = action.payload ?? null;
      })
      .addCase(fetchDataCard.pending, (state, action) => {
        const { documentSetId } = action.meta.arg;
        const entry = state.dataCards[documentSetId] ?? emptyValueState<DataCardResponse>();
        entry.status = 'loading';
        entry.error = null;
        entry.requestId = action.meta.requestId;
        state.dataCards[documentSetId] = entry;
      })
      .addCase(fetchDataCard.fulfilled, (state, action) => {
        const { documentSetId } = action.meta.arg;
        const entry = state.dataCards[documentSetId];
        if (!entry || entry.requestId !== action.meta.requestId) {
          return;
        }
        entry.status = 'loaded';
        entry.data = action.payload;
        entry.error = null;
      })
      .addCase(fetchDataCard.rejected, (state, action) => {
        const { documentSetId } = action.meta.arg;
        const entry = state.dataCards[documentSetId];
        if (!entry || entry.requestId !== action.meta.requestId) {
          return;
        }
        if (isAbortedMeta(action)) {
          entry.status = entry.data ? 'loaded' : 'idle';
          entry.error = null;
          return;
        }
        entry.status = 'error';
        entry.error = action.payload ?? null;
      })
      .addCase(fetchSetDerivatives.pending, (state, action) => {
        const { documentSetId } = action.meta.arg;
        const entry = state.derivatives[documentSetId] ?? emptyValueState<DocumentSetDerivativesResponse>();
        entry.status = 'loading';
        entry.error = null;
        entry.requestId = action.meta.requestId;
        state.derivatives[documentSetId] = entry;
      })
      .addCase(fetchSetDerivatives.fulfilled, (state, action) => {
        const { documentSetId } = action.meta.arg;
        const entry = state.derivatives[documentSetId];
        if (!entry || entry.requestId !== action.meta.requestId) {
          return;
        }
        entry.status = 'loaded';
        entry.data = action.payload;
        entry.error = null;
      })
      .addCase(fetchSetDerivatives.rejected, (state, action) => {
        const { documentSetId } = action.meta.arg;
        const entry = state.derivatives[documentSetId];
        if (!entry || entry.requestId !== action.meta.requestId) {
          return;
        }
        if (isAbortedMeta(action)) {
          entry.status = entry.data ? 'loaded' : 'idle';
          entry.error = null;
          return;
        }
        entry.status = 'error';
        entry.error = action.payload ?? null;
      })
      .addCase(fetchContainingLibraries.pending, (state, action) => {
        const { documentSetId, projectId = null, limit = DEFAULT_PAGE_LIMIT, offset = 0 } = action.meta.arg;
        const key = containingLibrariesCacheKey(documentSetId, projectId);
        const entry = state.containingLibraries[key] ?? emptyContainingLibraries(documentSetId, projectId, limit, offset);
        entry.status = 'loading';
        entry.limit = limit;
        entry.offset = offset;
        entry.error = null;
        entry.requestId = action.meta.requestId;
        state.containingLibraries[key] = entry;
      })
      .addCase(fetchContainingLibraries.fulfilled, (state, action) => {
        const { documentSetId, projectId = null } = action.meta.arg;
        const key = containingLibrariesCacheKey(documentSetId, projectId);
        const entry = state.containingLibraries[key];
        if (!entry || entry.requestId !== action.meta.requestId) {
          return;
        }
        const ids: string[] = [];
        for (const library of action.payload) {
          if (library.library_id === null) {
            continue;
          }
          state.libraries[library.library_id] = library;
          ids.push(library.library_id);
        }
        entry.status = 'loaded';
        entry.ids = ids;
        entry.stale = false;
        entry.error = null;
      })
      .addCase(fetchContainingLibraries.rejected, (state, action) => {
        const { documentSetId, projectId = null } = action.meta.arg;
        const key = containingLibrariesCacheKey(documentSetId, projectId);
        const entry = state.containingLibraries[key];
        if (!entry || entry.requestId !== action.meta.requestId) {
          return;
        }
        if (isAbortedMeta(action)) {
          entry.status = entry.ids.length > 0 ? 'loaded' : 'idle';
          entry.error = null;
          return;
        }
        entry.status = 'error';
        entry.error = action.payload ?? null;
      })
      .addCase(addLibrarySets.pending, (state, action) => {
        state.membershipMutations[action.meta.arg.libraryId] = { loading: true, error: null };
      })
      .addCase(addLibrarySets.fulfilled, (state, action) => {
        const { libraryId, documentSetIds } = action.payload;
        state.membershipMutations[libraryId] = { loading: false, error: null };
        const members = state.libraryMembers[libraryId];
        if (members && members.status !== 'loaded') {
          members.stale = true;
        }
        const affected = new Set(documentSetIds);
        const library = state.libraries[libraryId];
        if (library) {
          for (const setId of documentSetIds) {
            if (!library.document_set_ids.includes(setId)) {
              library.document_set_ids.push(setId);
            }
          }
        }
        for (const entry of Object.values(state.containingLibraries)) {
          if (affected.has(entry.documentSetId) && entry.status !== 'loaded') {
            entry.stale = true;
          }
        }
      })
      .addCase(addLibrarySets.rejected, (state, action) => {
        const { libraryId } = action.meta.arg;
        state.membershipMutations[libraryId] = {
          loading: false,
          error: isAbortedMeta(action) ? null : (action.payload ?? null),
        };
      })
      .addCase(removeLibrarySets.pending, (state, action) => {
        state.membershipMutations[action.meta.arg.libraryId] = { loading: true, error: null };
      })
      .addCase(removeLibrarySets.fulfilled, (state, action) => {
        const { libraryId, documentSetIds } = action.payload;
        const removed = new Set(documentSetIds);
        state.membershipMutations[libraryId] = { loading: false, error: null };
        const members = state.libraryMembers[libraryId];
        if (members) {
          members.ids = members.ids.filter((id) => !removed.has(id));
          for (const setId of documentSetIds) {
            delete members.memberMetaBySetId[setId];
          }
          if (members.status !== 'loaded') {
            members.stale = true;
          }
        }
        const library = state.libraries[libraryId];
        if (library) {
          library.document_set_ids = library.document_set_ids.filter((id) => !removed.has(id));
        }
        for (const entry of Object.values(state.containingLibraries)) {
          if (removed.has(entry.documentSetId) && entry.status !== 'loaded') {
            entry.stale = true;
          }
        }
      })
      .addCase(removeLibrarySets.rejected, (state, action) => {
        const { libraryId } = action.meta.arg;
        state.membershipMutations[libraryId] = {
          loading: false,
          error: isAbortedMeta(action) ? null : (action.payload ?? null),
        };
      });
  },
});

export const {
  activateChatSession,
  resetChatSession,
  clearChatSession,
} = documentAssetsSlice.actions;

const {
  chatTurnStarted,
  chatTurnAccepted,
  chatTurnCompleted,
  chatTurnFailed,
} = documentAssetsSlice.actions;

export interface RunAgentTurnArgs {
  principalKey: string;
  libraryId: string;
  query: string;
  pollIntervalMs?: number;
}

export const runAgentTurn = createAsyncThunk<
  void,
  RunAgentTurnArgs,
  { state: { documentAssets: DocumentAssetsState } }
>(
  'documentAssets/runAgentTurn',
  async (
    { principalKey, libraryId, query, pollIntervalMs = DEFAULT_POLL_INTERVAL_MS },
    { dispatch, getState, signal, requestId }
  ) => {
    const trimmed = query.trim();
    if (!trimmed) {
      return;
    }

    const sessionKey = buildChatSessionKey(principalKey, libraryId);
    const initialChat = getState().documentAssets.chat;
    if (initialChat.sessionKey !== sessionKey || initialChat.pendingTurnId !== null) {
      return;
    }

    const { generation } = initialChat;
    const turnRef: ChatTurnRef = { sessionKey, generation, turnId: requestId };
    dispatch(chatTurnStarted({ ...turnRef, query: trimmed }));

    const isStillCurrent = (): boolean =>
      !signal.aborted && isActiveChatGeneration(getState().documentAssets.chat, sessionKey, generation);

    try {
      const submitRes = await submitAgentQuestion(
        { document_library_id: libraryId, query: trimmed },
        { signal }
      );
      if (!isStillCurrent()) {
        return;
      }

      const { query_id: queryId } = submitRes.data;
      dispatch(chatTurnAccepted({ ...turnRef, queryId }));

      while (isStillCurrent()) {
        const pollRes = await pollAgentResult(queryId, { signal });
        if (!isStillCurrent()) {
          return;
        }
        if (pollRes.status === 200) {
          dispatch(
            chatTurnCompleted({
              ...turnRef,
              answer: pollRes.data as AgentSearchResponse,
            })
          );
          return;
        }
        if (pollIntervalMs > 0) {
          await delayWithAbort(pollIntervalMs, signal);
        }
      }
    } catch (error) {
      if (isAbortError(error) || !isStillCurrent()) {
        return;
      }
      dispatch(chatTurnFailed({ ...turnRef, error: normalizeApiError(error) }));
    }
  }
);

export const selectProjectLibraries = (
  state: { documentAssets: DocumentAssetsState },
  projectId: string
): PagedIdListState => state.documentAssets.projectLibraries[projectId] ?? emptyPagedList();

export const selectProjectSets = (
  state: { documentAssets: DocumentAssetsState },
  projectId: string
): PagedIdListState => state.documentAssets.projectSets[projectId] ?? emptyPagedList();

export const selectLibraryMembers = (
  state: { documentAssets: DocumentAssetsState },
  libraryId: string
): LibraryMembersState => state.documentAssets.libraryMembers[libraryId] ?? emptyLibraryMembers();

export const selectContainingLibraries = (
  state: { documentAssets: DocumentAssetsState },
  documentSetId: string,
  projectId?: string | null
): ContainingLibrariesState =>
  state.documentAssets.containingLibraries[containingLibrariesCacheKey(documentSetId, projectId)] ??
  emptyContainingLibraries(documentSetId, projectId ?? null);

export const selectChatSession = (
  state: { documentAssets: DocumentAssetsState }
): ChatSessionState => state.documentAssets.chat;

export default documentAssetsSlice.reducer;
