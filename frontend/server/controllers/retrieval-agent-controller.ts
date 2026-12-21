import type { Request, Response, Router } from 'express';
import { log4js } from '../../src/utils/logger';
import { RETRIEVAL_AGENT_ROUTES } from '../../src/utils/retrievalAgentRoute';
import { handleProxyError, proxyRequest } from '../utils/proxy';
import { routeParam } from '../utils/query';

const logger = log4js.getLogger('retrieval-agent.controller');

const submitAgentSearch = async (req: Request, res: Response): Promise<void> => {
  try {
    const response = await proxyRequest({
      req,
      method: 'POST',
      path: ['v2', 'retrieval', 'agent', 'search'],
      body: req.body,
    });
    res.status(response.status).json(response.data);
  } catch (err) {
    await handleProxyError({
      res,
      err,
      logger,
      fallbackMessage: 'Failed to submit retrieval agent search',
      redactAs: {
        method: 'POST',
        route: RETRIEVAL_AGENT_ROUTES.backendSubmit,
      },
    });
  }
};

const getAgentSearchResult = async (req: Request, res: Response): Promise<void> => {
  try {
    const queryId = routeParam(req.params.query_id);
    const response = await proxyRequest({
      req,
      method: 'GET',
      path: ['v2', 'retrieval', 'agent', 'search', 'result', queryId],
    });
    res.status(response.status).json(response.data);
  } catch (err) {
    await handleProxyError({
      res,
      err,
      logger,
      fallbackMessage: 'Failed to fetch retrieval agent search result',
      redactAs: {
        method: 'GET',
        route: RETRIEVAL_AGENT_ROUTES.backendPoll,
      },
    });
  }
};

export const routes = (router: Router): void => {
  router.post('/retrieval/agent/search', submitAgentSearch);
  router.get('/retrieval/agent/search/result/:query_id', getAgentSearchResult);
};
