/**
 * Classifies retrieval-agent chat URLs into stable route templates so logging
 * layers can redact payloads before any error or request metadata is written.
 */

const BFF_SUBMIT_PATTERN = /(?:^|\/)api\/retrieval\/agent\/search\/?$/;
const BFF_POLL_PATTERN = /(?:^|\/)api\/retrieval\/agent\/search\/result\/[^/]+\/?$/;
const BACKEND_SUBMIT_PATTERN = /(?:^|\/)v2\/retrieval\/agent\/search\/?$/;
const BACKEND_POLL_PATTERN = /(?:^|\/)v2\/retrieval\/agent\/search\/result\/[^/]+\/?$/;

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
  if (BFF_POLL_PATTERN.test(pathname)) {
    return '/api/retrieval/agent/search/result/:query_id';
  }
  if (BFF_SUBMIT_PATTERN.test(pathname)) {
    return '/api/retrieval/agent/search';
  }
  if (BACKEND_POLL_PATTERN.test(pathname)) {
    return '/v2/retrieval/agent/search/result/:query_id';
  }
  if (BACKEND_SUBMIT_PATTERN.test(pathname)) {
    return '/v2/retrieval/agent/search';
  }
  return null;
}
