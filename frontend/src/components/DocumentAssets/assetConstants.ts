import type { PagedIdListState } from '@/types';

export const DOCUMENT_ASSET_PAGE_SIZE = 20;

export const EMPTY_PAGED_LIST: PagedIdListState = {
  status: 'idle',
  ids: [],
  limit: DOCUMENT_ASSET_PAGE_SIZE,
  offset: 0,
  total: null,
  error: null,
  requestId: null,
};
