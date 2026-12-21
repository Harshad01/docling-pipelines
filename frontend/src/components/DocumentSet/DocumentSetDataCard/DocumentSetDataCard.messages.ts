import { defineMessages } from 'react-intl';

export const messages = defineMessages({
  heading: {
    id: 'src.components.DocumentSet.DocumentSetDataCard.heading',
    defaultMessage: 'Data card',
  },
  labelCurator: {
    id: 'src.components.DocumentSet.DocumentSetDataCard.labelCurator',
    defaultMessage: 'Curator',
  },
  labelPurpose: {
    id: 'src.components.DocumentSet.DocumentSetDataCard.labelPurpose',
    defaultMessage: 'Purpose',
  },
  labelSummary: {
    id: 'src.components.DocumentSet.DocumentSetDataCard.labelSummary',
    defaultMessage: 'Summary',
  },
  labelLanguage: {
    id: 'src.components.DocumentSet.DocumentSetDataCard.labelLanguage',
    defaultMessage: 'Language',
  },
  labelCriteria: {
    id: 'src.components.DocumentSet.DocumentSetDataCard.labelCriteria',
    defaultMessage: 'Collection criteria',
  },
  labelAcl: {
    id: 'src.components.DocumentSet.DocumentSetDataCard.labelAcl',
    defaultMessage: 'Access control',
  },
  notProvided: {
    id: 'src.components.DocumentSet.DocumentSetDataCard.notProvided',
    defaultMessage: 'Not provided',
  },
  aclPropagated: {
    id: 'src.components.DocumentSet.DocumentSetDataCard.aclPropagated',
    defaultMessage: 'Source ACLs propagated',
  },
  aclNotPropagated: {
    id: 'src.components.DocumentSet.DocumentSetDataCard.aclNotPropagated',
    defaultMessage: 'Source ACLs not propagated',
  },
  aclUnknown: {
    id: 'src.components.DocumentSet.DocumentSetDataCard.aclUnknown',
    defaultMessage: 'Unknown',
  },
  aclUnknownHint: {
    id: 'src.components.DocumentSet.DocumentSetDataCard.aclUnknownHint',
    defaultMessage: 'Retrieval may be restricted because source ACL propagation is unknown.',
  },
  absentTitle: {
    id: 'src.components.DocumentSet.DocumentSetDataCard.absentTitle',
    defaultMessage: 'Data card unavailable',
  },
  absentSubtitle: {
    id: 'src.components.DocumentSet.DocumentSetDataCard.absentSubtitle',
    defaultMessage: 'No data card has been recorded for this document set.',
  },
  errorTitle: {
    id: 'src.components.DocumentSet.DocumentSetDataCard.errorTitle',
    defaultMessage: 'Failed to load data card',
  },
  unauthorizedTitle: {
    id: 'src.components.DocumentSet.DocumentSetDataCard.unauthorizedTitle',
    defaultMessage: 'Sign in required',
  },
  forbiddenTitle: {
    id: 'src.components.DocumentSet.DocumentSetDataCard.forbiddenTitle',
    defaultMessage: 'Access denied',
  },
  retry: {
    id: 'src.components.DocumentSet.DocumentSetDataCard.retry',
    defaultMessage: 'Retry',
  },
  loading: {
    id: 'src.components.DocumentSet.DocumentSetDataCard.loading',
    defaultMessage: 'Loading data card...',
  },
});
