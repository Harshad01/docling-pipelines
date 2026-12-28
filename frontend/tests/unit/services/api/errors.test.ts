import { AxiosError, type AxiosResponse } from 'axios';
import { describe, expect, it } from 'vitest';
import { isAbortError, normalizeApiError, toRejectedApiError } from '@/services/api/errors';

describe('normalizeApiError', () => {
  it('preserves structured backend ErrorResponse code, message, trace, and status', () => {
    const err = new AxiosError('Request failed', 'ERR_BAD_REQUEST', undefined, undefined, {
      status: 403,
      data: {
        errors: [{ code: 'forbidden', message: 'Access denied' }],
        trace: '98765432-1098-1654-0210-987654321098',
        status_code: 403,
      },
    } as AxiosResponse);

    expect(normalizeApiError(err)).toEqual({
      status: 403,
      code: 'forbidden',
      message: 'Access denied',
      trace: '98765432-1098-1654-0210-987654321098',
      retriable: false,
    });
  });

  it('marks 503 queue_full and connection failures as retriable without leaking raw network text', () => {
    const busy = new AxiosError('Busy', 'ERR_BAD_RESPONSE', undefined, undefined, {
      status: 503,
      data: {
        errors: [{ code: 'queue_full', message: 'The service is busy, try again later.' }],
        status_code: 503,
      },
    } as AxiosResponse);
    expect(normalizeApiError(busy)).toMatchObject({
      status: 503,
      code: 'queue_full',
      retriable: true,
    });

    const disconnected = new AxiosError('connect ECONNREFUSED 10.0.0.5:8000 Bearer secret', 'ECONNREFUSED');
    const normalized = normalizeApiError(disconnected);
    expect(normalized).toEqual({
      status: null,
      code: 'connection_error',
      message: 'Unable to reach the server. Please try again.',
      retriable: true,
    });
    expect(JSON.stringify(normalized)).not.toContain('ECONNREFUSED');
    expect(JSON.stringify(normalized)).not.toContain('secret');
  });

  it('normalizes fallback detail and error objects', () => {
    const withDetail = new AxiosError('Not found', 'ERR_BAD_REQUEST', undefined, undefined, {
      status: 404,
      data: { detail: 'Set not found' },
    } as AxiosResponse);
    expect(normalizeApiError(withDetail)).toMatchObject({
      status: 404,
      code: 'not_found',
      message: 'Set not found',
      retriable: false,
    });

    const withError = new AxiosError('Bad gateway', 'ERR_BAD_RESPONSE', undefined, undefined, {
      status: 502,
      data: { error: 'Upstream unavailable' },
    } as AxiosResponse);
    expect(normalizeApiError(withError)).toMatchObject({
      status: 502,
      code: 'internal_error',
      message: 'Upstream unavailable',
      retriable: true,
    });
  });
});

describe('isAbortError and toRejectedApiError', () => {
  it('detects AbortError and Axios cancellation errors', () => {
    const abortErr = new DOMException('Aborted', 'AbortError');
    expect(isAbortError(abortErr)).toBe(true);
    expect(isAbortError({ code: 'ERR_CANCELED', name: 'CanceledError' })).toBe(true);
    expect(isAbortError(new Error('Other'))).toBe(false);
    expect(toRejectedApiError(abortErr)).toEqual({
      status: null,
      code: 'aborted',
      message: 'Request cancelled',
      retriable: false,
    });
  });
});
