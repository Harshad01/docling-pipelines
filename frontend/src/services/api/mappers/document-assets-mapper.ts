import axios from 'axios';
import type {
  ApiErrorResponse,
  CanonicalDocumentSet,
  DocumentLibrarySetSummaryResponse,
  DocumentSetResponse,
  LibraryMemberMeta,
  NormalizedApiError,
} from '@/types';

const RETRIABLE_STATUSES = new Set([408, 429, 500, 502, 503, 504]);
const CONNECTION_ERROR_MESSAGE = 'Unable to reach the server. Please try again.';
const GENERIC_ERROR_MESSAGE = 'The request failed. Please try again.';

const isApiErrorResponse = (value: unknown): value is ApiErrorResponse => {
  if (typeof value !== 'object' || value === null || !('errors' in value)) {
    return false;
  }
  const { errors } = value as { errors?: unknown };
  return Array.isArray(errors) && errors.length > 0 && typeof errors[0] === 'object' && errors[0] !== null;
};

const defaultCodeForStatus = (status: number): string => {
  if (status === 400) { return 'invalid_request'; }
  if (status === 401) { return 'unauthorized'; }
  if (status === 403) { return 'forbidden'; }
  if (status === 404) { return 'not_found'; }
  if (status === 409) { return 'conflict'; }
  if (status === 501) { return 'not_implemented'; }
  if (status === 503) { return 'service_unavailable'; }
  return 'internal_error';
};

export function isAbortError(error: unknown): boolean {
  if (axios.isCancel(error)) {
    return true;
  }
  if (typeof error !== 'object' || error === null) {
    return false;
  }
  const candidate = error as { name?: unknown; code?: unknown };
  return candidate.name === 'AbortError' || candidate.name === 'CanceledError' || candidate.code === 'ERR_CANCELED';
}

export function normalizeApiError(error: unknown): NormalizedApiError {
  if (!axios.isAxiosError(error)) {
    return {
      status: null,
      code: 'unknown_error',
      message: GENERIC_ERROR_MESSAGE,
      retriable: false,
    };
  }

  if (!error.response) {
    return {
      status: null,
      code: 'connection_error',
      message: CONNECTION_ERROR_MESSAGE,
      retriable: true,
    };
  }

  const { status, data } = error.response as { status: number; data: unknown };
  const retriable = RETRIABLE_STATUSES.has(status);

  if (isApiErrorResponse(data)) {
    const [first] = data.errors;
    const normalized: NormalizedApiError = {
      status,
      code: typeof first?.code === 'string' ? first.code : defaultCodeForStatus(status),
      message: typeof first?.message === 'string' ? first.message : GENERIC_ERROR_MESSAGE,
      retriable,
    };
    if (typeof data.trace === 'string') {
      normalized.trace = data.trace;
    }
    return normalized;
  }

  if (typeof data === 'object' && data !== null) {
    const record = data as { detail?: unknown; error?: unknown };
    if (typeof record.detail === 'string') {
      return { status, code: defaultCodeForStatus(status), message: record.detail, retriable };
    }
    if (typeof record.error === 'string') {
      return { status, code: defaultCodeForStatus(status), message: record.error, retriable };
    }
  }

  return {
    status,
    code: defaultCodeForStatus(status),
    message: GENERIC_ERROR_MESSAGE,
    retriable,
  };
}

export function toCanonicalDocumentSet(raw: DocumentSetResponse): CanonicalDocumentSet {
  return {
    id: raw.id,
    name: raw.name,
    description: raw.description,
    storage_backend: raw.storage_backend,
    database_path: raw.database_path,
    table_name: raw.table_name,
    total_documents: raw.total_documents,
    total_size_bytes: raw.total_size_bytes,
    total_pages: raw.total_pages,
    created_at: raw.created_at,
    updated_at: raw.updated_at,
    metadata: raw.metadata,
  };
}

export function toCanonicalSetFromSummary(raw: DocumentLibrarySetSummaryResponse): CanonicalDocumentSet {
  return {
    id: raw.id ?? '',
    name: raw.name ?? '',
    description: raw.description,
  };
}

export function toLibraryMemberMeta(raw: DocumentLibrarySetSummaryResponse): LibraryMemberMeta {
  return {
    id: raw.id ?? '',
    container_id: raw.container_id,
    container_type: raw.container_type,
    documents: raw.documents,
    tags: raw.tags ?? [],
    propagate_source_acls: raw.propagate_source_acls,
    is_derivative_available: raw.is_derivative_available,
  };
}
