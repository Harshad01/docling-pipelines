import type { DataCardFlow, DataCardResponse, DataCardRun, NormalizedApiError } from '@/types';

export type AssetErrorKind = 'unauthorized' | 'forbidden' | 'not_found' | 'error';

export type FlowResolution =
  | { status: 'found'; projectId: string | null }
  | { status: 'missing' }
  | { status: 'error'; error: NormalizedApiError };

export type RunTimingState = 'latest' | 'tied_latest' | 'time_unavailable' | 'none';

export interface SelectedProvenanceRun {
  jobId: string | null;
  jobName: string | null;
  run: DataCardRun;
}

export interface FlowProvenanceSelection {
  timingState: RunTimingState;
  runs: SelectedProvenanceRun[];
}

const ISO_TIMESTAMP_RE = /^\d{4}-\d{2}-\d{2}(?:[T\s]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?$/i;

function parseValidTimestampMs(value: string | null | undefined): number | null {
  if (!value) { return null; }
  const trimmed = value.trim();
  if (!ISO_TIMESTAMP_RE.test(trimmed)) { return null; }
  const ms = Date.parse(trimmed);
  return Number.isNaN(ms) ? null : ms;
}

export function selectLatestRunsForFlow(flow: DataCardFlow): FlowProvenanceSelection {
  const ordered: Array<SelectedProvenanceRun & { timestampMs: number | null }> = [];
  for (const job of flow.details.jobs) {
    for (const run of job.runs) {
      ordered.push({
        jobId: job.id,
        jobName: job.name,
        run,
        timestampMs: parseValidTimestampMs(run.executed_at),
      });
    }
  }

  if (ordered.length === 0) {
    return { timingState: 'none', runs: [] };
  }

  let maxMs: number | null = null;
  for (const entry of ordered) {
    if (entry.timestampMs !== null && (maxMs === null || entry.timestampMs > maxMs)) {
      maxMs = entry.timestampMs;
    }
  }

  if (maxMs === null) {
    return {
      timingState: 'time_unavailable',
      runs: ordered.map(({ jobId, jobName, run }) => ({ jobId, jobName, run })),
    };
  }

  const latest = ordered
    .filter((entry) => entry.timestampMs === maxMs)
    .map(({ jobId, jobName, run }) => ({ jobId, jobName, run }));

  return {
    timingState: latest.length > 1 ? 'tied_latest' : 'latest',
    runs: latest,
  };
}

export function classifyAssetError(error: NormalizedApiError | null | undefined): AssetErrorKind {
  if (error?.status === 401) { return 'unauthorized'; }
  if (error?.status === 403) { return 'forbidden'; }
  if (error?.status === 404) { return 'not_found'; }
  return 'error';
}

export function getErrorMessage(error: unknown, fallback: string): string {
  if (typeof error === 'object' && error !== null && 'message' in error) {
    const { message } = error;
    if (typeof message === 'string' && message.length > 0) {
      return message;
    }
  }
  return fallback;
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
