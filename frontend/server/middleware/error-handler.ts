import type { ErrorRequestHandler } from 'express';
import type { log4js } from '../../src/utils/logger';
import { logUtil } from '../../src/utils/logger';
import { getRetrievalAgentRouteTemplate } from '../../src/utils/retrievalAgentRoute';

type Logger = ReturnType<typeof log4js.getLogger>;

export const createErrorHandler =
  (logger: Logger): ErrorRequestHandler =>
  (err: Error & { status?: number }, req, res, _next) => {
    const status = err.status || 500;
    const agentRoute = getRetrievalAgentRouteTemplate(req.originalUrl ?? req.url);
    if (agentRoute !== null) {
      // Malformed JSON SyntaxError messages include snippets of the request body.
      logUtil.error({
        logger,
        message: 'BFF Error',
        data: { method: req.method, route: agentRoute, status },
      });
      res.status(status).json({ error: status === 400 ? 'Invalid request' : 'Internal server error' });
      return;
    }
    logUtil.error({ logger, message: 'BFF Error', data: err.message });
    res.status(status).json({
      error: err.message || 'Internal server error',
    });
  };
