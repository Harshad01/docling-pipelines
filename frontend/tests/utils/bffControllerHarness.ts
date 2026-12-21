import { PassThrough } from 'node:stream';
import type { Request, Response, Router } from 'express';
import { vi } from 'vitest';

export type ControllerHandler = (req: unknown, res: unknown) => Promise<unknown> | unknown;
export type HttpVerb = 'get' | 'post' | 'put' | 'patch' | 'delete';

export const DEFAULT_BROWSER_HEADERS = {
  cookie: 'docpipe_access_token=sess-1',
  'x-requested-with': 'XMLHttpRequest',
  'x-transaction-id': 'tx-asset-1',
  'x-forwarded-for': '203.0.113.5',
  'x-forwarded-proto': 'https',
};

export const collectHandlers = (register: (router: never) => void): Map<string, ControllerHandler> => {
  const handlers = new Map<string, ControllerHandler>();
  const router = {} as Record<HttpVerb, (path: string, handler: ControllerHandler) => void>;
  (['get', 'post', 'put', 'patch', 'delete'] as HttpVerb[]).forEach((verb) => {
    router[verb] = (path, handler) => {
      handlers.set(`${verb.toUpperCase()} ${path}`, handler);
    };
  });
  register(router as never);
  return handlers;
};

export const collectRouterHandlers = (register: (router: Router) => void): Map<string, (req: Request, res: Response) => Promise<void>> =>
  collectHandlers(register as (router: never) => void) as Map<string, (req: Request, res: Response) => Promise<void>>;

export const makeRes = () => {
  const res = {
    statusCode: 200,
    body: undefined as unknown,
    headers: {} as Record<string, string>,
    sent: false,
    status: vi.fn((code: number) => {
      res.statusCode = code;
      return res;
    }),
    json: vi.fn((body: unknown) => {
      res.body = body;
      return res;
    }),
    send: vi.fn(() => {
      res.sent = true;
      return res;
    }),
    setHeader: vi.fn((name: string, value: string) => {
      res.headers[name] = value;
      return res;
    }),
    destroy: vi.fn(),
  };
  return res;
};

export const makeStreamRes = () =>
  Object.assign(new PassThrough(), makeRes()) as unknown as Response & ReturnType<typeof makeRes>;

export const makeReq = (overrides: Record<string, unknown> = {}) => ({
  headers: DEFAULT_BROWSER_HEADERS,
  params: {},
  query: {},
  body: undefined,
  ...overrides,
});
