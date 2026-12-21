import { defineMessages } from 'react-intl';

export const messages = defineMessages({
  heading: {
    id: 'src.components.ProjectDetail.DocumentLibrariesSection.heading',
    defaultMessage: 'Document libraries',
  },
  headerName: {
    id: 'src.components.ProjectDetail.DocumentLibrariesSection.headerName',
    defaultMessage: 'Name',
  },
  headerDescription: {
    id: 'src.components.ProjectDetail.DocumentLibrariesSection.headerDescription',
    defaultMessage: 'Description',
  },
  refreshDescription: {
    id: 'src.components.ProjectDetail.DocumentLibrariesSection.refreshDescription',
    defaultMessage: 'Refresh document libraries',
  },
  emptyTitle: {
    id: 'src.components.ProjectDetail.DocumentLibrariesSection.emptyTitle',
    defaultMessage: 'No document libraries',
  },
  emptySubtitle: {
    id: 'src.components.ProjectDetail.DocumentLibrariesSection.emptySubtitle',
    defaultMessage: 'No document libraries are assigned to this project.',
  },
  notProvided: {
    id: 'src.components.ProjectDetail.DocumentLibrariesSection.notProvided',
    defaultMessage: 'Not provided',
  },
  unauthorizedSubtitle: {
    id: 'src.components.ProjectDetail.DocumentLibrariesSection.unauthorizedSubtitle',
    defaultMessage: 'Sign in to view document libraries for this project.',
  },
  forbiddenSubtitle: {
    id: 'src.components.ProjectDetail.DocumentLibrariesSection.forbiddenSubtitle',
    defaultMessage: 'You do not have permission to view document libraries for this project.',
  },
  errorTitle: {
    id: 'src.components.ProjectDetail.DocumentLibrariesSection.errorTitle',
    defaultMessage: 'Failed to load document libraries',
  },
});
