/**
 * Document Library and Document Set BFF actions.
 */

import { type AxiosResponse } from 'axios';
import { log4js, logUtil } from '@/utils/logger';
import type {
  DataCardResponse,
  DocumentLibraryResponse,
  DocumentSetDerivativesResponse,
  DocumentSetListResponse,
  DocumentSetResponse,
  DocumentSetsRetrievedResponse,
} from '@/types';
import { apiClient } from '../client';
import { isAbortError } from '../mappers/document-assets-mapper';

const logger = log4js.getLogger('document-assets.actions');

const BFF_HEADERS = {
  Accept: 'application/json',
  'X-Requested-With': 'XMLHttpRequest',
};

const logActionError = (message: string, context: Record<string, unknown>, error: unknown): void => {
  if (isAbortError(error)) {
    return;
  }
  logUtil.error({ logger, message, data: { ...context, error } });
};

export interface DocumentLibraryListParams {
  projectId?: string;
  documentSetId?: string;
  limit?: number;
  offset?: number;
  signal?: AbortSignal;
}

export interface DocumentSetListParams {
  projectId?: string;
  limit?: number;
  offset?: number;
  signal?: AbortSignal;
}

export interface RequestOptions {
  signal?: AbortSignal;
}

const buildQuery = (entries: ReadonlyArray<[string, string | number | undefined]>): string => {
  const params = new URLSearchParams();
  for (const [key, value] of entries) {
    if (value !== undefined) {
      params.append(key, String(value));
    }
  }
  const serialized = params.toString();
  return serialized ? `?${serialized}` : '';
};

export const getDocumentLibraries = async (
  params?: DocumentLibraryListParams
): Promise<AxiosResponse<DocumentLibraryResponse[]>> => {
  const query = buildQuery([
    ['project_id', params?.projectId],
    ['document_set_id', params?.documentSetId],
    ['limit', params?.limit],
    ['offset', params?.offset],
  ]);
  try {
    return await apiClient.get<DocumentLibraryResponse[]>(`/api/document-libraries${query}`, {
      headers: BFF_HEADERS,
      signal: params?.signal,
    });
  } catch (error) {
    logActionError('Failed to list document libraries', { projectId: params?.projectId }, error);
    throw error;
  }
};

export const getDocumentLibrary = async (
  libraryId: string,
  options?: RequestOptions
): Promise<AxiosResponse<DocumentLibraryResponse>> => {
  try {
    return await apiClient.get<DocumentLibraryResponse>(
      `/api/document-libraries/${encodeURIComponent(libraryId)}`,
      { headers: BFF_HEADERS, signal: options?.signal }
    );
  } catch (error) {
    logActionError('Failed to fetch document library', { libraryId }, error);
    throw error;
  }
};

export const getLibraryDocumentSets = async (
  libraryId: string,
  options?: RequestOptions
): Promise<AxiosResponse<DocumentSetsRetrievedResponse>> => {
  try {
    return await apiClient.get<DocumentSetsRetrievedResponse>(
      `/api/document-libraries/${encodeURIComponent(libraryId)}/document-sets`,
      { headers: BFF_HEADERS, signal: options?.signal }
    );
  } catch (error) {
    logActionError('Failed to list library document sets', { libraryId }, error);
    throw error;
  }
};

export const addLibraryDocumentSets = async (
  libraryId: string,
  documentSetIds: readonly string[],
  options?: RequestOptions
): Promise<AxiosResponse<void>> => {
  const query = buildQuery([['document_sets_ids', documentSetIds.join(',')]]);
  try {
    return await apiClient.put<void>(
      `/api/document-libraries/${encodeURIComponent(libraryId)}/document-sets${query}`,
      undefined,
      { headers: BFF_HEADERS, signal: options?.signal }
    );
  } catch (error) {
    logActionError('Failed to add document sets to library', { libraryId, count: documentSetIds.length }, error);
    throw error;
  }
};

export const removeLibraryDocumentSets = async (
  libraryId: string,
  documentSetIds: readonly string[],
  options?: RequestOptions
): Promise<AxiosResponse<void>> => {
  const query = buildQuery([['document_sets_ids', documentSetIds.join(',')]]);
  try {
    return await apiClient.delete<void>(
      `/api/document-libraries/${encodeURIComponent(libraryId)}/document-sets${query}`,
      { headers: BFF_HEADERS, signal: options?.signal }
    );
  } catch (error) {
    logActionError('Failed to remove document sets from library', { libraryId, count: documentSetIds.length }, error);
    throw error;
  }
};

export const getDocumentSets = async (
  params?: DocumentSetListParams
): Promise<AxiosResponse<DocumentSetListResponse>> => {
  const query = buildQuery([
    ['project_id', params?.projectId],
    ['limit', params?.limit],
    ['offset', params?.offset],
  ]);
  try {
    return await apiClient.get<DocumentSetListResponse>(`/api/document-sets${query}`, {
      headers: BFF_HEADERS,
      signal: params?.signal,
    });
  } catch (error) {
    logActionError('Failed to list document sets', { projectId: params?.projectId }, error);
    throw error;
  }
};

export const getDocumentSet = async (
  documentSetId: string,
  options?: RequestOptions
): Promise<AxiosResponse<DocumentSetResponse>> => {
  try {
    return await apiClient.get<DocumentSetResponse>(
      `/api/document-sets/${encodeURIComponent(documentSetId)}`,
      { headers: BFF_HEADERS, signal: options?.signal }
    );
  } catch (error) {
    logActionError('Failed to fetch document set', { documentSetId }, error);
    throw error;
  }
};

export const getDocumentSetDataCard = async (
  documentSetId: string,
  options?: RequestOptions
): Promise<AxiosResponse<DataCardResponse>> => {
  try {
    return await apiClient.get<DataCardResponse>(
      `/api/document-sets/${encodeURIComponent(documentSetId)}/data-card`,
      { headers: BFF_HEADERS, signal: options?.signal }
    );
  } catch (error) {
    logActionError('Failed to fetch document set data card', { documentSetId }, error);
    throw error;
  }
};

export const getDocumentSetDerivatives = async (
  documentSetId: string,
  options?: RequestOptions
): Promise<AxiosResponse<DocumentSetDerivativesResponse>> => {
  try {
    return await apiClient.get<DocumentSetDerivativesResponse>(
      `/api/document-sets/${encodeURIComponent(documentSetId)}/derivatives`,
      { headers: BFF_HEADERS, signal: options?.signal }
    );
  } catch (error) {
    logActionError('Failed to fetch document set derivatives', { documentSetId }, error);
    throw error;
  }
};

export const getDocumentSetLibraries = async (
  documentSetId: string,
  params?: DocumentSetListParams
): Promise<AxiosResponse<DocumentLibraryResponse[]>> => {
  const query = buildQuery([
    ['project_id', params?.projectId],
    ['limit', params?.limit],
    ['offset', params?.offset],
  ]);
  try {
    return await apiClient.get<DocumentLibraryResponse[]>(
      `/api/document-sets/${encodeURIComponent(documentSetId)}/document-libraries${query}`,
      { headers: BFF_HEADERS, signal: params?.signal }
    );
  } catch (error) {
    logActionError('Failed to list containing libraries', { documentSetId, projectId: params?.projectId }, error);
    throw error;
  }
};
