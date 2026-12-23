import { describe, expect, it } from 'vitest';
import {
  getRetrievalAgentRouteTemplate,
  RETRIEVAL_AGENT_ROUTES,
} from '@/utils/retrievalAgentRoute';

describe('getRetrievalAgentRouteTemplate', () => {
  it.each([
    ['/api/retrieval/agent/search', RETRIEVAL_AGENT_ROUTES.bffSubmit],
    ['/api/retrieval/agent/search/', RETRIEVAL_AGENT_ROUTES.bffSubmit],
    ['http://localhost:3000/api/retrieval/agent/search?foo=bar#hash', RETRIEVAL_AGENT_ROUTES.bffSubmit],
    ['/api/retrieval/agent/search/result/q-123', RETRIEVAL_AGENT_ROUTES.bffPoll],
    ['http://localhost:3000/api/retrieval/agent/search/result/q-123/?verbose=1', RETRIEVAL_AGENT_ROUTES.bffPoll],
    ['/v2/retrieval/agent/search', RETRIEVAL_AGENT_ROUTES.backendSubmit],
    ['http://backend:8000/v2/retrieval/agent/search/?x=1', RETRIEVAL_AGENT_ROUTES.backendSubmit],
    ['/v2/retrieval/agent/search/result/q-456', RETRIEVAL_AGENT_ROUTES.backendPoll],
    ['http://backend:8000/v2/retrieval/agent/search/result/q-456/#top', RETRIEVAL_AGENT_ROUTES.backendPoll],
    ['/api/document-libraries', null],
    ['/api/flows/123', null],
    ['/api/retrieval/agent/other', null],
    ['', null],
    [undefined, null],
  ])('maps %s to %s', (input, expected) => {
    expect(getRetrievalAgentRouteTemplate(input)).toBe(expected);
  });
});
