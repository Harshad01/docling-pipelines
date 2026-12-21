import { afterEach, describe, expect, it, vi } from 'vitest';
import { http, HttpResponse } from 'msw';
import { apiClient } from '@/services/api/client';
import { createFlow } from '@/services/api/actions/flow-actions';
import { getOperatorMetadata } from '@/services/api/actions/operator-actions';
import { logUtil } from '@/utils/logger';
import { server } from '../../../mocks/server';

describe('API client logging and action error conventions', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('logs the method, URL, and base URL of an outgoing request at debug level', async () => {
    const debugSpy = vi.spyOn(logUtil, 'debug').mockImplementation(() => undefined);
    server.use(http.get('http://localhost:3000/api/ping', () => HttpResponse.json({ ok: true })));

    await apiClient.get('/api/ping', { baseURL: 'http://localhost:3000' });

    expect(debugSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        message: 'Outgoing request',
        data: expect.objectContaining({
          method: 'get',
          url: '/api/ping',
          baseURL: 'http://localhost:3000',
        }),
      })
    );
  });

  it('logs the method, URL, status, and status text of a response at debug level', async () => {
    const debugSpy = vi.spyOn(logUtil, 'debug').mockImplementation(() => undefined);
    server.use(
      http.get('http://localhost:3000/api/ping', () =>
        HttpResponse.json({ ok: true }, { status: 200, statusText: 'OK' })
      )
    );

    await apiClient.get('http://localhost:3000/api/ping');

    expect(debugSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        message: 'Response received',
        data: expect.objectContaining({
          method: 'get',
          url: 'http://localhost:3000/api/ping',
          status: 200,
          statusText: 'OK',
        }),
      })
    );
  });

  it('logs a non-chat request that gets no response with its method and URL', async () => {
    const errorSpy = vi.spyOn(logUtil, 'error').mockImplementation(() => undefined);
    server.use(http.get('http://localhost:3000/api/flows/offline', () => HttpResponse.error()));

    await expect(apiClient.get('http://localhost:3000/api/flows/offline')).rejects.toThrow();

    expect(errorSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        message: 'No response received from server',
        data: { method: 'get', url: 'http://localhost:3000/api/flows/offline' },
      })
    );
  });

  it('logs and re-throws when a standard action fails', async () => {
    const errorSpy = vi.spyOn(logUtil, 'error').mockImplementation(() => undefined);
    server.use(
      http.post('/api/flows', () => HttpResponse.json({ detail: 'Bad Request' }, { status: 400 }))
    );

    await expect(createFlow({ name: 'X' })).rejects.toBeDefined();

    expect(errorSpy).toHaveBeenCalledWith(expect.objectContaining({ message: 'Failed to create flow' }));
  });

  it('logs and absorbs the failure of a self-dispatching action', async () => {
    const errorSpy = vi.spyOn(logUtil, 'error').mockImplementation(() => undefined);
    server.use(http.get('/api/fetchOperatorMetadata', () => HttpResponse.error()));
    const dispatch = vi.fn();

    await expect(getOperatorMetadata(dispatch)).resolves.toBeUndefined();

    expect(dispatch).not.toHaveBeenCalled();
    expect(errorSpy).toHaveBeenCalled();
  });
});
