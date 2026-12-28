import { defineMessages } from 'react-intl';

export const messages = defineMessages({
  loading: {
    id: 'src.pages.DocumentLibrary.loading',
    defaultMessage: 'Loading document library...',
  },
  notFoundTitle: {
    id: 'src.pages.DocumentLibrary.notFoundTitle',
    defaultMessage: 'Document library not found',
  },
  notFoundSubtitle: {
    id: 'src.pages.DocumentLibrary.notFoundSubtitle',
    defaultMessage: 'The requested document library does not exist in this project.',
  },
  unauthorizedSubtitle: {
    id: 'src.pages.DocumentLibrary.unauthorizedSubtitle',
    defaultMessage: 'Sign in to view this document library.',
  },
  forbiddenSubtitle: {
    id: 'src.pages.DocumentLibrary.forbiddenSubtitle',
    defaultMessage: 'You do not have permission to view this document library.',
  },
  loadErrorTitle: {
    id: 'src.pages.DocumentLibrary.loadErrorTitle',
    defaultMessage: 'Failed to load document library',
  },
  unassignedTitle: {
    id: 'src.pages.DocumentLibrary.unassignedTitle',
    defaultMessage: 'Unassigned document library',
  },
  unassignedSubtitle: {
    id: 'src.pages.DocumentLibrary.unassignedSubtitle',
    defaultMessage: 'This library is not assigned to a project.',
  },
  overviewTab: {
    id: 'src.pages.DocumentLibrary.overviewTab',
    defaultMessage: 'Overview',
  },
  chatTab: {
    id: 'src.pages.DocumentLibrary.chatTab',
    defaultMessage: 'Chat',
  },
});
