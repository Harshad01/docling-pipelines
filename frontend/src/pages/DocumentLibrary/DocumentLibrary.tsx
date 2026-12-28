import type React from 'react';
import { useCallback, useEffect, useState } from 'react';
import { useIntl } from 'react-intl';
import { useParams, useSearchParams } from 'react-router-dom';
import { InlineNotification, Tab, TabList, TabPanel, TabPanels, Tabs, Tag } from '@carbon/react';
import { PageLayout } from '@/components';
import { AssetErrorPage, AssetLoadingPage, AssetNotFoundPage } from '@/components/DocumentAssets';
import { LibraryChat, LibraryOverview } from '@/components/DocumentLibrary';
import { useAppDispatch, useAppSelector, useEnsureProjectLoaded } from '@/hooks';
import { fetchLibrary, fetchLibrarySets } from '@/slices/documentAssetsSlice';
import type { LibraryMembersState } from '@/types';
import { classifyAssetError } from '@/utils/documentAssetHelpers';
import { messages } from './DocumentLibrary.messages';
import styles from './DocumentLibrary.module.scss';

const EMPTY_MEMBERS: LibraryMembersState = {
  status: 'idle',
  ids: [],
  memberMetaBySetId: {},
  stale: false,
  error: null,
  requestId: null,
};

export function DocumentLibrary(): React.JSX.Element {
  const intl = useIntl();
  const dispatch = useAppDispatch();
  const { library_id: libraryId = '' } = useParams<{ library_id: string }>();
  const [searchParams] = useSearchParams();
  const projectIdParam = searchParams.get('project_id');

  const library = useAppSelector((state) => state.documentAssets.libraries[libraryId]);
  const detailState = useAppSelector((state) => state.documentAssets.libraryDetail[libraryId]);
  const membersState = useAppSelector((state) => state.documentAssets.libraryMembers[libraryId]) ?? EMPTY_MEMBERS;
  const [selectedTabIndex, setSelectedTabIndex] = useState(0);

  const effectiveProjectId = projectIdParam ?? library?.project_id ?? null;
  const isProjectMismatch = Boolean(projectIdParam && library && library.project_id !== projectIdParam);

  const loadLibrary = useCallback(() => {
    if (!libraryId) { return undefined; }
    return dispatch(fetchLibrary({ libraryId }));
  }, [dispatch, libraryId]);

  const loadMembers = useCallback(() => {
    if (!libraryId) { return undefined; }
    return dispatch(fetchLibrarySets({ libraryId }));
  }, [dispatch, libraryId]);

  useEffect(() => {
    const request = loadLibrary();
    return () => { request?.abort(); };
  }, [loadLibrary]);

  const loadedLibraryId = library?.library_id ?? null;
  const loadedLibraryProjectId = library?.project_id ?? null;

  useEffect(() => {
    if (!loadedLibraryId) { return undefined; }
    if (projectIdParam && loadedLibraryProjectId !== projectIdParam) { return undefined; }
    const request = loadMembers();
    return () => { request?.abort(); };
  }, [loadMembers, loadedLibraryId, loadedLibraryProjectId, projectIdParam]);

  useEnsureProjectLoaded(effectiveProjectId, !isProjectMismatch);

  if (!libraryId) {
    return (
      <AssetNotFoundPage
        title={intl.formatMessage(messages.notFoundTitle)}
        subtitle={intl.formatMessage(messages.notFoundSubtitle)}
      />
    );
  }

  if (detailState?.status === 'error') {
    if (classifyAssetError(detailState.error) === 'not_found') {
      return (
        <AssetNotFoundPage
          title={intl.formatMessage(messages.notFoundTitle)}
          subtitle={intl.formatMessage(messages.notFoundSubtitle)}
        />
      );
    }
    return (
      <AssetErrorPage
        error={detailState.error}
        errorTitle={intl.formatMessage(messages.loadErrorTitle)}
        unauthorizedSubtitle={intl.formatMessage(messages.unauthorizedSubtitle)}
        forbiddenSubtitle={intl.formatMessage(messages.forbiddenSubtitle)}
        onRetry={() => { void loadLibrary(); }}
      />
    );
  }

  if (!library || !detailState || detailState.status === 'idle' || detailState.status === 'loading') {
    return <AssetLoadingPage description={intl.formatMessage(messages.loading)} />;
  }

  if (isProjectMismatch) {
    return (
      <AssetNotFoundPage
        title={intl.formatMessage(messages.notFoundTitle)}
        subtitle={intl.formatMessage(messages.notFoundSubtitle)}
      />
    );
  }

  const isUnassigned = !library.project_id;

  return (
    <PageLayout fullBleed>
      <div className={styles.page}>
        <div className={styles.headerZone}>
          <div className={styles.titleRow}>
            <h1 className={styles.title}>{library.name ?? libraryId}</h1>
            {isUnassigned && (
              <Tag type="gray" size="sm">
                {intl.formatMessage(messages.unassignedTitle)}
              </Tag>
            )}
          </div>
          {isUnassigned && (
            <InlineNotification
              kind="info"
              lowContrast
              hideCloseButton
              className={styles.notice}
              title={intl.formatMessage(messages.unassignedTitle)}
              subtitle={intl.formatMessage(messages.unassignedSubtitle)}
            />
          )}
        </div>

        <div
          className={
            selectedTabIndex === 1
              ? `${styles.contentZone} ${styles.chatContentZone}`
              : styles.contentZone
          }
        >
          <Tabs
            selectedIndex={selectedTabIndex}
            onChange={({ selectedIndex }) => { setSelectedTabIndex(selectedIndex); }}
          >
            <TabList aria-label={library.name ?? libraryId}>
              <Tab>{intl.formatMessage(messages.overviewTab)}</Tab>
              <Tab>{intl.formatMessage(messages.chatTab)}</Tab>
            </TabList>
            <TabPanels>
              <TabPanel>
                <LibraryOverview
                  library={library}
                  libraryId={libraryId}
                  membersState={membersState}
                  onRefreshMembers={() => { void loadMembers(); }}
                />
              </TabPanel>
              <TabPanel className={styles.chatTabPanel}>
                {selectedTabIndex === 1 && (
                  <LibraryChat
                    libraryId={libraryId}
                    isEmptyLibrary={membersState.status === 'loaded' && membersState.ids.length === 0}
                  />
                )}
              </TabPanel>
            </TabPanels>
          </Tabs>
        </div>
      </div>
    </PageLayout>
  );
}
