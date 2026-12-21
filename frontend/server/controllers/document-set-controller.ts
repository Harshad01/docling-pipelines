import type { Request, Response, Router } from 'express';
import { log4js } from '../../src/utils/logger';
import { handleProxyError, proxyRequest } from '../utils/proxy';
import { queryString, routeParam } from '../utils/query';

const logger = log4js.getLogger('document-set.controller');

const listDocumentSets = async (req: Request, res: Response): Promise<void> => {
  try {
    const { project_id, limit, offset } = req.query;
    const response = await proxyRequest({
      req,
      method: 'GET',
      path: ['api', 'v1', 'document-sets'],
      query: {
        project_id: queryString(project_id),
        limit: queryString(limit),
        offset: queryString(offset),
      },
    });
    res.json(response.data);
  } catch (err) {
    await handleProxyError({ res, err, logger, fallbackMessage: 'Failed to list document sets' });
  }
};

const getDocumentSet = async (req: Request, res: Response): Promise<void> => {
  try {
    const documentSetId = routeParam(req.params.documentSetId);
    const response = await proxyRequest({
      req,
      method: 'GET',
      path: ['api', 'v1', 'document-sets', documentSetId],
    });
    res.json(response.data);
  } catch (err) {
    await handleProxyError({ res, err, logger, fallbackMessage: 'Failed to fetch document set' });
  }
};

const getDocumentSetDataCard = async (req: Request, res: Response): Promise<void> => {
  try {
    const documentSetId = routeParam(req.params.documentSetId);
    const response = await proxyRequest({
      req,
      method: 'GET',
      path: ['api', 'v1', 'document-sets', documentSetId, 'data-card'],
    });
    res.json(response.data);
  } catch (err) {
    await handleProxyError({ res, err, logger, fallbackMessage: 'Failed to fetch document set data card' });
  }
};

const getDocumentSetDerivatives = async (req: Request, res: Response): Promise<void> => {
  try {
    const documentSetId = routeParam(req.params.documentSetId);
    const response = await proxyRequest({
      req,
      method: 'GET',
      path: ['api', 'v1', 'document-sets', documentSetId, 'derivatives'],
    });
    res.json(response.data);
  } catch (err) {
    await handleProxyError({ res, err, logger, fallbackMessage: 'Failed to fetch document set derivatives' });
  }
};

const listDocumentSetLibraries = async (req: Request, res: Response): Promise<void> => {
  try {
    const documentSetId = routeParam(req.params.documentSetId);
    const { project_id, limit, offset } = req.query;
    const response = await proxyRequest({
      req,
      method: 'GET',
      path: ['api', 'v1', 'document-sets', documentSetId, 'document-libraries'],
      query: {
        project_id: queryString(project_id),
        limit: queryString(limit),
        offset: queryString(offset),
      },
    });
    res.json(response.data);
  } catch (err) {
    await handleProxyError({ res, err, logger, fallbackMessage: 'Failed to list document set libraries' });
  }
};

export const routes = (router: Router): void => {
  router.get('/document-sets', listDocumentSets);
  router.get('/document-sets/:documentSetId', getDocumentSet);
  router.get('/document-sets/:documentSetId/data-card', getDocumentSetDataCard);
  router.get('/document-sets/:documentSetId/derivatives', getDocumentSetDerivatives);
  router.get('/document-sets/:documentSetId/document-libraries', listDocumentSetLibraries);
};
