import type React from 'react';
import { useMemo, useRef, useState } from 'react';
import { useIntl } from 'react-intl';
import { Link } from 'react-router-dom';
import { Button, InlineNotification, Tag } from '@carbon/react';
import { Add, Renew, TrashCan } from '@carbon/icons-react';
import { NoDataEmptyState } from '@carbon/ibm-products';
import {
  DeleteModal,
  SharedDataTable,
  type SharedDataTableHeader,
  type SharedDataTableRow,
} from '@/components/common';
import { generateRoute } from '@/config';
import { useAppDispatch, useAppSelector, useTheme } from '@/hooks';
import { removeLibrarySets } from '@/slices/documentAssetsSlice';
import type {
  CanonicalDocumentSet,
  DocumentLibraryResponse,
  LibraryMembersState,
  NormalizedApiError,
} from '@/types';
import { classifyAssetError } from '@/utils/documentAssetHelpers';
import { AddDocumentSetsModal } from '../AddDocumentSetsModal';
import { messages } from './LibraryOverview.messages';
import styles from './LibraryOverview.module.scss';

interface LibraryOverviewProps {
  readonly library: DocumentLibraryResponse;
  readonly libraryId: string;
  readonly membersState: LibraryMembersState;
  readonly onRefreshMembers: () => void;
}

interface MemberViewRow {
  set: CanonicalDocumentSet;
  documentCount: number | null;
  derivativeAvailable: boolean | null;
}

export function LibraryOverview({
  library,
  libraryId,
  membersState,
  onRefreshMembers,
}: LibraryOverviewProps): React.JSX.Element {
  const intl = useIntl();
  const { isDarkMode } = useTheme();
  const dispatch = useAppDispatch();

  const setsById = useAppSelector((state) => state.documentAssets.sets);
  const addButtonRef = useRef<HTMLButtonElement | null>(null);
  const [addOpen, setAddOpen] = useState(false);
  const [removeTarget, setRemoveTarget] = useState<CanonicalDocumentSet | null>(null);
  const [removeError, setRemoveError] = useState<string | null>(null);
  const removeTriggerRef = useRef<HTMLButtonElement | null>(null);

  const isLoading = membersState.status === 'idle' || membersState.status === 'loading';
  const existingMemberIds = useMemo(() => new Set(membersState.ids), [membersState.ids]);

  const memberRows: MemberViewRow[] = useMemo(() => (
    membersState.ids.map((id) => {
      const setRecord = setsById[id] ?? { id, name: id, description: null };
      const meta = membersState.memberMetaBySetId[id];
      return {
        set: setRecord,
        documentCount: meta?.documents?.count ?? null,
        derivativeAvailable: meta?.is_derivative_available ?? null,
      };
    })
  ), [membersState.ids, membersState.memberMetaBySetId, setsById]);

  const memberMap = useMemo(() => (
    new Map(memberRows.map((row) => [row.set.id, row]))
  ), [memberRows]);

  const headers: SharedDataTableHeader[] = useMemo(() => [
    { key: 'name', header: intl.formatMessage(messages.headerName) },
    { key: 'description', header: intl.formatMessage(messages.headerDescription) },
    { key: 'documents', header: intl.formatMessage(messages.headerDocuments) },
    { key: 'derivatives', header: intl.formatMessage(messages.headerDerivatives) },
    { key: 'actions', header: intl.formatMessage(messages.headerActions) },
  ], [intl]);

  const tableRows: SharedDataTableRow[] = useMemo(() => memberRows.map((row) => ({
    id: row.set.id,
    name: row.set.name ?? row.set.id,
    description: row.set.description ?? intl.formatMessage(messages.notProvided),
    documents: row.documentCount !== null ? String(row.documentCount) : intl.formatMessage(messages.notProvided),
    derivatives: row.derivativeAvailable === true
      ? intl.formatMessage(messages.derivativesAvailable)
      : row.derivativeAvailable === false
        ? intl.formatMessage(messages.derivativesUnavailable)
        : intl.formatMessage(messages.derivativesUnknown),
    actions: null,
  })), [intl, memberRows]);

  const handleCloseAdd = (): void => {
    setAddOpen(false);
    addButtonRef.current?.focus();
  };

  const handleCloseRemove = (): void => {
    setRemoveTarget(null);
    setRemoveError(null);
    removeTriggerRef.current?.focus();
  };

  const handleConfirmRemove = async (): Promise<void> => {
    if (!removeTarget) { return; }
    setRemoveError(null);
    try {
      await dispatch(removeLibrarySets({ libraryId, documentSetIds: [removeTarget.id] })).unwrap();
      setRemoveTarget(null);
      setRemoveError(null);
      addButtonRef.current?.focus();
    } catch (err) {
      const apiErr = err as NormalizedApiError | undefined;
      setRemoveError(apiErr?.message ?? intl.formatMessage(messages.removeErrorFallback));
      throw err;
    }
  };

  const renderDerivativeTag = (available: boolean | null): React.JSX.Element => {
    if (available === true) {
      return <Tag type="green" size="sm">{intl.formatMessage(messages.derivativesAvailable)}</Tag>;
    }
    if (available === false) {
      return <Tag type="red" size="sm">{intl.formatMessage(messages.derivativesUnavailable)}</Tag>;
    }
    return <Tag type="gray" size="sm">{intl.formatMessage(messages.derivativesUnknown)}</Tag>;
  };

  const renderSetsContent = (): React.JSX.Element => {
    if (membersState.status === 'error') {
      const kind = classifyAssetError(membersState.error);
      const title = kind === 'unauthorized'
        ? intl.formatMessage(messages.unauthorizedTitle)
        : kind === 'forbidden'
          ? intl.formatMessage(messages.forbiddenTitle)
          : intl.formatMessage(messages.errorTitle);
      const subtitle = kind === 'unauthorized'
        ? intl.formatMessage(messages.unauthorizedSubtitle)
        : kind === 'forbidden'
          ? intl.formatMessage(messages.forbiddenSubtitle)
          : membersState.error?.message;
      return (
        <div>
          <InlineNotification
            kind="error"
            lowContrast
            hideCloseButton
            className={styles.errorNotice}
            title={title}
            subtitle={subtitle}
          />
          {kind === 'error' && (
            <Button kind="tertiary" size="sm" renderIcon={Renew} onClick={onRefreshMembers}>
              {intl.formatMessage(messages.retry)}
            </Button>
          )}
        </div>
      );
    }

    if (!isLoading && memberRows.length === 0) {
      return (
        <NoDataEmptyState
          className={styles.emptyState}
          illustrationTheme={isDarkMode ? 'dark' : 'light'}
          illustrationPosition="top"
          size="sm"
          title={intl.formatMessage(messages.emptyTitle)}
          subtitle={intl.formatMessage(messages.emptySubtitle)}
          action={library.project_id ? {
            text: intl.formatMessage(messages.addDocumentSets),
            onClick: () => { setAddOpen(true); },
            renderIcon: Add,
            kind: 'tertiary',
          } : undefined}
        />
      );
    }

    return (
      <SharedDataTable
        headers={headers}
        rows={tableRows}
        loading={isLoading}
        size="md"
        renderCell={(cell, row) => {
          const item = memberMap.get(row.id);
          if (!item) { return undefined; }
          if (cell.info.header === 'name') {
            return (
              <Link
                to={generateRoute.documentSet(item.set.id, library.project_id)}
                className={styles.setLink}
              >
                {item.set.name ?? item.set.id}
              </Link>
            );
          }
          if (cell.info.header === 'description' && !item.set.description) {
            return <span className={styles.mutedText}>{intl.formatMessage(messages.notProvided)}</span>;
          }
          if (cell.info.header === 'derivatives') {
            return renderDerivativeTag(item.derivativeAvailable);
          }
          if (cell.info.header === 'actions') {
            return (
              <Button
                kind="ghost"
                size="sm"
                hasIconOnly
                renderIcon={TrashCan}
                iconDescription={intl.formatMessage(messages.removeActionLabel, {
                  name: item.set.name ?? item.set.id,
                })}
                onClick={(event: React.MouseEvent<HTMLButtonElement>) => {
                  removeTriggerRef.current = event.currentTarget;
                  setRemoveError(null);
                  setRemoveTarget(item.set);
                }}
              />
            );
          }
          return undefined;
        }}
      />
    );
  };

  const tags = library.tags ?? [];
  const notProvided = intl.formatMessage(messages.notProvided);

  return (
    <div className={styles.overview}>
      <section className={styles.detailsSection} aria-labelledby="library-details-heading">
        <h2 id="library-details-heading" className={styles.sectionHeading}>
          {intl.formatMessage(messages.detailsHeading)}
        </h2>
        <dl className={styles.detailsGrid}>
          <div className={styles.detailItem}>
            <dt className={styles.detailTerm}>{intl.formatMessage(messages.labelDescription)}</dt>
            <dd className={styles.detailValue}>{library.description ?? notProvided}</dd>
          </div>
          <div className={styles.detailItem}>
            <dt className={styles.detailTerm}>{intl.formatMessage(messages.labelPurpose)}</dt>
            <dd className={styles.detailValue}>{library.purpose ?? notProvided}</dd>
          </div>
          <div className={styles.detailItem}>
            <dt className={styles.detailTerm}>{intl.formatMessage(messages.labelCreatedBy)}</dt>
            <dd className={styles.detailValue}>{library.created_by ?? notProvided}</dd>
          </div>
          <div className={styles.detailItem}>
            <dt className={styles.detailTerm}>{intl.formatMessage(messages.labelTags)}</dt>
            <dd className={styles.detailValue}>
              {tags.length > 0 ? (
                <div className={styles.tagsRow}>
                  {tags.map((tag) => <Tag key={tag} type="blue" size="sm">{tag}</Tag>)}
                </div>
              ) : (
                <span className={styles.mutedText}>{notProvided}</span>
              )}
            </dd>
          </div>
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
        {renderSetsContent()}
      </section>

      {library.project_id && addOpen && (
        <AddDocumentSetsModal
          open
          libraryId={libraryId}
          projectId={library.project_id}
          existingMemberIds={existingMemberIds}
          launcherRef={addButtonRef}
          onClose={handleCloseAdd}
        />
      )}

      {removeTarget !== null && (
        <DeleteModal
          open
          assetType="Document set"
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
