/**
 * Classifies retrieval-agent chat URLs into stable route templates so logging
 * layers can redact payloads before any error or request metadata is written.
 */

export const RETRIEVAL_AGENT_ROUTES = {
  bffSubmit: '/api/retrieval/agent/search',
  bffPoll: '/api/retrieval/agent/search/result/:query_id',
  backendSubmit: '/v2/retrieval/agent/search',
  backendPoll: '/v2/retrieval/agent/search/result/:query_id',
} as const;

const AGENT_ROUTE_PATTERNS: ReadonlyArray<readonly [RegExp, string]> = [
  [/(?:^|\/)api\/retrieval\/agent\/search\/result\/[^/]+\/?$/, RETRIEVAL_AGENT_ROUTES.bffPoll],
  [/(?:^|\/)api\/retrieval\/agent\/search\/?$/, RETRIEVAL_AGENT_ROUTES.bffSubmit],
  [/(?:^|\/)v2\/retrieval\/agent\/search\/result\/[^/]+\/?$/, RETRIEVAL_AGENT_ROUTES.backendPoll],
  [/(?:^|\/)v2\/retrieval\/agent\/search\/?$/, RETRIEVAL_AGENT_ROUTES.backendSubmit],
];

const extractPathname = (rawUrl: string): string => {
  const withoutQueryOrHash = rawUrl.split(/[?#]/)[0] ?? '';
  try {
    return new URL(withoutQueryOrHash).pathname;
  } catch {
    return withoutQueryOrHash;
  }
};

export function getRetrievalAgentRouteTemplate(rawUrl: string | undefined): string | null {
  if (!rawUrl) {
    return null;
  }
  const pathname = extractPathname(rawUrl);
  for (const [pattern, template] of AGENT_ROUTE_PATTERNS) {
    if (pattern.test(pathname)) {
      return template;
    }
  }
  return null;
}
