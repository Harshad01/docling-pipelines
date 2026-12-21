import type React from 'react';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { useIntl } from 'react-intl';
import { Link } from 'react-router-dom';
import { Button, InlineNotification } from '@carbon/react';
import { ChevronLeft, ChevronRight, Renew } from '@carbon/icons-react';
import { NoDataEmptyState } from '@carbon/ibm-products';
import { SharedDataTable, type SharedDataTableHeader, type SharedDataTableRow } from '@/components/common';
import { generateRoute } from '@/config';
import { useAppDispatch, useAppSelector, useTheme } from '@/hooks';
import { fetchProjectLibraries } from '@/slices/documentAssetsSlice';
import type { DocumentLibraryResponse, PagedIdListState } from '@/types';
import { classifyAssetError } from '@/utils/documentAssetHelpers';
import { messages } from './DocumentLibrariesSection.messages';
import styles from './DocumentLibrariesSection.module.scss';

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

interface DocumentLibrariesSectionProps {
  readonly projectId: string;
}

export function DocumentLibrariesSection({ projectId }: DocumentLibrariesSectionProps): React.JSX.Element {
  const intl = useIntl();
  const { isDarkMode } = useTheme();
  const dispatch = useAppDispatch();

  const [pagination, setPagination] = useState<{ projectId: string; offset: number }>({
    projectId,
    offset: 0,
  });
  const offset = pagination.projectId === projectId ? pagination.offset : 0;

  const listState = useAppSelector((state) => state.documentAssets.projectLibraries[projectId]) ?? EMPTY_PAGED_LIST;
  const librariesById = useAppSelector((state) => state.documentAssets.libraries);

  const loadLibraries = useCallback((targetProjectId: string, targetOffset: number) => (
    dispatch(fetchProjectLibraries({ projectId: targetProjectId, limit: PAGE_SIZE, offset: targetOffset }))
  ), [dispatch]);

  useEffect(() => {
    const request = loadLibraries(projectId, offset);
    return () => { request.abort(); };
  }, [loadLibraries, offset, projectId]);

  const isLoading = listState.status === 'idle' || listState.status === 'loading';
  const libraries = useMemo(() => (
    listState.ids
      .map((id) => librariesById[id])
      .filter((lib): lib is DocumentLibraryResponse => Boolean(lib))
  ), [librariesById, listState.ids]);

  const headers: SharedDataTableHeader[] = useMemo(() => [
    { key: 'name', header: intl.formatMessage(messages.headerName) },
    { key: 'description', header: intl.formatMessage(messages.headerDescription) },
  ], [intl]);

  const rows: SharedDataTableRow[] = useMemo(() => libraries.map((lib) => ({
    id: lib.library_id ?? '',
    name: lib.name ?? lib.library_id ?? '',
    description: lib.description ?? intl.formatMessage(messages.notProvided),
  })), [intl, libraries]);

  const libraryMap = useMemo(() => (
    new Map(libraries.map((lib) => [lib.library_id ?? '', lib]))
  ), [libraries]);

  const currentPage = Math.floor(offset / PAGE_SIZE) + 1;
  const hasPrevious = offset > 0;
  const hasNext = listState.status === 'loaded' && libraries.length === PAGE_SIZE;

  const handleRefresh = (): void => {
    void loadLibraries(projectId, offset);
  };

  const renderContent = (): React.JSX.Element => {
    if (listState.status === 'error') {
      const kind = classifyAssetError(listState.error);
      const title = kind === 'unauthorized'
        ? intl.formatMessage(messages.unauthorizedTitle)
        : kind === 'forbidden'
          ? intl.formatMessage(messages.forbiddenTitle)
          : intl.formatMessage(messages.errorTitle);
      const subtitle = kind === 'unauthorized'
        ? intl.formatMessage(messages.unauthorizedSubtitle)
        : kind === 'forbidden'
          ? intl.formatMessage(messages.forbiddenSubtitle)
          : listState.error?.message;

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
            <Button kind="tertiary" size="sm" renderIcon={Renew} onClick={handleRefresh}>
              {intl.formatMessage(messages.retry)}
            </Button>
          )}
        </div>
      );
    }

    if (!isLoading && libraries.length === 0) {
      return (
        <div>
          <NoDataEmptyState
            className={styles.emptyState}
            illustrationTheme={isDarkMode ? 'dark' : 'light'}
            illustrationPosition="top"
            size="sm"
            title={intl.formatMessage(messages.emptyTitle)}
            subtitle={intl.formatMessage(messages.emptySubtitle)}
          />
          {hasPrevious && (
            <div className={styles.paginationBar}>
              <Button
                kind="ghost"
                size="sm"
                renderIcon={ChevronLeft}
                onClick={() => { setPagination({ projectId, offset: Math.max(0, offset - PAGE_SIZE) }); }}
              >
                {intl.formatMessage(messages.previousPage)}
              </Button>
            </div>
          )}
        </div>
      );
    }

    return (
      <>
        <SharedDataTable
          headers={headers}
          rows={rows}
          paginated={false}
          loading={isLoading}
          size="md"
          renderCell={(cell, row) => {
            const lib = libraryMap.get(row.id);
            if (!lib) { return undefined; }
            if (cell.info.header === 'name' && lib.library_id) {
              return (
                <Link
                  to={generateRoute.documentLibrary(lib.library_id, projectId)}
                  className={styles.libraryLink}
                >
                  {lib.name ?? lib.library_id}
                </Link>
              );
            }
            if (cell.info.header === 'description' && !lib.description) {
              return <span className={styles.mutedText}>{intl.formatMessage(messages.notProvided)}</span>;
            }
            return undefined;
          }}
        />
        {!isLoading && (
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
              disabled={!hasPrevious}
              onClick={() => { setPagination({ projectId, offset: Math.max(0, offset - PAGE_SIZE) }); }}
            />
            <Button
              kind="ghost"
              size="sm"
              hasIconOnly
              renderIcon={ChevronRight}
              iconDescription={intl.formatMessage(messages.nextPage)}
              disabled={!hasNext}
              onClick={() => { setPagination({ projectId, offset: offset + PAGE_SIZE }); }}
            />
          </div>
        )}
      </>
    );
  };

  return (
    <section className={styles.section} aria-labelledby="document-libraries-heading">
      <div className={styles.header}>
        <h2 id="document-libraries-heading" className={styles.heading}>
          {intl.formatMessage(messages.heading)}
        </h2>
        <Button
          kind="ghost"
          size="sm"
          hasIconOnly
          renderIcon={Renew}
          iconDescription={intl.formatMessage(messages.refreshDescription)}
          disabled={isLoading}
          onClick={handleRefresh}
        />
      </div>
      {renderContent()}
    </section>
  );
}
