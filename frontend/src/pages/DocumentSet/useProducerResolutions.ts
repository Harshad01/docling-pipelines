import { useEffect, useState } from 'react';
import { getFlow } from '@/services/api';
import { normalizeApiError } from '@/services/api/errors';
import type { DataCardResponse, NormalizedApiError } from '@/types';
import { extractRecordedFlowIds, type FlowResolution } from '@/utils/documentAssetHelpers';

export interface ProducerResolutionResult {
  loading: boolean;
  flows: Record<string, FlowResolution>;
  firstError: NormalizedApiError | null;
  liveProjectIds: Set<string>;
}

interface ProducerResolutionState {
  forCardKey: string;
  loading: boolean;
  flows: Record<string, FlowResolution>;
  firstError: NormalizedApiError | null;
}

const emptyResolution = (key = ''): ProducerResolutionState => ({
  forCardKey: key,
  loading: false,
  flows: {},
  firstError: null,
});

export function useProducerResolutions(
  documentSetId: string,
  cardLoaded: boolean,
  cardData: DataCardResponse | null,
  requestId: string | null | undefined,
  attempt: number
): ProducerResolutionResult {
  const cardKey = `${documentSetId}:${requestId ?? ''}:${attempt}`;
  const [state, setState] = useState<ProducerResolutionState>(emptyResolution);

  useEffect(() => {
    if (!cardLoaded || !cardData) {
      setState(emptyResolution(cardKey));
      return;
    }
    const flowIds = extractRecordedFlowIds(cardData);
    if (flowIds.length === 0) {
      setState(emptyResolution(cardKey));
      return;
    }

    let cancelled = false;
    setState({ forCardKey: cardKey, loading: true, flows: {}, firstError: null });

    void Promise.allSettled(
      flowIds.map(async (flowId) => {
        const res = await getFlow(flowId);
        return { flowId, projectId: res.data.container_id ?? null };
      })
    ).then((results) => {
      if (cancelled) { return; }
      const flows: Record<string, FlowResolution> = {};
      let firstError: NormalizedApiError | null = null;

      results.forEach((result, index) => {
        const flowId = flowIds[index];
        if (!flowId) { return; }
        if (result.status === 'fulfilled') {
          flows[flowId] = { status: 'found', projectId: result.value.projectId };
          return;
        }
        const normalized = normalizeApiError(result.reason);
        if (normalized.status === 404) {
          flows[flowId] = { status: 'missing' };
          return;
        }
        flows[flowId] = { status: 'error', error: normalized };
        firstError ??= normalized;
      });

      setState({ forCardKey: cardKey, loading: false, flows, firstError });
    });

    return () => { cancelled = true; };
  }, [cardData, cardKey, cardLoaded]);

  const isCurrent = state.forCardKey === cardKey;
  const flows = isCurrent ? state.flows : {};
  const liveProjectIds = new Set<string>();
  Object.values(flows).forEach((entry) => {
    if (entry.status === 'found' && entry.projectId) {
      liveProjectIds.add(entry.projectId);
    }
  });

  return {
    loading: cardLoaded && (!isCurrent || state.loading),
    flows,
    firstError: isCurrent ? state.firstError : null,
    liveProjectIds,
  };
}
