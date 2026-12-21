import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { AxiosError, type AxiosResponse } from 'axios';
import { describe, expect, it } from 'vitest';
import {
  isAbortError,
  normalizeApiError,
} from '@/services/api/mappers/document-assets-mapper';
import type {
  AgentSearchResponse,
  DataCardResponse,
  DocumentSetDerivativesResponse,
} from '@/types';

const loadBackendFixture = <T>(name: string): T => {
  const filePath = resolve(__dirname, '../../../../../../tests/fixtures/document_library_pages', name);
  return JSON.parse(readFileSync(filePath, 'utf-8')) as T;
};

describe('document-assets-mapper contract shapes', () => {
  it('types the nested data card fixture without flattening', () => {
    const card = loadBackendFixture<DataCardResponse>('data_card.json');
    expect(card.propagate_source_acls).toBe(false);
    expect(card.curator).toEqual({ id: 'jane.doe', type: 'user' });
    expect(card.flows[0]?.details.jobs[0]?.runs[0]?.operators[0]?.sources[0]?.input).toBe('s3');
    expect(card.flows[1]?.details.jobs).toEqual([]);
  });

  it('types the flat set derivatives fixture with vector and sibling graph stores', () => {
    const derivatives = loadBackendFixture<DocumentSetDerivativesResponse>('set_derivatives.json');
    expect(derivatives.vector_stores[0]).toMatchObject({
      provider: 'opensearch',
      connection: null,
      path: 'support_v1',
    });
    expect(derivatives.graph_stores).toHaveLength(2);
    expect(derivatives.graph_stores[0]).toMatchObject({
      backend: 'neo4j',
      connection: 'neo4j-prod',
      namespace: 'contracts',
      retrievable: true,
    });
    expect(derivatives.graph_stores[1]).toMatchObject({
      backend: 'neo4j',
      connection: null,
      namespace: 'contracts',
      extraction: null,
      retrievable: false,
    });
    expect(derivatives.conflicts).toEqual([{ provider: 'neo4j', kind: 'ambiguous_library_target' }]);
  });

  it('types graph-only agent response with null pages and empty vector results', () => {
    const answer = loadBackendFixture<AgentSearchResponse>('agent_graph_only.json');
    expect(answer.results).toEqual([]);
    expect(answer.status).toBe('success');
    expect(answer.additional_info.graph_evidence).toHaveLength(1);
    expect(answer.additional_info.graph_evidence?.[0]?.evidence[0]?.pages).toBeNull();
    expect(answer.additional_info.graph_coverage).toMatchObject({
      incomplete: false,
      reasons: [],
    });
  });

  it('types mixed partial response with vector-only results and incomplete graph coverage', () => {
    const answer = loadBackendFixture<AgentSearchResponse>('agent_mixed_partial.json');
    expect(answer.status).toBe('partial');
    expect(answer.results[0]?.source).toBe('vector');
    expect(answer.additional_info.graph_evidence).toEqual([]);
    expect(answer.additional_info.graph_coverage?.incomplete).toBe(true);
    expect(answer.additional_info.graph_coverage?.reasons).toEqual(['fanout_limit']);
  });
});

describe('normalizeApiError', () => {
  it('preserves structured backend ErrorResponse code, message, trace, and status', () => {
    const err = new AxiosError('Request failed', 'ERR_BAD_REQUEST', undefined, undefined, {
      status: 403,
      data: {
        errors: [{ code: 'forbidden', message: 'Access denied' }],
        trace: '98765432-1098-1654-0210-987654321098',
        status_code: 403,
      },
    } as AxiosResponse);

    expect(normalizeApiError(err)).toEqual({
      status: 403,
      code: 'forbidden',
      message: 'Access denied',
      trace: '98765432-1098-1654-0210-987654321098',
      retriable: false,
    });
  });

  it('marks 503 queue_full and connection failures as retriable without leaking raw network text', () => {
    const busy = new AxiosError('Busy', 'ERR_BAD_RESPONSE', undefined, undefined, {
      status: 503,
      data: {
        errors: [{ code: 'queue_full', message: 'The service is busy, try again later.' }],
        status_code: 503,
      },
    } as AxiosResponse);
    expect(normalizeApiError(busy)).toMatchObject({
      status: 503,
      code: 'queue_full',
      retriable: true,
    });

    const disconnected = new AxiosError('connect ECONNREFUSED 10.0.0.5:8000 Bearer secret', 'ECONNREFUSED');
    const normalized = normalizeApiError(disconnected);
    expect(normalized).toEqual({
      status: null,
      code: 'connection_error',
      message: 'Unable to reach the server. Please try again.',
      retriable: true,
    });
    expect(JSON.stringify(normalized)).not.toContain('ECONNREFUSED');
    expect(JSON.stringify(normalized)).not.toContain('secret');
  });

  it('normalizes fallback detail and error objects', () => {
    const withDetail = new AxiosError('Not found', 'ERR_BAD_REQUEST', undefined, undefined, {
      status: 404,
      data: { detail: 'Set not found' },
    } as AxiosResponse);
    expect(normalizeApiError(withDetail)).toMatchObject({
      status: 404,
      code: 'not_found',
      message: 'Set not found',
      retriable: false,
    });

    const withError = new AxiosError('Bad gateway', 'ERR_BAD_RESPONSE', undefined, undefined, {
      status: 502,
      data: { error: 'Upstream unavailable' },
    } as AxiosResponse);
    expect(normalizeApiError(withError)).toMatchObject({
      status: 502,
      code: 'internal_error',
      message: 'Upstream unavailable',
      retriable: true,
    });
  });
});

describe('isAbortError', () => {
  it('detects AbortError and Axios cancellation errors', () => {
    const abortErr = new DOMException('Aborted', 'AbortError');
    expect(isAbortError(abortErr)).toBe(true);
    expect(isAbortError({ code: 'ERR_CANCELED', name: 'CanceledError' })).toBe(true);
    expect(isAbortError(new Error('Other'))).toBe(false);
  });
});
