import { http, HttpResponse } from 'msw';
import type {
  AgentSearchResponse,
  DataCardResponse,
  DocumentLibraryResponse,
  DocumentLibrarySetSummaryResponse,
  DocumentSetDerivativesResponse,
  DocumentSetResponse,
} from '@/types';

export const PRODUCER_FLOW_ID = '5d0c1f4a-1c6e-4a54-9d0c-6f1f6f0f9a11';

export const producerFlowHandler = (containerId: string | null = 'proj-1', name = 'support-ingest') =>
  http.get(`/api/flows/${PRODUCER_FLOW_ID}`, () =>
    HttpResponse.json({
      flow_id: PRODUCER_FLOW_ID,
      name,
      container_id: containerId,
    })
  );

export const tiedLatestDataCardFixture = (): DataCardResponse => ({
  purpose: null,
  summary: null,
  curator: null,
  language: null,
  collection_criteria: null,
  propagate_source_acls: null,
  flows: [
    {
      type: 'docpipe_flow',
      details: {
        id: 'flow-tied',
        name: 'Tied Flow',
        jobs: [
          {
            id: 'j1',
            name: null,
            documents: null,
            runs: [
              { id: 'r-old', executed_at: '2026-04-01T10:00:00Z', duration: 1, operators: [] },
              { id: 'r-tie-a', executed_at: '2026-04-01T12:00:00Z', duration: 2, operators: [] },
            ],
          },
          {
            id: 'j2',
            name: null,
            documents: null,
            runs: [
              { id: 'r-tie-b', executed_at: '2026-04-01T12:00:00Z', duration: 3, operators: [] },
              { id: 'r-bad', executed_at: 'not-a-timestamp', duration: 4, operators: [] },
            ],
          },
        ],
      },
    },
    {
      type: 'docpipe_flow',
      details: {
        id: 'flow-notime',
        name: 'No Time Flow',
        jobs: [
          {
            id: 'j3',
            name: null,
            documents: null,
            runs: [
              { id: 'r-null', executed_at: null, duration: null, operators: [] },
            ],
          },
        ],
      },
    },
  ],
});

export const libraryFixture = (
  overrides: Partial<DocumentLibraryResponse> = {}
): DocumentLibraryResponse => ({
  library_id: 'lib-1',
  name: 'Support Library',
  description: 'Support docs library',
  purpose: 'Customer support QA',
  original_size: 4096,
  final_size: 4096,
  tags: ['support'],
  created_by: 'jane.doe',
  href: '/api/v1/document-libraries/lib-1',
  document_set_ids: ['set-1'],
  project_id: 'proj-1',
  ...overrides,
});

export const documentSetFixture = (
  overrides: Partial<DocumentSetResponse> = {}
): DocumentSetResponse => ({
  id: 'set-1',
  name: 'Support Set',
  description: 'Published support articles.',
  storage_backend: 'duckdb',
  database_path: null,
  table_name: 'support_set',
  total_documents: 118,
  total_size_bytes: 4096,
  total_pages: 240,
  created_at: '2026-04-01T10:00:00Z',
  updated_at: '2026-04-01T11:30:00Z',
  metadata: {},
  ...overrides,
});

export const libraryMemberFixture = (
  overrides: Partial<DocumentLibrarySetSummaryResponse> = {}
): DocumentLibrarySetSummaryResponse => ({
  id: 'set-1',
  name: 'Support Set',
  container_id: 'proj-1',
  container_type: 'project',
  description: 'Published support articles.',
  documents: { size: 4096, count: 118 },
  tags: ['support'],
  propagate_source_acls: false,
  is_derivative_available: true,
  ...overrides,
});

/** Mirrors tests/fixtures/document_library_pages/data_card.json. */
export const dataCardFixture = (
  overrides: Partial<DataCardResponse> = {}
): DataCardResponse => ({
  purpose: 'Support knowledge base',
  summary: 'Published support articles and runbooks.',
  curator: { id: 'jane.doe', type: 'user' },
  language: 'en',
  collection_criteria: null,
  propagate_source_acls: false,
  flows: [
    {
      type: 'docpipe_flow',
      details: {
        id: '5d0c1f4a-1c6e-4a54-9d0c-6f1f6f0f9a11',
        name: 'support-ingest',
        jobs: [
          {
            id: 'job-1',
            name: null,
            documents: {
              input_count: 120,
              processed_count: 118,
              input_size: null,
              processed_size: 4096,
            },
            runs: [
              {
                id: 'run-1',
                executed_at: '2026-04-01T11:00:00Z',
                duration: 42,
                operators: [
                  {
                    type: 'ingest_source',
                    node_id: 'node_ingest',
                    name: 'Ingest',
                    sources: [{ input: 's3', name: 'support-bucket', paths: ['articles/'] }],
                    embeddings: [],
                    chunk_details: null,
                    derivative_store: null,
                    extraction: null,
                  },
                  {
                    type: 'chunker',
                    node_id: 'node_chunk',
                    name: 'Chunk',
                    sources: [],
                    embeddings: [],
                    chunk_details: { type: 'hybrid', size: 512 },
                    derivative_store: null,
                    extraction: null,
                  },
                  {
                    type: 'embeddings',
                    node_id: 'node_embed',
                    name: 'Embed',
                    sources: [],
                    embeddings: [
                      {
                        type: 'dense',
                        provider: 'watsonx',
                        model_id: 'ibm/slate-125m-english-rtrvr',
                        feature: 'embeddings',
                        dimension_size: 768,
                      },
                    ],
                    chunk_details: null,
                    derivative_store: null,
                    extraction: null,
                  },
                  {
                    type: 'vectordb',
                    node_id: 'node_vector',
                    name: 'Vectors',
                    sources: [],
                    embeddings: [],
                    chunk_details: null,
                    derivative_store: {
                      name: 'opensearch',
                      path: 'support_v1',
                      connection: null,
                      add_sparse_vector: false,
                      feature_mappings: null,
                      resolution: null,
                      retrievable: null,
                      producing_extraction_node_ids: [],
                    },
                    extraction: null,
                  },
                  {
                    type: 'knowledge_graph_extraction',
                    node_id: 'node_extract',
                    name: 'Extract',
                    sources: [],
                    embeddings: [],
                    chunk_details: null,
                    derivative_store: null,
                    extraction: {
                      provider: 'watsonx',
                      model_id: 'ibm/granite-3-8b-instruct',
                      sources: ['structure', 'open_llm'],
                    },
                  },
                  {
                    type: 'graph_store',
                    node_id: 'node_graph',
                    name: 'Graph',
                    sources: [],
                    embeddings: [],
                    chunk_details: null,
                    derivative_store: {
                      name: 'neo4j',
                      path: 'contracts',
                      connection: 'neo4j-prod',
                      add_sparse_vector: null,
                      feature_mappings: null,
                      resolution: {
                        strategy: 'contextual',
                        merge_above: 0.88,
                        embedding: { provider: 'watsonx', model_id: 'ibm/slate-30m-english-rtrvr' },
                      },
                      retrievable: true,
                      producing_extraction_node_ids: ['node_extract'],
                    },
                    extraction: null,
                  },
                ],
              },
            ],
          },
        ],
      },
    },
    {
      type: 'docpipe_flow',
      details: { id: 'inline-support-flow', name: 'inline-support-flow', jobs: [] },
    },
  ],
  ...overrides,
});

/** Mirrors tests/fixtures/document_library_pages/set_derivatives.json. */
export const setDerivativesFixture = (
  overrides: Partial<DocumentSetDerivativesResponse> = {}
): DocumentSetDerivativesResponse => ({
  document_set_id: '0c7f3d1e-6a1b-4a8b-9c52-0b1f1c2d3e4f',
  updated_at: '2026-04-01T11:30:00Z',
  vector_stores: [
    {
      provider: 'opensearch',
      path: 'support_v1',
      connection: null,
      add_sparse_vector: false,
      embedding: {
        embedding_type: 'dense',
        provider: 'watsonx',
        model_id: 'ibm/slate-125m-english-rtrvr',
        dimension_size: 768,
      },
      column_mapping: {
        document_id: null,
        text: null,
        vector: null,
        sparse: null,
        allowed_users: null,
      },
      correlatable: true,
    },
  ],
  graph_stores: [
    {
      backend: 'neo4j',
      connection: 'neo4j-prod',
      namespace: 'contracts',
      extraction: {
        provider: 'watsonx',
        model_id: 'ibm/granite-3-8b-instruct',
        sources: ['structure', 'open_llm'],
      },
      resolution: {
        strategy: 'contextual',
        merge_above: 0.88,
        embedding: { provider: 'watsonx', model_id: 'ibm/slate-30m-english-rtrvr' },
      },
      retrievable: true,
    },
    {
      backend: 'neo4j',
      connection: null,
      namespace: 'contracts',
      extraction: null,
      resolution: { strategy: 'contextual', merge_above: 0.9, embedding: null },
      retrievable: false,
    },
  ],
  acl_state: 'unprotected',
  acl_protected: false,
  purpose: 'Support knowledge base',
  summary: 'Published support articles and runbooks.',
  language: 'en',
  conflicts: [{ provider: 'neo4j', kind: 'ambiguous_library_target' }],
  ...overrides,
});

export const twoProjectDataCardFixture = (): DataCardResponse => ({
  purpose: 'Shared knowledge base',
  summary: 'Produced by two projects.',
  curator: { id: 'jane.doe', type: 'user' },
  language: 'en',
  collection_criteria: 'Cross-project runbooks',
  propagate_source_acls: true,
  flows: [
    {
      type: 'docpipe_flow',
      details: {
        id: 'flow-proj-p',
        name: 'Flow P',
        jobs: [
          {
            id: 'job-p',
            name: 'Job P',
            documents: null,
            runs: [
              {
                id: 'run-p',
                executed_at: '2026-04-02T10:00:00Z',
                duration: 12,
                operators: [
                  {
                    type: 'ingest_source',
                    node_id: 'n1',
                    name: 'Ingest P',
                    sources: [{ input: 's3', name: 'bucket-p', paths: ['p/'] }],
                    embeddings: [],
                    chunk_details: null,
                    derivative_store: null,
                    extraction: null,
                  },
                ],
              },
            ],
          },
        ],
      },
    },
    {
      type: 'docpipe_flow',
      details: {
        id: 'flow-proj-q',
        name: 'Flow Q',
        jobs: [
          {
            id: 'job-q',
            name: 'Job Q',
            documents: null,
            runs: [
              {
                id: 'run-q',
                executed_at: '2026-04-02T12:00:00Z',
                duration: 18,
                operators: [
                  {
                    type: 'ingest_source',
                    node_id: 'n2',
                    name: 'Ingest Q',
                    sources: [{ input: 'filesystem', name: 'dir-q', paths: ['q/'] }],
                    embeddings: [],
                    chunk_details: null,
                    derivative_store: null,
                    extraction: null,
                  },
                ],
              },
            ],
          },
        ],
      },
    },
  ],
});

/** Mirrors tests/fixtures/document_library_pages/agent_graph_only.json. */
export const agentGraphOnlyFixture = (
  overrides: Partial<AgentSearchResponse> = {}
): AgentSearchResponse => ({
  request_id: '0b3a5e52-7d54-4a6d-8a3e-2f6b1e8d9c01',
  generated_text: 'The supplier agreement renews on 1 January 2027.',
  results: [],
  status: 'success',
  execution_time: 1840,
  additional_info: {
    agent_trace: [
      { step: 1, tool: 'find_entities', item_count: 1, incomplete: false, duration_ms: 120 },
      { step: 2, tool: 'get_facts', item_count: 1, incomplete: false, duration_ms: 95 },
    ],
    agent_budget: {
      llm_calls: 3,
      max_llm_calls: 8,
      tool_calls: 2,
      max_tool_calls: 12,
      input_tokens: 2100,
      output_tokens: 180,
      elapsed_ms: 1840,
      max_elapsed_ms: 60000,
    },
    graph_evidence: [
      {
        graph_id: 'g1',
        fact_id: 'fact-17',
        document_id: 'doc-supplier-agreement',
        statement: 'The supplier agreement renews on 1 January 2027.',
        predicate: 'renews_on',
        roles: [{ role: 'subject', entity_id: 'ent-agreement' }],
        attributes_json: '{"literals":{"date":["2027-01-01"]}}',
        anchor_kind: 'entity',
        anchor_id: 'ent-agreement',
        sources: ['structure'],
        evidence: [
          {
            document_id: 'doc-supplier-agreement',
            chunk_sequence_number: 4,
            quote: 'renews on 1 January 2027',
            quote_start: 118,
            quote_end: 142,
            source_refs: ['#/texts/12'],
            pages: null,
            source_text: 'This agreement renews on 1 January 2027 unless terminated.',
            document_name: 'supplier-agreement.docx',
            document_location: null,
          },
        ],
      },
    ],
    graph_coverage: {
      incomplete: false,
      reasons: [],
      calls: [
        { graph_id: 'g1', tool: 'find_entities', incomplete: false, reasons: [] },
        { graph_id: 'g1', tool: 'get_facts', incomplete: false, reasons: [] },
      ],
    },
  },
  ...overrides,
});

/** Mirrors tests/fixtures/document_library_pages/agent_mixed_partial.json. */
export const agentMixedPartialFixture = (
  overrides: Partial<AgentSearchResponse> = {}
): AgentSearchResponse => ({
  request_id: '5c1e8a0f-93a2-4d57-b0c4-7a2d4c9e1f02',
  generated_text: 'Two clauses mention termination; the path search was cut short.',
  results: [
    {
      source: 'vector',
      data: [
        {
          document_id: 'doc-supplier-agreement',
          text: 'Either party may terminate with 30 days notice.',
          score: 0.82,
        },
      ],
      metadata: { document_set_id: '0c7f3d1e-6a1b-4a8b-9c52-0b1f1c2d3e4f' },
    },
  ],
  status: 'partial',
  execution_time: 4210,
  additional_info: {
    agent_trace: [
      { step: 1, tool: 'vector_search', item_count: 1, incomplete: false, duration_ms: 210 },
      { step: 2, tool: 'find_path', item_count: 0, incomplete: true, duration_ms: 3050 },
    ],
    agent_budget: {
      llm_calls: 4,
      max_llm_calls: 8,
      tool_calls: 2,
      max_tool_calls: 12,
      input_tokens: 3300,
      output_tokens: 260,
      elapsed_ms: 4210,
      max_elapsed_ms: 60000,
    },
    graph_evidence: [],
    graph_coverage: {
      incomplete: true,
      reasons: ['fanout_limit'],
      calls: [
        { graph_id: 'g1', tool: 'find_path', incomplete: true, reasons: ['fanout_limit'] },
      ],
    },
  },
  ...overrides,
});
