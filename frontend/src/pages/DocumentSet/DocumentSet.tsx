import type React from 'react';
import { useCallback, useEffect, useState } from 'react';
import { useIntl } from 'react-intl';
import { useParams, useSearchParams } from 'react-router-dom';
import { InlineNotification, Tag } from '@carbon/react';
import { PageLayout } from '@/components';
import { AssetErrorPage, AssetLoadingPage, AssetNotFoundPage } from '@/components/DocumentAssets';
import {
  ContainingLibrariesSection,
  DocumentSetDataCard,
  DocumentSetOutputs,
  DocumentSetProvenance,
} from '@/components/DocumentSet';
import { useAppDispatch, useAppSelector, useEnsureProjectLoaded } from '@/hooks';
import {
  containingLibrariesCacheKey,
  fetchContainingLibraries,
  fetchDataCard,
  fetchDocumentSet,
  fetchSetDerivatives,
} from '@/slices/documentAssetsSlice';
import type { DocumentLibraryResponse } from '@/types';
import { classifyAssetError } from '@/utils/documentAssetHelpers';
import { useProducerResolutions } from './useProducerResolutions';
import { messages } from './DocumentSet.messages';
import styles from './DocumentSet.module.scss';

export function DocumentSet(): React.JSX.Element {
  const intl = useIntl();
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

  const [resolutionAttempt, setResolutionAttempt] = useState(0);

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
  useEnsureProjectLoaded(projectIdParam);

  const cardLoaded = dataCardState?.status === 'loaded';
  const cardData = cardLoaded ? dataCardState.data : null;
  const producers = useProducerResolutions(documentSetId, cardLoaded, cardData, dataCardState?.requestId, resolutionAttempt);

  const handleRetryAssociation = (): void => {
    if (dataCardState?.status === 'error') {
      void dispatch(fetchDataCard({ documentSetId }));
    }
    setResolutionAttempt((prev) => prev + 1);
  };

  if (!documentSetId) {
    return <AssetNotFoundPage title={intl.formatMessage(messages.notFoundTitle)} subtitle={intl.formatMessage(messages.notFoundSubtitle)} />;
  }

  if (setDetailState?.status === 'error') {
    if (classifyAssetError(setDetailState.error) === 'not_found') {
      return <AssetNotFoundPage title={intl.formatMessage(messages.notFoundTitle)} subtitle={intl.formatMessage(messages.notFoundSubtitle)} />;
    }
    return (
      <AssetErrorPage
        error={setDetailState.error}
        errorTitle={intl.formatMessage(messages.loadErrorTitle)}
        unauthorizedSubtitle={intl.formatMessage(messages.unauthorizedSubtitle)}
        forbiddenSubtitle={intl.formatMessage(messages.forbiddenSubtitle)}
        onRetry={() => { void dispatch(fetchDocumentSet({ documentSetId })); }}
      />
    );
  }

  const cardErrorKind = dataCardState?.status === 'error' ? classifyAssetError(dataCardState.error) : null;
  const isCardAbsent = cardErrorKind === 'not_found';
  const hasCardAssociationError = dataCardState?.status === 'error' && !isCardAbsent;
  const isCardLoading = !dataCardState || dataCardState.status === 'idle' || dataCardState.status === 'loading';
  const isSetLoading = !setRecord || !setDetailState || setDetailState.status === 'idle' || setDetailState.status === 'loading';

  // Wait for association data on both project-scoped and context-free routes so
  // failing card or producer lookups surface as retryable errors rather than
  // flashing empty provenance or an unassigned label.
  if (isSetLoading || isCardLoading || producers.loading) {
    return <AssetLoadingPage description={intl.formatMessage(messages.loading)} />;
  }

  const associationError = hasCardAssociationError ? dataCardState.error : producers.firstError;
  if (associationError) {
    return (
      <AssetErrorPage
        error={associationError}
        errorTitle={intl.formatMessage(messages.associationErrorTitle)}
        unauthorizedSubtitle={intl.formatMessage(messages.unauthorizedSubtitle)}
        forbiddenSubtitle={intl.formatMessage(messages.forbiddenSubtitle)}
        onRetry={handleRetryAssociation}
      />
    );
  }

  if (projectIdParam && !producers.liveProjectIds.has(projectIdParam)) {
    return (
      <AssetNotFoundPage
        title={intl.formatMessage(messages.notFoundTitle)}
        subtitle={intl.formatMessage(messages.notFoundInProjectSubtitle)}
      />
    );
  }

  const isUnassigned = !projectIdParam && producers.liveProjectIds.size === 0;
  const containingLibraries = (containingState?.ids ?? [])
    .map((id) => librariesById[id])
    .filter((lib): lib is DocumentLibraryResponse => Boolean(lib));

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
            flowResolutions={producers.flows}
            onRetryFlow={() => { setResolutionAttempt((prev) => prev + 1); }}
          />
          <DocumentSetDataCard
            card={cardData}
            loading={isCardLoading}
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
            libraries={containingLibraries}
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
