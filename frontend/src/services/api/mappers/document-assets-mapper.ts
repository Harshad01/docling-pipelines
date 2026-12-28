import type {
  CanonicalDocumentSet,
  DocumentLibrarySetSummaryResponse,
  DocumentSetResponse,
  LibraryMemberMeta,
} from '@/types';

export type DocumentLibrarySetSummaryWithId = DocumentLibrarySetSummaryResponse & { id: string };

export const hasSummaryId = (
  item: DocumentLibrarySetSummaryResponse
): item is DocumentLibrarySetSummaryWithId => item.id !== null;

export function toCanonicalDocumentSet(raw: DocumentSetResponse): CanonicalDocumentSet {
  return {
    id: raw.id,
    name: raw.name,
    description: raw.description,
    storage_backend: raw.storage_backend,
    database_path: raw.database_path,
    table_name: raw.table_name,
    total_documents: raw.total_documents,
    total_size_bytes: raw.total_size_bytes,
    total_pages: raw.total_pages,
    created_at: raw.created_at,
    updated_at: raw.updated_at,
    metadata: raw.metadata,
  };
}

export function toCanonicalSetFromSummary(raw: DocumentLibrarySetSummaryWithId): CanonicalDocumentSet {
  return {
    id: raw.id,
    name: raw.name,
    description: raw.description,
  };
}

export function toLibraryMemberMeta(raw: DocumentLibrarySetSummaryWithId): LibraryMemberMeta {
  return {
    id: raw.id,
    container_id: raw.container_id,
    container_type: raw.container_type,
    documents: raw.documents,
    tags: raw.tags ?? [],
    propagate_source_acls: raw.propagate_source_acls,
    is_derivative_available: raw.is_derivative_available,
  };
}
