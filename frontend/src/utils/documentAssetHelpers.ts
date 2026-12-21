import type { DataCardFlow, DataCardResponse, NormalizedApiError } from '@/types';

export type AssetErrorKind = 'unauthorized' | 'forbidden' | 'not_found' | 'error';

export function classifyAssetError(error: NormalizedApiError | null | undefined): AssetErrorKind {
  if (error?.status === 401) { return 'unauthorized'; }
  if (error?.status === 403) { return 'forbidden'; }
  if (error?.status === 404) { return 'not_found'; }
  return 'error';
}

export function extractRecordedFlowIds(card: DataCardResponse | null | undefined): string[] {
  if (!card) { return []; }
  const ids = new Set<string>();
  for (const flow of card.flows) {
    const flowId = flow.details.id;
    if (!flowId) { continue; }
    if (flowHasRecordedRuns(flow)) {
      ids.add(flowId);
    }
  }
  return [...ids];
}

export function flowHasRecordedRuns(flow: DataCardFlow): boolean {
  return flow.details.jobs.some((job) => job.runs.length > 0);
}
