/**
 * Wire DTOs and normalized state types for document libraries, document sets,
 * data cards, derivatives, and the interim retrieval agent.
 */

export interface DocumentLibraryResponse {
  library_id: string | null;
  name: string | null;
  description: string | null;
  purpose: string | null;
  original_size: number | null;
  final_size: number | null;
  tags: string[] | null;
  created_by: string | null;
  href: string | null;
  document_set_ids: string[];
  project_id: string | null;
}

export interface LibraryDocumentCountResponse {
  size: number | null;
  count: number | null;
}

export interface DocumentLibrarySetSummaryResponse {
  id: string | null;
  name: string | null;
  container_id: string | null;
  container_type: string | null;
  description: string | null;
  documents: LibraryDocumentCountResponse | null;
  tags: string[] | null;
  propagate_source_acls: boolean | null;
  is_derivative_available: boolean | null;
}

export interface DocumentSetsRetrievedResponse {
  document_sets: DocumentLibrarySetSummaryResponse[];
}

export interface DocumentSetResponse {
  id: string;
  name: string;
  description: string | null;
  storage_backend: string;
  database_path: string | null;
  table_name: string | null;
  total_documents: number;
  total_size_bytes: number;
  total_pages: number;
  created_at: string;
  updated_at: string;
  metadata: Record<string, unknown>;
}

export interface DocumentSetListResponse {
  items: DocumentSetResponse[];
  total: number;
  limit: number;
  offset: number;
}

export interface DataCardCurator {
  id: string | null;
  type: string | null;
}

export interface DataCardDocuments {
  input_count: number | null;
  processed_count: number | null;
  input_size: number | null;
  processed_size: number | null;
}

export interface DataCardSource {
  input: string | null;
  name: string | null;
  paths: string[];
}

export interface DataCardEmbedding {
  type: string | null;
  provider: string | null;
  model_id: string | null;
  feature: string | null;
  dimension_size: number | null;
}

export interface DataCardChunkDetails {
  type: string | null;
  size: number | null;
}

export interface DataCardFeatureMapping {
  feature_name: string | null;
  mapped_column_name: string | null;
}

export interface DataCardGraphEmbedding {
  provider: string | null;
  model_id: string | null;
}

export interface DataCardGraphResolution {
  strategy: 'contextual';
  merge_above: number;
  embedding: DataCardGraphEmbedding | null;
}

export interface DataCardExtraction {
  provider: string | null;
  model_id: string | null;
  sources: string[];
}

export interface DataCardDerivativeStore {
  name: string | null;
  path: string | null;
  connection: string | null;
  add_sparse_vector: boolean | null;
  feature_mappings: DataCardFeatureMapping[] | null;
  resolution: DataCardGraphResolution | null;
  retrievable: boolean | null;
  producing_extraction_node_ids: string[];
}

export interface DataCardOperator {
  type: string | null;
  node_id: string | null;
  name: string | null;
  sources: DataCardSource[];
  embeddings: DataCardEmbedding[];
  chunk_details: DataCardChunkDetails | null;
  derivative_store: DataCardDerivativeStore | null;
  extraction: DataCardExtraction | null;
}

export interface DataCardRun {
  id: string | null;
  executed_at: string | null;
  duration: number | null;
  operators: DataCardOperator[];
}

export interface DataCardJob {
  id: string | null;
  name: string | null;
  documents: DataCardDocuments | null;
  runs: DataCardRun[];
}

export interface DataCardFlowDetails {
  id: string | null;
  name: string | null;
  jobs: DataCardJob[];
}

export interface DataCardFlow {
  type: string | null;
  details: DataCardFlowDetails;
}

export interface DataCardResponse {
  purpose: string | null;
  summary: string | null;
  curator: DataCardCurator | null;
  language: string | null;
  collection_criteria: string | null;
  propagate_source_acls: boolean | null;
  flows: DataCardFlow[];
}

export interface VectorEmbeddingResponse {
  embedding_type: string | null;
  provider: string | null;
  model_id: string | null;
  dimension_size: number | null;
}

export interface VectorColumnMappingResponse {
  document_id: string | null;
  text: string | null;
  vector: string | null;
  sparse: string | null;
  allowed_users: string | null;
}

export interface VectorStoreResponse {
  provider: string;
  path: string;
  connection: string | null;
  add_sparse_vector: boolean | null;
  embedding: VectorEmbeddingResponse | null;
  column_mapping: VectorColumnMappingResponse;
  correlatable: boolean;
}

export interface GraphResolutionEmbeddingResponse {
  provider: string | null;
  model_id: string | null;
}

export interface GraphResolutionResponse {
  strategy: 'contextual';
  merge_above: number;
  embedding: GraphResolutionEmbeddingResponse | null;
}

export interface GraphExtractionResponse {
  provider: string | null;
  model_id: string | null;
  sources: string[];
}

export interface GraphStoreResponse {
  backend: string;
  connection: string | null;
  namespace: string;
  extraction: GraphExtractionResponse | null;
  resolution: GraphResolutionResponse;
  retrievable: boolean;
}

export type DerivativeConflictKind =
  | 'embedding_model'
  | 'embedding_dimension'
  | 'resolution_threshold'
  | 'extraction_model'
  | 'ambiguous_library_target';

export interface DerivativeConflictResponse {
  provider: string;
  kind: DerivativeConflictKind;
}

export type AclState = 'protected' | 'unprotected' | 'unknown';

export interface DocumentSetDerivativesResponse {
  document_set_id: string | null;
  updated_at: string | null;
  vector_stores: VectorStoreResponse[];
  graph_stores: GraphStoreResponse[];
  acl_state: AclState;
  acl_protected: boolean;
  purpose: string | null;
  summary: string | null;
  language: string | null;
  conflicts: DerivativeConflictResponse[];
}

export type AgentToolName =
  | 'describe_library'
  | 'vector_search'
  | 'list_tables'
  | 'read_table_rows'
  | 'calculate_table_column'
  | 'list_documents'
  | 'find_entities'
  | 'expand_entity'
  | 'find_path'
  | 'get_facts'
  | 'get_chunk_context';

export type AgentSearchStatus = 'success' | 'partial' | 'error';

export interface AgentSearchConfig {
  limit?: number | null;
}

export interface AgentSearchRequest {
  document_library_id: string;
  query: string;
  search_config?: AgentSearchConfig | null;
}

export interface AgentJobResponse {
  query_id: string;
  status: 'pending';
}

export interface VectorHitResponse {
  document_id: string;
  text: string | null;
  score: number;
}

export interface VectorResultMetadataResponse {
  document_set_id: string;
}

export interface VectorResultResponse {
  source: 'vector';
  data: VectorHitResponse[];
  metadata: VectorResultMetadataResponse;
}

export type GraphEvidenceAnchorKind = 'entity' | 'document';
export type GraphExtractionSource = 'structure' | 'open_llm' | 'schema_llm';

export interface GraphEvidenceRole {
  role: string;
  entity_id: string;
}

export interface GraphEvidenceEntry {
  document_id: string;
  chunk_sequence_number: number;
  quote: string;
  quote_start: number | null;
  quote_end: number | null;
  source_refs: string[];
  pages: number[] | null;
  source_text: string | null;
  document_name: string | null;
  document_location: string | null;
}

export interface GraphEvidenceItem {
  graph_id: string;
  fact_id: string;
  document_id: string;
  statement: string;
  predicate: string;
  roles: GraphEvidenceRole[];
  attributes_json: string;
  anchor_kind: GraphEvidenceAnchorKind;
  anchor_id: string;
  sources: GraphExtractionSource[];
  evidence: GraphEvidenceEntry[];
}

export type GraphCoverageReasonCode =
  | 'result_limit'
  | 'fanout_limit'
  | 'candidate_limit'
  | 'output_limit'
  | 'deadline'
  | 'unavailable'
  | 'source_unavailable';

export interface GraphCoverageCall {
  graph_id: string;
  tool: AgentToolName;
  incomplete: boolean;
  reasons: GraphCoverageReasonCode[];
}

export interface GraphCoverage {
  incomplete: boolean;
  reasons: GraphCoverageReasonCode[];
  calls: GraphCoverageCall[];
}

export interface AgentTraceEntryResponse {
  step: number;
  tool: AgentToolName;
  item_count: number;
  incomplete: boolean;
  duration_ms: number;
}

export interface AgentBudgetResponse {
  llm_calls: number;
  max_llm_calls: number;
  tool_calls: number;
  max_tool_calls: number;
  input_tokens: number;
  output_tokens: number;
  elapsed_ms: number;
  max_elapsed_ms: number;
}

export interface AgentAdditionalInfoResponse {
  agent_trace: AgentTraceEntryResponse[];
  agent_budget: AgentBudgetResponse;
  graph_evidence?: GraphEvidenceItem[];
  graph_coverage?: GraphCoverage;
}

export interface AgentSearchResponse {
  request_id: string;
  generated_text: string | null;
  results: VectorResultResponse[];
  status: AgentSearchStatus;
  execution_time: number;
  additional_info: AgentAdditionalInfoResponse;
}

export interface ApiErrorTarget {
  type: string;
  name: string;
}

export interface ApiErrorDetail {
  code: string;
  message: string;
  more_info?: string | null;
  target?: ApiErrorTarget | null;
}

export interface ApiErrorResponse {
  errors: ApiErrorDetail[];
  trace?: string;
  status_code?: number;
}

export interface NormalizedApiError {
  status: number | null;
  code: string;
  message: string;
  trace?: string;
  retriable: boolean;
}

export type AsyncResourceStatus = 'idle' | 'loading' | 'loaded' | 'error';

/**
 * Canonical set record stored in `documentAssets.sets` keyed by `id`.
 * Detail fields remain optional when the record was seeded from a library member summary.
 */
export interface CanonicalDocumentSet {
  id: string;
  name: string | null;
  description: string | null;
  storage_backend?: string;
  database_path?: string | null;
  table_name?: string | null;
  total_documents?: number;
  total_size_bytes?: number;
  total_pages?: number;
  created_at?: string;
  updated_at?: string;
  metadata?: Record<string, unknown>;
}

/** Library-scoped membership metadata kept per `(libraryId, documentSetId)`. */
export interface LibraryMemberMeta {
  id: string;
  container_id: string | null;
  container_type: string | null;
  documents: LibraryDocumentCountResponse | null;
  tags: string[];
  propagate_source_acls: boolean | null;
  is_derivative_available: boolean | null;
}

export interface PagedIdListState {
  status: AsyncResourceStatus;
  ids: string[];
  limit: number;
  offset: number;
  total: number | null;
  error: NormalizedApiError | null;
  requestId: string | null;
}

export interface ResourceRequestState {
  status: AsyncResourceStatus;
  error: NormalizedApiError | null;
  requestId: string | null;
}

export interface ResourceValueState<T> {
  status: AsyncResourceStatus;
  data: T | null;
  error: NormalizedApiError | null;
  requestId: string | null;
}

export interface LibraryMembersState {
  status: AsyncResourceStatus;
  ids: string[];
  memberMetaBySetId: Record<string, LibraryMemberMeta>;
  stale: boolean;
  error: NormalizedApiError | null;
  requestId: string | null;
}

export interface ContainingLibrariesState {
  status: AsyncResourceStatus;
  documentSetId: string;
  projectId: string | null;
  ids: string[];
  limit: number;
  offset: number;
  stale: boolean;
  error: NormalizedApiError | null;
  requestId: string | null;
}

export interface MembershipMutationState {
  loading: boolean;
  error: NormalizedApiError | null;
}

export type ChatTurnStatus = 'submitting' | 'pending' | 'completed' | 'failed' | 'cancelled';

export interface ChatTurn {
  turnId: string;
  query: string;
  queryId: string | null;
  status: ChatTurnStatus;
  answer: AgentSearchResponse | null;
  error: NormalizedApiError | null;
}

export interface ChatSessionState {
  sessionKey: string | null;
  principalKey: string | null;
  libraryId: string | null;
  generation: number;
  turns: ChatTurn[];
  pendingTurnId: string | null;
  isPolling: boolean;
}

export interface DocumentAssetsState {
  libraries: Record<string, DocumentLibraryResponse>;
  sets: Record<string, CanonicalDocumentSet>;
  projectLibraries: Record<string, PagedIdListState>;
  projectSets: Record<string, PagedIdListState>;
  libraryDetail: Record<string, ResourceRequestState>;
  libraryMembers: Record<string, LibraryMembersState>;
  membershipMutations: Record<string, MembershipMutationState>;
  setDetail: Record<string, ResourceRequestState>;
  dataCards: Record<string, ResourceValueState<DataCardResponse>>;
  derivatives: Record<string, ResourceValueState<DocumentSetDerivativesResponse>>;
  containingLibraries: Record<string, ContainingLibrariesState>;
  chat: ChatSessionState;
}
