import type React from 'react';
import { useMemo, useRef, useState } from 'react';
import { useIntl } from 'react-intl';
import { Button, Tag } from '@carbon/react';
import { Add, Renew } from '@carbon/icons-react';
import { DeleteModal } from '@/components/common';
import { DefinitionItem, documentAssetMessages } from '@/components/DocumentAssets';
import { useAppDispatch } from '@/hooks';
import { removeLibrarySets } from '@/slices/documentAssetsSlice';
import type { CanonicalDocumentSet, DocumentLibraryResponse, LibraryMembersState } from '@/types';
import { getErrorMessage } from '@/utils/documentAssetHelpers';
import { AddDocumentSetsModal } from '../AddDocumentSetsModal';
import { LibrarySetsSection } from './LibrarySetsSection';
import { messages } from './LibraryOverview.messages';
import styles from './LibraryOverview.module.scss';

interface LibraryOverviewProps {
  readonly library: DocumentLibraryResponse;
  readonly libraryId: string;
  readonly membersState: LibraryMembersState;
  readonly onRefreshMembers: () => void;
}

export function LibraryOverview({
  library,
  libraryId,
  membersState,
  onRefreshMembers,
}: LibraryOverviewProps): React.JSX.Element {
  const intl = useIntl();
  const dispatch = useAppDispatch();

  const addButtonRef = useRef<HTMLButtonElement | null>(null);
  const removeTriggerRef = useRef<HTMLButtonElement | null>(null);
  const [addOpen, setAddOpen] = useState(false);
  const [removeTarget, setRemoveTarget] = useState<CanonicalDocumentSet | null>(null);
  const [removeError, setRemoveError] = useState<string | null>(null);

  const isLoading = membersState.status === 'idle' || membersState.status === 'loading';
  const existingMemberIds = useMemo(() => new Set(membersState.ids), [membersState.ids]);
  const tags = library.tags ?? [];
  const notProvided = intl.formatMessage(messages.notProvided);

  const handleCloseAdd = (): void => {
    setAddOpen(false);
    addButtonRef.current?.focus();
  };

  const handleCloseRemove = (): void => {
    setRemoveTarget(null);
    setRemoveError(null);
    removeTriggerRef.current?.focus();
  };

  const handleRequestRemove = (setRecord: CanonicalDocumentSet, trigger: HTMLButtonElement): void => {
    removeTriggerRef.current = trigger;
    setRemoveError(null);
    setRemoveTarget(setRecord);
  };

  const handleConfirmRemove = async (): Promise<void> => {
    if (!removeTarget) { return; }
    setRemoveError(null);
    try {
      await dispatch(removeLibrarySets({ libraryId, documentSetIds: [removeTarget.id] })).unwrap();
      setRemoveTarget(null);
      addButtonRef.current?.focus();
    } catch (err) {
      setRemoveError(getErrorMessage(err, intl.formatMessage(messages.removeErrorFallback)));
    }
  };

  return (
    <div className={styles.overview}>
      <section className={styles.detailsSection} aria-labelledby="library-details-heading">
        <h2 id="library-details-heading" className={styles.sectionHeading}>
          {intl.formatMessage(messages.detailsHeading)}
        </h2>
        <dl className={styles.detailsGrid}>
          <DefinitionItem
            term={intl.formatMessage(messages.labelDescription)}
            className={styles.detailItem}
            termClassName={styles.detailTerm}
            valueClassName={styles.detailValue}
          >
            {library.description ?? notProvided}
          </DefinitionItem>
          <DefinitionItem
            term={intl.formatMessage(messages.labelPurpose)}
            className={styles.detailItem}
            termClassName={styles.detailTerm}
            valueClassName={styles.detailValue}
          >
            {library.purpose ?? notProvided}
          </DefinitionItem>
          <DefinitionItem
            term={intl.formatMessage(messages.labelCreatedBy)}
            className={styles.detailItem}
            termClassName={styles.detailTerm}
            valueClassName={styles.detailValue}
          >
            {library.created_by ?? notProvided}
          </DefinitionItem>
          <DefinitionItem
            term={intl.formatMessage(messages.labelTags)}
            className={styles.detailItem}
            termClassName={styles.detailTerm}
            valueClassName={styles.detailValue}
          >
            {tags.length > 0 ? (
              <div className={styles.tagsRow}>
                {tags.map((tag) => <Tag key={tag} type="blue" size="sm">{tag}</Tag>)}
              </div>
            ) : (
              <span className={styles.mutedText}>{notProvided}</span>
            )}
          </DefinitionItem>
        </dl>
      </section>

      <section aria-labelledby="library-sets-heading">
        <div className={styles.setsHeader}>
          <h2 id="library-sets-heading" className={styles.setsHeaderHeading}>
            {intl.formatMessage(messages.setsHeading)}
          </h2>
          <div className={styles.setsActions}>
            <Button
              kind="ghost"
              size="sm"
              hasIconOnly
              renderIcon={Renew}
              iconDescription={intl.formatMessage(messages.refreshDescription)}
              disabled={isLoading}
              onClick={onRefreshMembers}
            />
            <Button
              ref={addButtonRef}
              kind="primary"
              size="sm"
              renderIcon={Add}
              disabled={!library.project_id}
              onClick={() => { setAddOpen(true); }}
            >
              {intl.formatMessage(messages.addDocumentSets)}
            </Button>
          </div>
        </div>
        <LibrarySetsSection
          projectId={library.project_id}
          membersState={membersState}
          isLoading={isLoading}
          onRefresh={onRefreshMembers}
          onOpenAdd={() => { setAddOpen(true); }}
          onRequestRemove={handleRequestRemove}
        />
      </section>

      {library.project_id && library.library_id && addOpen && (
        <AddDocumentSetsModal
          library={library}
          existingMemberIds={existingMemberIds}
          onClose={handleCloseAdd}
        />
      )}

      {removeTarget !== null && (
        <DeleteModal
          open
          assetType={intl.formatMessage(documentAssetMessages.documentSetAssetType)}
          assetName={removeTarget.name ?? removeTarget.id}
          title={intl.formatMessage(messages.removeTitle)}
          body={intl.formatMessage(messages.removeBody, {
            asset_name: <strong>{removeTarget.name ?? removeTarget.id}</strong>,
          })}
          confirmLabel={intl.formatMessage(messages.removeAction)}
          confirmingLabel={intl.formatMessage(messages.removingLabel)}
          error={removeError}
          onCancel={handleCloseRemove}
          onDelete={handleConfirmRemove}
        />
      )}
    </div>
  );
}
