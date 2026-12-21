import type React from 'react';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { useIntl } from 'react-intl';
import { Link } from 'react-router-dom';
import { Button } from '@carbon/react';
import { ChevronLeft, Renew } from '@carbon/icons-react';
import { NoDataEmptyState } from '@carbon/ibm-products';
import { SharedDataTable, type SharedDataTableHeader, type SharedDataTableRow } from '@/components/common';
import {
  AssetErrorNotice,
  AssetPaginationBar,
  DOCUMENT_ASSET_PAGE_SIZE,
  documentAssetMessages,
  EMPTY_PAGED_LIST,
} from '@/components/DocumentAssets';
import { generateRoute } from '@/config';
import { useAppDispatch, useAppSelector, useTheme } from '@/hooks';
import { fetchProjectLibraries } from '@/slices/documentAssetsSlice';
import type { DocumentLibraryResponse } from '@/types';
import { messages } from './DocumentLibrariesSection.messages';
import styles from './DocumentLibrariesSection.module.scss';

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
    dispatch(fetchProjectLibraries({ projectId: targetProjectId, limit: DOCUMENT_ASSET_PAGE_SIZE, offset: targetOffset }))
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

  const currentPage = Math.floor(offset / DOCUMENT_ASSET_PAGE_SIZE) + 1;
  const hasPrevious = offset > 0;
  const hasNext = listState.status === 'loaded' && libraries.length === DOCUMENT_ASSET_PAGE_SIZE;

  const handleRefresh = (): void => {
    void loadLibraries(projectId, offset);
  };

  const renderContent = (): React.JSX.Element => {
    if (listState.status === 'error') {
      return (
        <AssetErrorNotice
          error={listState.error}
          errorTitle={intl.formatMessage(messages.errorTitle)}
          unauthorizedSubtitle={intl.formatMessage(messages.unauthorizedSubtitle)}
          forbiddenSubtitle={intl.formatMessage(messages.forbiddenSubtitle)}
          onRetry={handleRefresh}
          className={styles.notice}
        />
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
                onClick={() => { setPagination({ projectId, offset: Math.max(0, offset - DOCUMENT_ASSET_PAGE_SIZE) }); }}
              >
                {intl.formatMessage(documentAssetMessages.previousPage)}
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
          <AssetPaginationBar
            currentPage={currentPage}
            hasPrevious={hasPrevious}
            hasNext={hasNext}
            onPrevious={() => { setPagination({ projectId, offset: Math.max(0, offset - DOCUMENT_ASSET_PAGE_SIZE) }); }}
            onNext={() => { setPagination({ projectId, offset: offset + DOCUMENT_ASSET_PAGE_SIZE }); }}
          />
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
