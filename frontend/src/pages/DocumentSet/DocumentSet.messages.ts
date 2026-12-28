import { defineMessages } from 'react-intl';

export const messages = defineMessages({
  loading: {
    id: 'src.pages.DocumentSet.loading',
    defaultMessage: 'Loading document set...',
  },
  notFoundTitle: {
    id: 'src.pages.DocumentSet.notFoundTitle',
    defaultMessage: 'Document set not found',
  },
  notFoundSubtitle: {
    id: 'src.pages.DocumentSet.notFoundSubtitle',
    defaultMessage: 'The requested document set could not be found.',
  },
  notFoundInProjectSubtitle: {
    id: 'src.pages.DocumentSet.notFoundInProjectSubtitle',
    defaultMessage: 'This document set is not associated with this project.',
  },
  unauthorizedSubtitle: {
    id: 'src.pages.DocumentSet.unauthorizedSubtitle',
    defaultMessage: 'Sign in to view this document set.',
  },
  forbiddenSubtitle: {
    id: 'src.pages.DocumentSet.forbiddenSubtitle',
    defaultMessage: 'You do not have permission to view this document set.',
  },
  loadErrorTitle: {
    id: 'src.pages.DocumentSet.loadErrorTitle',
    defaultMessage: 'Failed to load document set',
  },
  associationErrorTitle: {
    id: 'src.pages.DocumentSet.associationErrorTitle',
    defaultMessage: 'Unable to verify project association',
  },
  unassignedLabel: {
    id: 'src.pages.DocumentSet.unassignedLabel',
    defaultMessage: 'Unassigned',
  },
  unassignedSubtitle: {
    id: 'src.pages.DocumentSet.unassignedSubtitle',
    defaultMessage: 'No live producing project could be resolved for this document set.',
  },
});
