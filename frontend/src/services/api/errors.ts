import axios from 'axios';
import type { ApiErrorResponse, NormalizedApiError } from '@/types';

const RETRIABLE_STATUSES = new Set([408, 429, 500, 502, 503, 504]);
const CONNECTION_ERROR_MESSAGE = 'Unable to reach the server. Please try again.';
const GENERIC_ERROR_MESSAGE = 'The request failed. Please try again.';

const DEFAULT_CODE_BY_STATUS: Readonly<Record<number, string>> = {
  400: 'invalid_request',
  401: 'unauthorized',
  403: 'forbidden',
  404: 'not_found',
  409: 'conflict',
  501: 'not_implemented',
  503: 'service_unavailable',
};

const isApiErrorResponse = (value: unknown): value is ApiErrorResponse => {
  if (typeof value !== 'object' || value === null || !('errors' in value)) {
    return false;
  }
  const { errors } = value as { errors?: unknown };
  return Array.isArray(errors) && errors.length > 0 && typeof errors[0] === 'object' && errors[0] !== null;
};

const defaultCodeForStatus = (status: number): string =>
  DEFAULT_CODE_BY_STATUS[status] ?? 'internal_error';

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

export function toRejectedApiError(error: unknown): NormalizedApiError {
  if (isAbortError(error)) {
    return {
      status: null,
      code: 'aborted',
      message: 'Request cancelled',
      retriable: false,
    };
  }
  return normalizeApiError(error);
}
