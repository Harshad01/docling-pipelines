export const SENSITIVE_CHAT_MARKERS = {
  query: 'SENSITIVE_QUERY_MARKER_9f2a',
  answer: 'SENSITIVE_ANSWER_MARKER_7c4b',
  evidence: 'SENSITIVE_EVIDENCE_MARKER_3d8e',
  token: 'Bearer SENSITIVE_TOKEN_MARKER_1a6f',
  cookie: 'docpipe_access_token=SENSITIVE_COOKIE_MARKER_5e9c', // pragma: allowlist secret
  queryId: 'SENSITIVE_QUERY_ID_4b2d',
} as const;

export const SENSITIVE_CHAT_ERROR_BODY = {
  errors: [
    {
      code: 'internal_error',
      message: `${SENSITIVE_CHAT_MARKERS.query} ${SENSITIVE_CHAT_MARKERS.answer} ${SENSITIVE_CHAT_MARKERS.evidence} ${SENSITIVE_CHAT_MARKERS.token}`,
    },
  ],
  status_code: 500,
  debug_cookie: SENSITIVE_CHAT_MARKERS.cookie,
};
