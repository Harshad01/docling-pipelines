import { describe, it, expect } from 'vitest';
import { selectLatestRunsForFlow } from '@/utils/documentAssetHelpers';
import type { DataCardFlow } from '@/types';

const makeFlow = (
  jobs: Array<{ id: string; runs: Array<{ id: string; executed_at: string | null }> }>
): DataCardFlow => ({
  type: 'docpipe_flow',
  details: {
    id: 'flow-1',
    name: 'Test Flow',
    jobs: jobs.map((job) => ({
      id: job.id,
      name: job.id,
      documents: null,
      runs: job.runs.map((run) => ({
        id: run.id,
        executed_at: run.executed_at,
        duration: 10,
        operators: [],
      })),
    })),
  },
});

describe('selectLatestRunsForFlow', () => {
  it('returns all runs tied at the greatest valid timestamp in returned job/run order', () => {
    const flow = makeFlow([
      {
        id: 'job-1',
        runs: [
          { id: 'r-old', executed_at: '2026-04-01T10:00:00Z' },
          { id: 'r-tie-1', executed_at: '2026-04-01T12:00:00Z' },
        ],
      },
      {
        id: 'job-2',
        runs: [
          { id: 'r-tie-2', executed_at: '2026-04-01T14:00:00+02:00' },
        ],
      },
    ]);

    const result = selectLatestRunsForFlow(flow);
    expect(result.timingState).toBe('tied_latest');
    expect(result.runs.map((r) => `${r.jobId}:${r.run.id}`)).toEqual([
      'job-1:r-tie-1',
      'job-2:r-tie-2',
    ]);
  });

  it('ignores malformed and null timestamps when a valid timestamp exists', () => {
    const flow = makeFlow([
      {
        id: 'job-1',
        runs: [
          { id: 'r-null', executed_at: null },
          { id: 'r-bad', executed_at: 'not-a-date' },
          { id: 'r-num', executed_at: '999999' },
          { id: 'r-valid', executed_at: '2026-04-01T11:00:00Z' },
        ],
      },
    ]);

    const result = selectLatestRunsForFlow(flow);
    expect(result.timingState).toBe('latest');
    expect(result.runs.map((r) => r.run.id)).toEqual(['r-valid']);
  });

  it('returns all runs in original order labeled time_unavailable when no valid timestamps exist', () => {
    const flow = makeFlow([
      {
        id: 'job-1',
        runs: [
          { id: 'r-1', executed_at: null },
          { id: 'r-2', executed_at: 'invalid' },
        ],
      },
    ]);

    const result = selectLatestRunsForFlow(flow);
    expect(result.timingState).toBe('time_unavailable');
    expect(result.runs.map((r) => r.run.id)).toEqual(['r-1', 'r-2']);
  });

  it('returns empty runs when a flow has no recorded runs', () => {
    const flow = makeFlow([{ id: 'job-1', runs: [] }]);
    const result = selectLatestRunsForFlow(flow);
    expect(result.timingState).toBe('none');
    expect(result.runs).toEqual([]);
  });
});
