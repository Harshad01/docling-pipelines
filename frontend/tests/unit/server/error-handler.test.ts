import { afterEach, describe, expect, it, vi } from 'vitest';
import type { NextFunction, Request, Response } from 'express';
import { createErrorHandler } from '../../../server/middleware/error-handler';
import { logUtil } from '../../../src/utils/logger';
import { SENSITIVE_CHAT_MARKERS } from '../../mocks/fixtures/sensitiveChatError.fixture';
import { makeRes } from '../../utils/bffControllerHarness';

const logger = {
  error: vi.fn(),
  warn: vi.fn(),
  info: vi.fn(),
  debug: vi.fn(),
} as unknown as Parameters<typeof createErrorHandler>[0];

describe('BFF global error handler', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('redacts malformed JSON SyntaxError details on retrieval-agent URLs', () => {
    const errorLogSpy = vi.spyOn(logUtil, 'error').mockImplementation(() => undefined);
    const handler = createErrorHandler(logger);
    const err = Object.assign(
      new SyntaxError(`Unexpected token 'S', "${SENSITIVE_CHAT_MARKERS.query}" is not valid JSON`),
      { status: 400 }
    );
    const req = { method: 'POST', originalUrl: '/api/retrieval/agent/search' } as Request;
    const res = makeRes();

    handler(err, req, res as unknown as Response, vi.fn() as NextFunction);

    expect(res.status).toHaveBeenCalledWith(400);
    expect(res.json).toHaveBeenCalledWith({ error: 'Invalid request' });
    expect(errorLogSpy).toHaveBeenCalledWith({
      logger,
      message: 'BFF Error',
      data: { method: 'POST', route: '/api/retrieval/agent/search', status: 400 },
    });
    expect(JSON.stringify(errorLogSpy.mock.calls)).not.toContain(SENSITIVE_CHAT_MARKERS.query);
  });

  it('keeps error message logging and response for non-agent routes', () => {
    const errorLogSpy = vi.spyOn(logUtil, 'error').mockImplementation(() => undefined);
    const handler = createErrorHandler(logger);
    const err = Object.assign(new Error('Flow boom'), { status: 422 });
    const req = { method: 'POST', originalUrl: '/api/flows' } as Request;
    const res = makeRes();

    handler(err, req, res as unknown as Response, vi.fn() as NextFunction);

    expect(res.status).toHaveBeenCalledWith(422);
    expect(res.json).toHaveBeenCalledWith({ error: 'Flow boom' });
    expect(errorLogSpy).toHaveBeenCalledWith({
      logger,
      message: 'BFF Error',
      data: 'Flow boom',
    });
  });
});
