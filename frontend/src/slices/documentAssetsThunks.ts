/**
 * Async thunks for document libraries, document sets, data cards,
 * derivatives, containing-library lookups, and membership mutations.
 */

import {
  createAsyncThunk,
  type AsyncThunk,
  type ThunkDispatch,
  type UnknownAction,
} from '@reduxjs/toolkit';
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
import { toRejectedApiError } from '@/services/api/errors';
import {
  hasSummaryId,
  toCanonicalDocumentSet,
  toCanonicalSetFromSummary,
  toLibraryMemberMeta,
} from '@/services/api/mappers/document-assets-mapper';
import type { DocumentAssetsState, NormalizedApiError } from '@/types';

export type DocumentAssetsSliceState = { documentAssets: DocumentAssetsState };
export type DocumentAssetsDispatch = ThunkDispatch<DocumentAssetsSliceState, unknown, UnknownAction>;
export type MembershipThunk = AsyncThunk<
  { libraryId: string; documentSetIds: string[] },
  { libraryId: string; documentSetIds: string[] },
  { state: DocumentAssetsSliceState; dispatch: DocumentAssetsDispatch; rejectValue: NormalizedApiError }
>;

const createApiThunk = <Returned, Arg>(
  typePrefix: string,
  fetcher: (arg: Arg, signal: AbortSignal) => Promise<Returned>
): AsyncThunk<Returned, Arg, { rejectValue: NormalizedApiError }> =>
  createAsyncThunk<Returned, Arg, { rejectValue: NormalizedApiError }>(
    typePrefix,
    async (arg, { signal, rejectWithValue }) => {
      try {
        return await fetcher(arg, signal);
      } catch (error) {
        return rejectWithValue(toRejectedApiError(error));
      }
    }
  );

export const fetchProjectLibraries = createApiThunk(
  'documentAssets/fetchProjectLibraries',
  async ({ projectId, limit, offset }: { projectId: string; limit?: number; offset?: number }, signal) =>
    (await getDocumentLibraries({ projectId, limit, offset, signal })).data
);

export const fetchProjectSets = createApiThunk(
  'documentAssets/fetchProjectSets',
  async ({ projectId, limit, offset }: { projectId: string; limit?: number; offset?: number }, signal) => {
    const response = await getDocumentSets({ projectId, limit, offset, signal });
    return {
      items: response.data.items.map(toCanonicalDocumentSet),
      total: response.data.total,
      limit: response.data.limit,
      offset: response.data.offset,
    };
  }
);

export const fetchLibrary = createApiThunk(
  'documentAssets/fetchLibrary',
  async ({ libraryId }: { libraryId: string }, signal) =>
    (await getDocumentLibrary(libraryId, { signal })).data
);

export const fetchLibrarySets = createApiThunk(
  'documentAssets/fetchLibrarySets',
  async ({ libraryId }: { libraryId: string }, signal) => {
    const response = await getLibraryDocumentSets(libraryId, { signal });
    const valid = response.data.document_sets.filter(hasSummaryId);
    return {
      libraryId,
      canonicalSets: valid.map(toCanonicalSetFromSummary),
      members: valid.map(toLibraryMemberMeta),
    };
  }
);

export const fetchDocumentSet = createApiThunk(
  'documentAssets/fetchDocumentSet',
  async ({ documentSetId }: { documentSetId: string }, signal) =>
    toCanonicalDocumentSet((await getDocumentSet(documentSetId, { signal })).data)
);

export const fetchDataCard = createApiThunk(
  'documentAssets/fetchDataCard',
  async ({ documentSetId }: { documentSetId: string }, signal) =>
    (await getDocumentSetDataCard(documentSetId, { signal })).data
);

export const fetchSetDerivatives = createApiThunk(
  'documentAssets/fetchSetDerivatives',
  async ({ documentSetId }: { documentSetId: string }, signal) =>
    (await getDocumentSetDerivatives(documentSetId, { signal })).data
);

export const fetchContainingLibraries = createApiThunk(
  'documentAssets/fetchContainingLibraries',
  async (
    {
      documentSetId,
      projectId,
      limit,
      offset,
    }: { documentSetId: string; projectId?: string | null; limit?: number; offset?: number },
    signal
  ) =>
    (
      await getDocumentSetLibraries(documentSetId, {
        projectId: projectId ?? undefined,
        limit,
        offset,
        signal,
      })
    ).data
);

const refreshAfterMembershipChange = async (
  libraryId: string,
  documentSetIds: readonly string[],
  dispatch: DocumentAssetsDispatch,
  getState: () => DocumentAssetsSliceState
): Promise<void> => {
  const affectedSetIds = new Set(documentSetIds);
  const cachedContaining = Object.values(getState().documentAssets.containingLibraries).filter((entry) =>
    affectedSetIds.has(entry.documentSetId)
  );
  await Promise.allSettled([
    dispatch(fetchLibrarySets({ libraryId })),
    ...cachedContaining.map((entry) =>
      dispatch(
        fetchContainingLibraries({
          documentSetId: entry.documentSetId,
          projectId: entry.projectId,
          limit: entry.limit,
          offset: entry.offset,
        })
      )
    ),
  ]);
};

const createMembershipThunk = (
  typePrefix: string,
  mutate: (libraryId: string, documentSetIds: readonly string[], signal: AbortSignal) => Promise<unknown>
): MembershipThunk =>
  createAsyncThunk<
    { libraryId: string; documentSetIds: string[] },
    { libraryId: string; documentSetIds: string[] },
    { state: DocumentAssetsSliceState; dispatch: DocumentAssetsDispatch; rejectValue: NormalizedApiError }
  >(typePrefix, async ({ libraryId, documentSetIds }, { dispatch, getState, signal, rejectWithValue }) => {
    try {
      await mutate(libraryId, documentSetIds, signal);
      await refreshAfterMembershipChange(libraryId, documentSetIds, dispatch, getState);
      return { libraryId, documentSetIds };
    } catch (error) {
      return rejectWithValue(toRejectedApiError(error));
    }
  });

export const addLibrarySets = createMembershipThunk(
  'documentAssets/addLibrarySets',
  (libraryId, documentSetIds, signal) => addLibraryDocumentSets(libraryId, documentSetIds, { signal })
);

export const removeLibrarySets = createMembershipThunk(
  'documentAssets/removeLibrarySets',
  (libraryId, documentSetIds, signal) => removeLibraryDocumentSets(libraryId, documentSetIds, { signal })
);
