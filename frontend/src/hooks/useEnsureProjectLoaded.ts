import { useEffect } from 'react';
import { getProject } from '@/services/api';
import * as projectMapper from '@/services/api/mappers/project-mapper';
import { setProject } from '@/slices/projectsSlice';
import { makeSelectProject } from '@/selectors';
import { log4js, logUtil } from '@/utils/logger';
import { useAppDispatch } from './useAppDispatch';
import { useAppSelector } from './useAppSelector';

const logger = log4js.getLogger('hooks.useEnsureProjectLoaded');

/**
 * Populates the project slice entry used by page breadcrumbs when navigating
 * straight to a project-scoped document asset route.
 */
export function useEnsureProjectLoaded(projectId: string | null, enabled = true): void {
  const dispatch = useAppDispatch();
  const project = useAppSelector(makeSelectProject(projectId));

  useEffect(() => {
    if (!enabled || !projectId || project) { return; }
    let cancelled = false;
    void getProject(projectId)
      .then((res) => {
        if (cancelled) { return; }
        const domain = projectMapper.fromResponse(res.data);
        dispatch(setProject({ projectId: domain.id, project: domain }));
      })
      .catch((error: unknown) => {
        if (cancelled) { return; }
        // Breadcrumb falls back to hiding the project crumb when metadata fails to load.
        logUtil.warn({
          logger,
          message: `Failed to load project metadata for breadcrumb: ${projectId}`,
          data: error,
        });
      });
    return () => { cancelled = true; };
  }, [dispatch, enabled, project, projectId]);
}
