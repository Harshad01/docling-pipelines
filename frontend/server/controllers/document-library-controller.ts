import type { Request, Response, Router } from 'express';
import { log4js } from '../../src/utils/logger';
import { handleProxyError, proxyRequest } from '../utils/proxy';
import { queryString, routeParam } from '../utils/query';

const logger = log4js.getLogger('document-library.controller');

const listDocumentLibraries = async (req: Request, res: Response): Promise<void> => {
  try {
    const { project_id, document_set_id, limit, offset } = req.query;
    const response = await proxyRequest({
      req,
      method: 'GET',
      path: ['api', 'v1', 'document-libraries'],
      query: {
        project_id: queryString(project_id),
        document_set_id: queryString(document_set_id),
        limit: queryString(limit),
        offset: queryString(offset),
      },
    });
    res.json(response.data);
  } catch (err) {
    await handleProxyError({ res, err, logger, fallbackMessage: 'Failed to list document libraries' });
  }
};

const getDocumentLibrary = async (req: Request, res: Response): Promise<void> => {
  try {
    const libraryId = routeParam(req.params.libraryId);
    const response = await proxyRequest({
      req,
      method: 'GET',
      path: ['api', 'v1', 'document-libraries', libraryId],
    });
    res.json(response.data);
  } catch (err) {
    await handleProxyError({ res, err, logger, fallbackMessage: 'Failed to fetch document library' });
  }
};

const listLibraryDocumentSets = async (req: Request, res: Response): Promise<void> => {
  try {
    const libraryId = routeParam(req.params.libraryId);
    const response = await proxyRequest({
      req,
      method: 'GET',
      path: ['api', 'v1', 'document-libraries', libraryId, 'document-sets'],
    });
    res.json(response.data);
  } catch (err) {
    await handleProxyError({ res, err, logger, fallbackMessage: 'Failed to list library document sets' });
  }
};

const addLibraryDocumentSets = async (req: Request, res: Response): Promise<void> => {
  try {
    const libraryId = routeParam(req.params.libraryId);
    const response = await proxyRequest({
      req,
      method: 'PUT',
      path: ['api', 'v1', 'document-libraries', libraryId, 'document-sets'],
      query: {
        document_sets_ids: queryString(req.query.document_sets_ids),
      },
    });
    if (response.status === 204) {
      res.status(204).send();
      return;
    }
    res.json(response.data);
  } catch (err) {
    await handleProxyError({ res, err, logger, fallbackMessage: 'Failed to add document sets to library' });
  }
};

const removeLibraryDocumentSets = async (req: Request, res: Response): Promise<void> => {
  try {
    const libraryId = routeParam(req.params.libraryId);
    const response = await proxyRequest({
      req,
      method: 'DELETE',
      path: ['api', 'v1', 'document-libraries', libraryId, 'document-sets'],
      query: {
        document_sets_ids: queryString(req.query.document_sets_ids),
      },
    });
    res.status(response.status).send();
  } catch (err) {
    await handleProxyError({ res, err, logger, fallbackMessage: 'Failed to remove document sets from library' });
  }
};

export const routes = (router: Router): void => {
  router.get('/document-libraries', listDocumentLibraries);
  router.get('/document-libraries/:libraryId', getDocumentLibrary);
  router.get('/document-libraries/:libraryId/document-sets', listLibraryDocumentSets);
  router.put('/document-libraries/:libraryId/document-sets', addLibraryDocumentSets);
  router.delete('/document-libraries/:libraryId/document-sets', removeLibraryDocumentSets);
};
