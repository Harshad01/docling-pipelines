import type React from 'react';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { useIntl } from 'react-intl';
import { Checkbox, InlineLoading, InlineNotification, Modal } from '@carbon/react';
import {
  AssetErrorNotice,
  AssetPaginationBar,
  DOCUMENT_ASSET_PAGE_SIZE,
  EMPTY_PAGED_LIST,
} from '@/components/DocumentAssets';
import { useAppDispatch, useAppSelector } from '@/hooks';
import { addLibrarySets, fetchProjectSets } from '@/slices/documentAssetsSlice';
import type { CanonicalDocumentSet, DocumentLibraryResponse } from '@/types';
import { getErrorMessage } from '@/utils/documentAssetHelpers';
import { messages } from './AddDocumentSetsModal.messages';
import styles from './AddDocumentSetsModal.module.scss';

interface AddDocumentSetsModalProps {
  readonly library: DocumentLibraryResponse;
  readonly existingMemberIds: ReadonlySet<string>;
  readonly onClose: () => void;
}

export function AddDocumentSetsModal({
  library,
  existingMemberIds,
  onClose,
}: AddDocumentSetsModalProps): React.JSX.Element {
  const intl = useIntl();
  const dispatch = useAppDispatch();
  const libraryId = library.library_id ?? '';
  const projectId = library.project_id ?? '';

  const [offset, setOffset] = useState(0);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(() => new Set());
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);

  const projectSetsState = useAppSelector((state) => state.documentAssets.projectSets[projectId]) ?? EMPTY_PAGED_LIST;
  const setsById = useAppSelector((state) => state.documentAssets.sets);

  const loadCandidates = useCallback((targetOffset: number) => (
    dispatch(fetchProjectSets({ projectId, limit: DOCUMENT_ASSET_PAGE_SIZE, offset: targetOffset }))
  ), [dispatch, projectId]);

  useEffect(() => {
    if (!projectId) { return undefined; }
    const request = loadCandidates(offset);
    return () => { request.abort(); };
  }, [loadCandidates, offset, projectId]);

  const pageSets = useMemo(() => (
    projectSetsState.ids
      .map((id) => setsById[id])
      .filter((item): item is CanonicalDocumentSet => Boolean(item))
  ), [projectSetsState.ids, setsById]);

  const eligibleSets = useMemo(() => (
    pageSets.filter((item) => !existingMemberIds.has(item.id))
  ), [existingMemberIds, pageSets]);

  const isLoading = projectSetsState.status === 'idle' || projectSetsState.status === 'loading';
  const currentPage = Math.floor(offset / DOCUMENT_ASSET_PAGE_SIZE) + 1;
  const hasPrevious = offset > 0;
  // On GET /api/v1/document-sets, total is page count rather than global total.
  const hasNext = projectSetsState.status === 'loaded' && pageSets.length === DOCUMENT_ASSET_PAGE_SIZE;

  const toggleSelection = (setId: string, checked: boolean): void => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (checked) {
        next.add(setId);
      } else {
        next.delete(setId);
      }
      return next;
    });
  };

  const handleConfirm = async (): Promise<void> => {
    if (!libraryId || selectedIds.size === 0 || submitting) { return; }
    setSubmitting(true);
    setSubmitError(null);
    try {
      await dispatch(addLibrarySets({ libraryId, documentSetIds: [...selectedIds] })).unwrap();
      onClose();
    } catch (err) {
      setSubmitError(getErrorMessage(err, intl.formatMessage(messages.addErrorTitle)));
    } finally {
      setSubmitting(false);
    }
  };

  const renderBody = (): React.JSX.Element => {
    if (projectSetsState.status === 'error') {
      return (
        <AssetErrorNotice
          error={projectSetsState.error}
          errorTitle={intl.formatMessage(messages.loadError)}
          onRetry={() => { void loadCandidates(offset); }}
          className={styles.notice}
        />
      );
    }

    if (isLoading) {
      return <InlineLoading description={intl.formatMessage(messages.loading)} />;
    }

    if (pageSets.length === 0) {
      return <p className={styles.emptyText}>{intl.formatMessage(messages.noEligible)}</p>;
    }

    if (eligibleSets.length === 0) {
      return <p className={styles.emptyText}>{intl.formatMessage(messages.allOnPageAdded)}</p>;
    }

    return (
      <fieldset aria-label={intl.formatMessage(messages.selectionListLabel)}>
        <ul className={styles.candidateList}>
          {eligibleSets.map((setRecord) => (
            <li key={setRecord.id} className={styles.candidateRow}>
              <Checkbox
                id={`add-set-${setRecord.id}`}
                labelText={setRecord.name ?? setRecord.id}
                checked={selectedIds.has(setRecord.id)}
                disabled={submitting}
                onChange={(_e, { checked }) => { toggleSelection(setRecord.id, checked); }}
              />
              {setRecord.description && (
                <p className={styles.description}>{setRecord.description}</p>
              )}
            </li>
          ))}
        </ul>
      </fieldset>
    );
  };

  return (
    <Modal
      open
      modalHeading={intl.formatMessage(messages.heading)}
      primaryButtonText={intl.formatMessage(messages.primaryButton)}
      secondaryButtonText={intl.formatMessage(messages.cancelButton)}
      primaryButtonDisabled={selectedIds.size === 0 || submitting}
      preventCloseOnClickOutside
      onRequestClose={onClose}
      onRequestSubmit={() => { void handleConfirm(); }}
    >
      {submitError && (
        <InlineNotification
          kind="error"
          lowContrast
          hideCloseButton
          className={styles.notice}
          title={intl.formatMessage(messages.addErrorTitle)}
          subtitle={submitError}
        />
      )}
      {renderBody()}
      {!isLoading && (hasPrevious || hasNext) && (
        <AssetPaginationBar
          currentPage={currentPage}
          hasPrevious={hasPrevious}
          hasNext={hasNext}
          disabled={submitting}
          onPrevious={() => { setOffset((prev) => Math.max(0, prev - DOCUMENT_ASSET_PAGE_SIZE)); }}
          onNext={() => { setOffset((prev) => prev + DOCUMENT_ASSET_PAGE_SIZE); }}
        />
      )}
    </Modal>
  );
}
