import type React from 'react';
import { useMemo } from 'react';
import { useIntl } from 'react-intl';
import { Link } from 'react-router-dom';
import { Button, Tag } from '@carbon/react';
import { Add, TrashCan } from '@carbon/icons-react';
import { NoDataEmptyState } from '@carbon/ibm-products';
import { SharedDataTable, type SharedDataTableHeader, type SharedDataTableRow } from '@/components/common';
import { AssetErrorNotice } from '@/components/DocumentAssets';
import { generateRoute } from '@/config';
import { useAppSelector, useTheme } from '@/hooks';
import type { CanonicalDocumentSet, LibraryMembersState } from '@/types';
import { messages } from './LibraryOverview.messages';
import styles from './LibraryOverview.module.scss';

interface MemberViewRow {
  set: CanonicalDocumentSet;
  documentCount: number | null;
  derivativeAvailable: boolean | null;
}

function DerivativeTag({ available }: { readonly available: boolean | null }): React.JSX.Element {
  const intl = useIntl();
  if (available === true) {
    return <Tag type="green" size="sm">{intl.formatMessage(messages.derivativesAvailable)}</Tag>;
  }
  if (available === false) {
    return <Tag type="red" size="sm">{intl.formatMessage(messages.derivativesUnavailable)}</Tag>;
  }
  return <Tag type="gray" size="sm">{intl.formatMessage(messages.derivativesUnknown)}</Tag>;
}

function formatDerivativeLabel(intl: ReturnType<typeof useIntl>, available: boolean | null): string {
  if (available === true) { return intl.formatMessage(messages.derivativesAvailable); }
  if (available === false) { return intl.formatMessage(messages.derivativesUnavailable); }
  return intl.formatMessage(messages.derivativesUnknown);
}

interface LibrarySetsSectionProps {
  readonly projectId: string | null;
  readonly membersState: LibraryMembersState;
  readonly isLoading: boolean;
  readonly onRefresh: () => void;
  readonly onOpenAdd: () => void;
  readonly onRequestRemove: (setRecord: CanonicalDocumentSet, trigger: HTMLButtonElement) => void;
}

export function LibrarySetsSection({
  projectId,
  membersState,
  isLoading,
  onRefresh,
  onOpenAdd,
  onRequestRemove,
}: LibrarySetsSectionProps): React.JSX.Element {
  const intl = useIntl();
  const { isDarkMode } = useTheme();
  const setsById = useAppSelector((state) => state.documentAssets.sets);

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
    derivatives: formatDerivativeLabel(intl, row.derivativeAvailable),
    actions: null,
  })), [intl, memberRows]);

  if (membersState.status === 'error') {
    return (
      <AssetErrorNotice
        error={membersState.error}
        errorTitle={intl.formatMessage(messages.errorTitle)}
        unauthorizedSubtitle={intl.formatMessage(messages.unauthorizedSubtitle)}
        forbiddenSubtitle={intl.formatMessage(messages.forbiddenSubtitle)}
        onRetry={onRefresh}
        className={styles.notice}
      />
    );
  }

  if (!isLoading && memberRows.length === 0) {
    const action = projectId
      ? {
          text: intl.formatMessage(messages.addDocumentSets),
          onClick: onOpenAdd,
          renderIcon: Add,
          kind: 'tertiary' as const,
        }
      : undefined;

    return (
      <NoDataEmptyState
        className={styles.emptyState}
        illustrationTheme={isDarkMode ? 'dark' : 'light'}
        illustrationPosition="top"
        size="sm"
        title={intl.formatMessage(messages.emptyTitle)}
        subtitle={intl.formatMessage(messages.emptySubtitle)}
        action={action}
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
              to={generateRoute.documentSet(item.set.id, projectId)}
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
          return <DerivativeTag available={item.derivativeAvailable} />;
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
                onRequestRemove(item.set, event.currentTarget);
              }}
            />
          );
        }
        return undefined;
      }}
    />
  );
}
