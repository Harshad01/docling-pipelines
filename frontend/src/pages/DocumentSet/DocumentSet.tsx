import type React from 'react';
import { useCallback, useEffect, useState } from 'react';
import { useIntl } from 'react-intl';
import { useParams, useSearchParams } from 'react-router-dom';
import { InlineLoading, InlineNotification, Tag } from '@carbon/react';
import { Renew } from '@carbon/icons-react';
import { ErrorEmptyState, NotFoundEmptyState } from '@carbon/ibm-products';
import { PageLayout } from '@/components';
import {
  ContainingLibrariesSection,
  DocumentSetDataCard,
  DocumentSetOutputs,
  DocumentSetProvenance,
} from '@/components/DocumentSet';
import { useAppDispatch, useAppSelector, useTheme } from '@/hooks';
import { makeSelectProject } from '@/selectors';
import { getFlow, getProject } from '@/services/api';
import { normalizeApiError } from '@/services/api/errors';
import * as projectMapper from '@/services/api/mappers/project-mapper';
import {
  containingLibrariesCacheKey,
  fetchContainingLibraries,
  fetchDataCard,
  fetchDocumentSet,
  fetchSetDerivatives,
} from '@/slices/documentAssetsSlice';
import { setProject } from '@/slices/projectsSlice';
import type { DocumentLibraryResponse, NormalizedApiError } from '@/types';
import { classifyAssetError, extractRecordedFlowIds } from '@/utils/documentAssetHelpers';
import { messages } from './DocumentSet.messages';
import styles from './DocumentSet.module.scss';

export type FlowResolution =
  | { status: 'found'; projectId: string | null }
  | { status: 'missing' }
  | { status: 'error'; error: NormalizedApiError };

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

export function DocumentSet(): React.JSX.Element {
  const intl = useIntl();
  const { isDarkMode } = useTheme();
  const dispatch = useAppDispatch();
  const { document_set_id: documentSetId = '' } = useParams<{ document_set_id: string }>();
  const [searchParams] = useSearchParams();
  const projectIdParam = searchParams.get('project_id');

  const setRecord = useAppSelector((state) => state.documentAssets.sets[documentSetId]);
  const setDetailState = useAppSelector((state) => state.documentAssets.setDetail[documentSetId]);
  const dataCardState = useAppSelector((state) => state.documentAssets.dataCards[documentSetId]);
  const derivativesState = useAppSelector((state) => state.documentAssets.derivatives[documentSetId]);
  const containingKey = containingLibrariesCacheKey(documentSetId, projectIdParam);
  const containingState = useAppSelector((state) => state.documentAssets.containingLibraries[containingKey]);
  const librariesById = useAppSelector((state) => state.documentAssets.libraries);
  const project = useAppSelector(makeSelectProject(projectIdParam));

  const [resolutionAttempt, setResolutionAttempt] = useState(0);
  const [producerResolution, setProducerResolution] = useState<ProducerResolutionState>(emptyResolution);

  const loadSetAndCard = useCallback(() => {
    if (!documentSetId) { return undefined; }
    const setReq = dispatch(fetchDocumentSet({ documentSetId }));
    const cardReq = dispatch(fetchDataCard({ documentSetId }));
    const derivativesReq = dispatch(fetchSetDerivatives({ documentSetId }));
    const containingReq = dispatch(fetchContainingLibraries({
      documentSetId,
      projectId: projectIdParam,
    }));
    return () => {
      setReq.abort();
      cardReq.abort();
      derivativesReq.abort();
      containingReq.abort();
    };
  }, [dispatch, documentSetId, projectIdParam]);

  useEffect(() => loadSetAndCard(), [loadSetAndCard]);

  useEffect(() => {
    if (!projectIdParam || project) { return; }
    let cancelled = false;
    void getProject(projectIdParam)
      .then((res) => {
        if (cancelled) { return; }
        const domain = projectMapper.fromResponse(res.data);
        dispatch(setProject({ projectId: domain.id, project: domain }));
      })
      .catch(() => {
        // Breadcrumb falls back gracefully if project metadata cannot be loaded.
      });
    return () => { cancelled = true; };
  }, [dispatch, project, projectIdParam]);

  const cardLoaded = dataCardState?.status === 'loaded';
  const cardData = cardLoaded ? dataCardState.data : null;
  const cardKey = `${documentSetId}:${dataCardState?.requestId ?? ''}:${resolutionAttempt}`;

  useEffect(() => {
    if (!cardLoaded || !cardData) {
      setProducerResolution(emptyResolution(cardKey));
      return;
    }
    const flowIds = extractRecordedFlowIds(cardData);
    if (flowIds.length === 0) {
      setProducerResolution({ forCardKey: cardKey, loading: false, flows: {}, firstError: null });
      return;
    }

    let cancelled = false;
    setProducerResolution({ forCardKey: cardKey, loading: true, flows: {}, firstError: null });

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
      setProducerResolution({ forCardKey: cardKey, loading: false, flows, firstError });
    });

    return () => { cancelled = true; };
  }, [cardData, cardKey, cardLoaded]);

  const handleRetryAssociation = (): void => {
    if (dataCardState?.status === 'error') {
      void dispatch(fetchDataCard({ documentSetId }));
    }
    setResolutionAttempt((prev) => prev + 1);
  };

  if (!documentSetId) {
    return (
      <PageLayout fullBleed>
        <div className={styles.centeredState}>
          <NotFoundEmptyState
            illustrationTheme={isDarkMode ? 'dark' : 'light'}
            title={intl.formatMessage(messages.notFoundTitle)}
            subtitle={intl.formatMessage(messages.notFoundSubtitle)}
          />
        </div>
      </PageLayout>
    );
  }

  if (setDetailState?.status === 'error') {
    const kind = classifyAssetError(setDetailState.error);
    if (kind === 'not_found') {
      return (
        <PageLayout fullBleed>
          <div className={styles.centeredState}>
            <NotFoundEmptyState
              illustrationTheme={isDarkMode ? 'dark' : 'light'}
              title={intl.formatMessage(messages.notFoundTitle)}
              subtitle={intl.formatMessage(messages.notFoundSubtitle)}
            />
          </div>
        </PageLayout>
      );
    }

    const title = kind === 'unauthorized'
      ? intl.formatMessage(messages.unauthorizedTitle)
      : kind === 'forbidden'
        ? intl.formatMessage(messages.forbiddenTitle)
        : intl.formatMessage(messages.loadErrorTitle);
    const subtitle = kind === 'unauthorized'
      ? intl.formatMessage(messages.unauthorizedSubtitle)
      : kind === 'forbidden'
        ? intl.formatMessage(messages.forbiddenSubtitle)
        : setDetailState.error?.message;

    return (
      <PageLayout fullBleed>
        <div className={styles.centeredState}>
          <ErrorEmptyState
            illustrationTheme={isDarkMode ? 'dark' : 'light'}
            title={title}
            subtitle={subtitle}
            action={kind === 'error' ? {
              text: intl.formatMessage(messages.retry),
              onClick: () => { void dispatch(fetchDocumentSet({ documentSetId })); },
              renderIcon: Renew,
              kind: 'tertiary',
            } : undefined}
          />
        </div>
      </PageLayout>
    );
  }

  const cardErrorKind = dataCardState?.status === 'error' ? classifyAssetError(dataCardState.error) : null;
  const isCardAbsent = cardErrorKind === 'not_found';
  const hasCardAssociationError = dataCardState?.status === 'error' && !isCardAbsent;
  const isResolvingProducers = cardLoaded && (producerResolution.forCardKey !== cardKey || producerResolution.loading);

  if (
    !setRecord ||
    !setDetailState ||
    setDetailState.status === 'idle' ||
    setDetailState.status === 'loading' ||
    (projectIdParam && (!dataCardState || dataCardState.status === 'idle' || dataCardState.status === 'loading')) ||
    (projectIdParam && isResolvingProducers)
  ) {
    return (
      <PageLayout fullBleed>
        <div className={styles.centeredState}>
          <InlineLoading description={intl.formatMessage(messages.loading)} />
        </div>
      </PageLayout>
    );
  }

  const associationError = hasCardAssociationError
    ? dataCardState.error
    : producerResolution.forCardKey === cardKey
      ? producerResolution.firstError
      : null;

  if (projectIdParam && associationError) {
    const kind = classifyAssetError(associationError);
    const title = kind === 'unauthorized'
      ? intl.formatMessage(messages.unauthorizedTitle)
      : kind === 'forbidden'
        ? intl.formatMessage(messages.forbiddenTitle)
        : intl.formatMessage(messages.associationErrorTitle);
    const subtitle = kind === 'unauthorized'
      ? intl.formatMessage(messages.unauthorizedSubtitle)
      : kind === 'forbidden'
        ? intl.formatMessage(messages.forbiddenSubtitle)
        : associationError.message;

    return (
      <PageLayout fullBleed>
        <div className={styles.centeredState}>
          <ErrorEmptyState
            illustrationTheme={isDarkMode ? 'dark' : 'light'}
            title={title}
            subtitle={subtitle}
            action={kind === 'error' ? {
              text: intl.formatMessage(messages.retry),
              onClick: handleRetryAssociation,
              renderIcon: Renew,
              kind: 'tertiary',
            } : undefined}
          />
        </div>
      </PageLayout>
    );
  }

  const liveProjectIds = new Set<string>();
  Object.values(producerResolution.flows).forEach((entry) => {
    if (entry.status === 'found' && entry.projectId) {
      liveProjectIds.add(entry.projectId);
    }
  });

  if (projectIdParam && !liveProjectIds.has(projectIdParam)) {
    return (
      <PageLayout fullBleed>
        <div className={styles.centeredState}>
          <NotFoundEmptyState
            illustrationTheme={isDarkMode ? 'dark' : 'light'}
            title={intl.formatMessage(messages.notFoundTitle)}
            subtitle={intl.formatMessage(messages.notFoundInProjectSubtitle)}
          />
        </div>
      </PageLayout>
    );
  }

  const isUnassigned = !projectIdParam &&
    !hasCardAssociationError &&
    !isResolvingProducers &&
    liveProjectIds.size === 0 &&
    !producerResolution.firstError;

  return (
    <PageLayout fullBleed>
      <div className={styles.page}>
        <div className={styles.headerZone}>
          <div className={styles.titleRow}>
            <h1 className={styles.title}>{setRecord.name ?? documentSetId}</h1>
            {isUnassigned && (
              <Tag type="gray" size="sm">
                {intl.formatMessage(messages.unassignedLabel)}
              </Tag>
            )}
          </div>
          {isUnassigned && (
            <InlineNotification
              kind="info"
              lowContrast
              hideCloseButton
              className={styles.notice}
              title={intl.formatMessage(messages.unassignedLabel)}
              subtitle={intl.formatMessage(messages.unassignedSubtitle)}
            />
          )}
        </div>

        <div className={styles.contentZone}>
          <DocumentSetProvenance
            card={cardData}
            flowResolutions={producerResolution.forCardKey === cardKey ? producerResolution.flows : {}}
          />
          <DocumentSetDataCard
            card={cardData}
            loading={!dataCardState || dataCardState.status === 'idle' || dataCardState.status === 'loading'}
            absent={isCardAbsent}
            error={hasCardAssociationError ? dataCardState.error : null}
            onRetry={() => { void dispatch(fetchDataCard({ documentSetId })); }}
          />
          <DocumentSetOutputs
            derivatives={derivativesState?.status === 'loaded' ? derivativesState.data : null}
            loading={!derivativesState || derivativesState.status === 'idle' || derivativesState.status === 'loading'}
            error={derivativesState?.status === 'error' ? derivativesState.error : null}
            onRetry={() => { void dispatch(fetchSetDerivatives({ documentSetId })); }}
          />
          <ContainingLibrariesSection
            libraries={(containingState?.ids ?? [])
              .map((id) => librariesById[id])
              .filter((lib): lib is DocumentLibraryResponse => Boolean(lib))}
            loading={!containingState || containingState.status === 'idle' || containingState.status === 'loading'}
            error={containingState?.status === 'error' ? containingState.error : null}
            onRetry={() => {
              void dispatch(fetchContainingLibraries({
                documentSetId,
                projectId: projectIdParam,
              }));
            }}
          />
        </div>
      </div>
    </PageLayout>
  );
}
