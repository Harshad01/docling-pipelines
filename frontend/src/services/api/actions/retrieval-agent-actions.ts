/**
 * Retrieval-agent submit and poll BFF actions.
 * Error logging emits only method, route template, status, and a fixed message.
 */

import axios, { type AxiosResponse } from 'axios';
import { log4js, logUtil } from '@/utils/logger';
import type { AgentJobResponse, AgentSearchRequest, AgentSearchResponse } from '@/types';
import { apiClient } from '../client';
import { isAbortError } from '../mappers/document-assets-mapper';

const logger = log4js.getLogger('retrieval-agent.actions');

const SUBMIT_ROUTE = '/api/retrieval/agent/search';
const POLL_ROUTE_TEMPLATE = '/api/retrieval/agent/search/result/:query_id';

const BFF_HEADERS = {
  Accept: 'application/json',
  'X-Requested-With': 'XMLHttpRequest',
};

const logSafeChatError = (
  message: string,
  method: string,
  route: string,
  error: unknown
): void => {
  if (isAbortError(error)) {
    return;
  }
  const status = axios.isAxiosError(error) ? error.response?.status : undefined;
  logUtil.error({ logger, message, data: { method, route, status } });
};

export interface AgentRequestOptions {
  signal?: AbortSignal;
}

export const submitAgentQuestion = async (
  body: AgentSearchRequest,
  options?: AgentRequestOptions
): Promise<AxiosResponse<AgentJobResponse>> => {
  try {
    return await apiClient.post<AgentJobResponse>(SUBMIT_ROUTE, body, {
      headers: BFF_HEADERS,
      signal: options?.signal,
    });
  } catch (error) {
    logSafeChatError('Retrieval agent submit failed', 'POST', SUBMIT_ROUTE, error);
    throw error;
  }
};

export const pollAgentResult = async (
  queryId: string,
  options?: AgentRequestOptions
): Promise<AxiosResponse<AgentJobResponse | AgentSearchResponse>> => {
  const url = `${SUBMIT_ROUTE}/result/${encodeURIComponent(queryId)}`;
  try {
    return await apiClient.get<AgentJobResponse | AgentSearchResponse>(url, {
      headers: BFF_HEADERS,
      signal: options?.signal,
    });
  } catch (error) {
    logSafeChatError('Retrieval agent poll failed', 'GET', POLL_ROUTE_TEMPLATE, error);
    throw error;
  }
};
