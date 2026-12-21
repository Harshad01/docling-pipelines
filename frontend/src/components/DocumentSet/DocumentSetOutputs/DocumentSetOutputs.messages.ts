import { defineMessages } from 'react-intl';

export const messages = defineMessages({
  heading: {
    id: 'src.components.DocumentSet.DocumentSetOutputs.heading',
    defaultMessage: 'Outputs',
  },
  headerName: {
    id: 'src.components.DocumentSet.DocumentSetOutputs.headerName',
    defaultMessage: 'Derivative name',
  },
  headerConnection: {
    id: 'src.components.DocumentSet.DocumentSetOutputs.headerConnection',
    defaultMessage: 'Connection',
  },
  headerPath: {
    id: 'src.components.DocumentSet.DocumentSetOutputs.headerPath',
    defaultMessage: 'Path',
  },
  headerKind: {
    id: 'src.components.DocumentSet.DocumentSetOutputs.headerKind',
    defaultMessage: 'Kind',
  },
  headerAvailability: {
    id: 'src.components.DocumentSet.DocumentSetOutputs.headerAvailability',
    defaultMessage: 'Availability',
  },
  kindVector: {
    id: 'src.components.DocumentSet.DocumentSetOutputs.kindVector',
    defaultMessage: 'Vector',
  },
  kindGraph: {
    id: 'src.components.DocumentSet.DocumentSetOutputs.kindGraph',
    defaultMessage: 'Graph',
  },
  vectorName: {
    id: 'src.components.DocumentSet.DocumentSetOutputs.vectorName',
    defaultMessage: 'Vector ({path})',
  },
  graphName: {
    id: 'src.components.DocumentSet.DocumentSetOutputs.graphName',
    defaultMessage: 'Graph ({namespace})',
  },
  unavailable: {
    id: 'src.components.DocumentSet.DocumentSetOutputs.unavailable',
    defaultMessage: 'Unavailable',
  },
  vectorAvailable: {
    id: 'src.components.DocumentSet.DocumentSetOutputs.vectorAvailable',
    defaultMessage: 'Recorded',
  },
  graphPersistent: {
    id: 'src.components.DocumentSet.DocumentSetOutputs.graphPersistent',
    defaultMessage: 'Recorded persistent',
  },
  graphNotRetrievable: {
    id: 'src.components.DocumentSet.DocumentSetOutputs.graphNotRetrievable',
    defaultMessage: 'Unavailable — not recorded as a persistent retrievable sink',
  },
  queryUnavailableTitle: {
    id: 'src.components.DocumentSet.DocumentSetOutputs.queryUnavailableTitle',
    defaultMessage: 'Graph output currently unavailable',
  },
  queryUnavailableSubtitle: {
    id: 'src.components.DocumentSet.DocumentSetOutputs.queryUnavailableSubtitle',
    defaultMessage: 'A query reported this graph store as unavailable. Recorded metadata is unchanged.',
  },
  conflictTitle: {
    id: 'src.components.DocumentSet.DocumentSetOutputs.conflictTitle',
    defaultMessage: 'Derivative conflict ({provider})',
  },
  conflictSubtitle: {
    id: 'src.components.DocumentSet.DocumentSetOutputs.conflictSubtitle',
    defaultMessage: 'Conflict kind: {kind}. Multiple targets may apply; all returned rows are shown.',
  },
  empty: {
    id: 'src.components.DocumentSet.DocumentSetOutputs.empty',
    defaultMessage: 'No derivative outputs recorded.',
  },
  errorTitle: {
    id: 'src.components.DocumentSet.DocumentSetOutputs.errorTitle',
    defaultMessage: 'Failed to load outputs',
  },
  unauthorizedTitle: {
    id: 'src.components.DocumentSet.DocumentSetOutputs.unauthorizedTitle',
    defaultMessage: 'Sign in required',
  },
  forbiddenTitle: {
    id: 'src.components.DocumentSet.DocumentSetOutputs.forbiddenTitle',
    defaultMessage: 'Access denied',
  },
  retry: {
    id: 'src.components.DocumentSet.DocumentSetOutputs.retry',
    defaultMessage: 'Retry',
  },
});
