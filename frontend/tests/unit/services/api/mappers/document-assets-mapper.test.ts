import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import {
  hasSummaryId,
  toCanonicalSetFromSummary,
  toLibraryMemberMeta,
} from '@/services/api/mappers/document-assets-mapper';
import type {
  AgentSearchResponse,
  DataCardResponse,
  DocumentLibrarySetSummaryResponse,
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

  it('filters out null-id summaries and preserves null name without empty-string fallback', () => {
    const nullId: DocumentLibrarySetSummaryResponse = {
      id: null,
      name: 'Ignored',
      container_id: null,
      container_type: null,
      description: null,
      documents: null,
      tags: null,
      propagate_source_acls: null,
      is_derivative_available: null,
    };
    const valid: DocumentLibrarySetSummaryResponse = { ...nullId, id: 'set-1', name: null };

    expect(hasSummaryId(nullId)).toBe(false);
    expect(hasSummaryId(valid)).toBe(true);
    if (hasSummaryId(valid)) {
      expect(toCanonicalSetFromSummary(valid)).toEqual({ id: 'set-1', name: null, description: null });
      expect(toLibraryMemberMeta(valid).id).toBe('set-1');
    }
  });
});
