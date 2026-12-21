import React, { useCallback, useEffect } from 'react';
import { useIntl } from 'react-intl';
import { useParams, useSearchParams } from 'react-router-dom';
import {
  InlineLoading,
  InlineNotification,
  Tab,
  TabList,
  TabPanel,
  TabPanels,
  Tabs,
  Tag,
} from '@carbon/react';
import { Renew } from '@carbon/icons-react';
import { ErrorEmptyState, NotFoundEmptyState } from '@carbon/ibm-products';
import { PageLayout } from '@/components';
import { useAppDispatch, useAppSelector, useTheme } from '@/hooks';
import { makeSelectProject } from '@/selectors';
import { getProject } from '@/services/api';
import * as projectMapper from '@/services/api/mappers/project-mapper';
import { fetchLibrary } from '@/slices/documentAssetsSlice';
import { setProject } from '@/slices/projectsSlice';
import { classifyAssetError } from '@/utils/documentAssetHelpers';
import { messages } from './DocumentLibrary.messages';
import styles from './DocumentLibrary.module.scss';

export function DocumentLibrary(): React.JSX.Element {
  const intl = useIntl();
  const { isDarkMode } = useTheme();
  const dispatch = useAppDispatch();
  const { library_id: libraryId = '' } = useParams<{ library_id: string }>();
  const [searchParams] = useSearchParams();
  const projectIdParam = searchParams.get('project_id');

  const library = useAppSelector((state) => state.documentAssets.libraries[libraryId]);
  const detailState = useAppSelector((state) => state.documentAssets.libraryDetail[libraryId]);

  const effectiveProjectId = projectIdParam ?? library?.project_id ?? null;
  const project = useAppSelector(makeSelectProject(effectiveProjectId));

  const loadLibrary = useCallback(() => {
    if (!libraryId) { return undefined; }
    return dispatch(fetchLibrary({ libraryId }));
  }, [dispatch, libraryId]);

  useEffect(() => {
    const request = loadLibrary();
    return () => { request?.abort(); };
  }, [loadLibrary]);

  useEffect(() => {
    if (!effectiveProjectId || project) { return; }
    if (projectIdParam && library && library.project_id !== projectIdParam) { return; }
    let cancelled = false;
    void getProject(effectiveProjectId)
      .then((res) => {
        if (cancelled) { return; }
        const domain = projectMapper.fromResponse(res.data);
        dispatch(setProject({ projectId: domain.id, project: domain }));
      })
      .catch(() => {
        // Breadcrumb falls back gracefully if project metadata cannot be loaded.
      });
    return () => { cancelled = true; };
  }, [dispatch, effectiveProjectId, library, project, projectIdParam]);

  if (!libraryId) {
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

  if (detailState?.status === 'error') {
    const kind = classifyAssetError(detailState.error);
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
        : detailState.error?.message;

    return (
      <PageLayout fullBleed>
        <div className={styles.centeredState}>
          <ErrorEmptyState
            illustrationTheme={isDarkMode ? 'dark' : 'light'}
            title={title}
            subtitle={subtitle}
            action={kind === 'error' ? {
              text: intl.formatMessage(messages.retry),
              onClick: () => { void loadLibrary(); },
              renderIcon: Renew,
              kind: 'tertiary',
            } : undefined}
          />
        </div>
      </PageLayout>
    );
  }

  if (!library || detailState?.status === 'loading' || !detailState || detailState.status === 'idle') {
    return (
      <PageLayout fullBleed>
        <div className={styles.centeredState}>
          <InlineLoading description={intl.formatMessage(messages.loading)} />
        </div>
      </PageLayout>
    );
  }

  if (projectIdParam && library.project_id !== projectIdParam) {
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

        <div className={styles.contentZone}>
          <Tabs defaultSelectedIndex={0}>
            <TabList aria-label={library.name ?? libraryId}>
              <Tab>{intl.formatMessage(messages.overviewTab)}</Tab>
              <Tab>{intl.formatMessage(messages.chatTab)}</Tab>
            </TabList>
            <TabPanels>
              <TabPanel />
              <TabPanel>
                <p className={styles.placeholderText}>
                  {intl.formatMessage(messages.chatPlaceholder)}
                </p>
              </TabPanel>
            </TabPanels>
          </Tabs>
        </div>
      </div>
    </PageLayout>
  );
}
