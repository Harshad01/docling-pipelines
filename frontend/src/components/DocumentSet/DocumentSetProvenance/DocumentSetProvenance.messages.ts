import { defineMessages } from 'react-intl';

export const messages = defineMessages({
  heading: {
    id: 'src.components.DocumentSet.DocumentSetProvenance.heading',
    defaultMessage: 'Provenance',
  },
  unavailable: {
    id: 'src.components.DocumentSet.DocumentSetProvenance.unavailable',
    defaultMessage: 'Unavailable',
  },
  noFlows: {
    id: 'src.components.DocumentSet.DocumentSetProvenance.noFlows',
    defaultMessage: 'No producing flows recorded.',
  },
  labelFlow: {
    id: 'src.components.DocumentSet.DocumentSetProvenance.labelFlow',
    defaultMessage: 'Producing flow',
  },
  labelFlowId: {
    id: 'src.components.DocumentSet.DocumentSetProvenance.labelFlowId',
    defaultMessage: 'Flow ID',
  },
  labelJobId: {
    id: 'src.components.DocumentSet.DocumentSetProvenance.labelJobId',
    defaultMessage: 'Job ID',
  },
  labelRunId: {
    id: 'src.components.DocumentSet.DocumentSetProvenance.labelRunId',
    defaultMessage: 'Run ID',
  },
  labelExecutedAt: {
    id: 'src.components.DocumentSet.DocumentSetProvenance.labelExecutedAt',
    defaultMessage: 'Executed at',
  },
  labelDuration: {
    id: 'src.components.DocumentSet.DocumentSetProvenance.labelDuration',
    defaultMessage: 'Duration',
  },
  labelSources: {
    id: 'src.components.DocumentSet.DocumentSetProvenance.labelSources',
    defaultMessage: 'Sources',
  },
  labelOperators: {
    id: 'src.components.DocumentSet.DocumentSetProvenance.labelOperators',
    defaultMessage: 'Operators',
  },
  tagLatest: {
    id: 'src.components.DocumentSet.DocumentSetProvenance.tagLatest',
    defaultMessage: 'Latest',
  },
  tagTiedLatest: {
    id: 'src.components.DocumentSet.DocumentSetProvenance.tagTiedLatest',
    defaultMessage: 'Tied latest',
  },
  tagTimeUnavailable: {
    id: 'src.components.DocumentSet.DocumentSetProvenance.tagTimeUnavailable',
    defaultMessage: 'Time unavailable',
  },
  tagFlowUnavailable: {
    id: 'src.components.DocumentSet.DocumentSetProvenance.tagFlowUnavailable',
    defaultMessage: 'Flow unavailable',
  },
  flowErrorTitle: {
    id: 'src.components.DocumentSet.DocumentSetProvenance.flowErrorTitle',
    defaultMessage: 'Unable to load producing flow',
  },
  noRuns: {
    id: 'src.components.DocumentSet.DocumentSetProvenance.noRuns',
    defaultMessage: 'No recorded runs.',
  },
  noSources: {
    id: 'src.components.DocumentSet.DocumentSetProvenance.noSources',
    defaultMessage: 'No recorded sources.',
  },
  noOperators: {
    id: 'src.components.DocumentSet.DocumentSetProvenance.noOperators',
    defaultMessage: 'No recorded operators.',
  },
  durationSeconds: {
    id: 'src.components.DocumentSet.DocumentSetProvenance.durationSeconds',
    defaultMessage: '{seconds}s',
  },
});
