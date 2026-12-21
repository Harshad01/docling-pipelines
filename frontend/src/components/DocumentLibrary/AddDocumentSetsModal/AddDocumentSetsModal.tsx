import type React from 'react';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useIntl } from 'react-intl';
import {
  Button,
  Checkbox,
  InlineLoading,
  InlineNotification,
  Modal,
} from '@carbon/react';
import { ChevronLeft, ChevronRight, Renew } from '@carbon/icons-react';
import { useAppDispatch, useAppSelector } from '@/hooks';
import { addLibrarySets, fetchProjectSets } from '@/slices/documentAssetsSlice';
import type { CanonicalDocumentSet, NormalizedApiError, PagedIdListState } from '@/types';
import { classifyAssetError } from '@/utils/documentAssetHelpers';
import { messages } from './AddDocumentSetsModal.messages';
import styles from './AddDocumentSetsModal.module.scss';

const PAGE_SIZE = 20;
const EMPTY_PAGED_LIST: PagedIdListState = {
  status: 'idle',
  ids: [],
  limit: PAGE_SIZE,
  offset: 0,
  total: null,
  error: null,
  requestId: null,
};

interface AddDocumentSetsModalProps {
  readonly open: boolean;
  readonly libraryId: string;
  readonly projectId: string;
  readonly existingMemberIds: ReadonlySet<string>;
  readonly launcherRef: React.RefObject<HTMLButtonElement | null>;
  readonly onClose: () => void;
}

export function AddDocumentSetsModal({
  open,
  libraryId,
  projectId,
  existingMemberIds,
  launcherRef,
  onClose,
}: AddDocumentSetsModalProps): React.JSX.Element {
  const intl = useIntl();
  const dispatch = useAppDispatch();

  const [offset, setOffset] = useState(0);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(() => new Set());
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const wasOpenRef = useRef(false);

  const projectSetsState = useAppSelector((state) => state.documentAssets.projectSets[projectId]) ?? EMPTY_PAGED_LIST;
  const setsById = useAppSelector((state) => state.documentAssets.sets);

  useEffect(() => {
    if (open && !wasOpenRef.current) {
      setOffset(0);
      setSelectedIds(new Set());
      setSubmitError(null);
    }
    if (!open && wasOpenRef.current) {
      launcherRef.current?.focus();
    }
    wasOpenRef.current = open;
  }, [launcherRef, open]);

  const loadCandidates = useCallback((targetOffset: number) => (
    dispatch(fetchProjectSets({ projectId, limit: PAGE_SIZE, offset: targetOffset }))
  ), [dispatch, projectId]);

  useEffect(() => {
    if (!open || !projectId) { return undefined; }
    const request = loadCandidates(offset);
    return () => { request.abort(); };
  }, [loadCandidates, offset, open, projectId]);

  const pageSets = useMemo(() => (
    projectSetsState.ids
      .map((id) => setsById[id])
      .filter((item): item is CanonicalDocumentSet => Boolean(item))
  ), [projectSetsState.ids, setsById]);

  const eligibleSets = useMemo(() => (
    pageSets.filter((item) => !existingMemberIds.has(item.id))
  ), [existingMemberIds, pageSets]);

  const isLoading = projectSetsState.status === 'idle' || projectSetsState.status === 'loading';
  const currentPage = Math.floor(offset / PAGE_SIZE) + 1;
  const hasPrevious = offset > 0;
  // On GET /api/v1/document-sets, total is page count rather than global total.
  const hasNext = projectSetsState.status === 'loaded' && pageSets.length === PAGE_SIZE;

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
    if (selectedIds.size === 0 || submitting) { return; }
    setSubmitting(true);
    setSubmitError(null);
    try {
      await dispatch(addLibrarySets({ libraryId, documentSetIds: [...selectedIds] })).unwrap();
      onClose();
    } catch (err) {
      const apiErr = err as NormalizedApiError | undefined;
      setSubmitError(apiErr?.message ?? intl.formatMessage(messages.addErrorTitle));
    } finally {
      setSubmitting(false);
    }
  };

  const renderBody = (): React.JSX.Element => {
    if (projectSetsState.status === 'error') {
      const kind = classifyAssetError(projectSetsState.error);
      const title = kind === 'unauthorized'
        ? intl.formatMessage(messages.unauthorizedTitle)
        : kind === 'forbidden'
          ? intl.formatMessage(messages.forbiddenTitle)
          : intl.formatMessage(messages.loadError);
      return (
        <div>
          <InlineNotification
            kind="error"
            lowContrast
            hideCloseButton
            className={styles.notice}
            title={title}
            subtitle={projectSetsState.error?.message}
          />
          {kind === 'error' && (
            <Button
              kind="tertiary"
              size="sm"
              renderIcon={Renew}
              onClick={() => { void loadCandidates(offset); }}
            >
              {intl.formatMessage(messages.retry)}
            </Button>
          )}
        </div>
      );
    }

    if (isLoading) {
      return <InlineLoading description={intl.formatMessage(messages.loading)} />;
    }

    if (pageSets.length === 0) {
      return (
        <p className={styles.emptyText}>
          {intl.formatMessage(messages.noEligible)}
        </p>
      );
    }

    if (eligibleSets.length === 0) {
      return (
        <p className={styles.emptyText}>
          {intl.formatMessage(messages.allOnPageAdded)}
        </p>
      );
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
      open={open}
      modalHeading={intl.formatMessage(messages.heading)}
      primaryButtonText={intl.formatMessage(messages.primaryButton)}
      secondaryButtonText={intl.formatMessage(messages.cancelButton)}
      primaryButtonDisabled={selectedIds.size === 0 || submitting}
      launcherButtonRef={launcherRef}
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
        <div className={styles.paginationBar}>
          <span className={styles.pageIndicator}>
            {intl.formatMessage(messages.pageLabel, { page: currentPage })}
          </span>
          <Button
            kind="ghost"
            size="sm"
            hasIconOnly
            renderIcon={ChevronLeft}
            iconDescription={intl.formatMessage(messages.previousPage)}
            disabled={!hasPrevious || submitting}
            onClick={() => { setOffset((prev) => Math.max(0, prev - PAGE_SIZE)); }}
          />
          <Button
            kind="ghost"
            size="sm"
            hasIconOnly
            renderIcon={ChevronRight}
            iconDescription={intl.formatMessage(messages.nextPage)}
            disabled={!hasNext || submitting}
            onClick={() => { setOffset((prev) => prev + PAGE_SIZE); }}
          />
        </div>
      )}
    </Modal>
  );
}
