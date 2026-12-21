import type React from 'react';
import { useIntl } from 'react-intl';
import { Link } from 'react-router-dom';
import { Tag } from '@carbon/react';
import { DefinitionItem } from '@/components/DocumentAssets';
import { generateRoute } from '@/config';
import type { DataCardRun, DataCardSource } from '@/types';
import type { RunTimingState, SelectedProvenanceRun } from '@/utils/documentAssetHelpers';
import { messages } from './DocumentSetProvenance.messages';
import styles from './DocumentSetProvenance.module.scss';

function collectSources(operators: DataCardRun['operators']): DataCardSource[] {
  return operators.flatMap((op) => op.sources);
}

function TimingTag({ timingState }: { readonly timingState: RunTimingState }): React.JSX.Element | null {
  const intl = useIntl();
  if (timingState === 'latest') {
    return <Tag type="blue" size="sm">{intl.formatMessage(messages.tagLatest)}</Tag>;
  }
  if (timingState === 'tied_latest') {
    return <Tag type="purple" size="sm">{intl.formatMessage(messages.tagTiedLatest)}</Tag>;
  }
  if (timingState === 'time_unavailable') {
    return <Tag type="warm-gray" size="sm">{intl.formatMessage(messages.tagTimeUnavailable)}</Tag>;
  }
  return null;
}

interface ProvenanceRunCardProps {
  readonly flowId: string | null;
  readonly liveProjectId: string | null;
  readonly canLink: boolean;
  readonly timingState: RunTimingState;
  readonly selected: SelectedProvenanceRun;
}

export function ProvenanceRunCard({
  flowId,
  liveProjectId,
  canLink,
  timingState,
  selected,
}: ProvenanceRunCardProps): React.JSX.Element {
  const intl = useIntl();
  const unavailable = intl.formatMessage(messages.unavailable);
  const { jobId, run } = selected;
  const sources = collectSources(run.operators);

  const runIdValue = canLink && flowId && liveProjectId && run.id ? (
    <Link to={generateRoute.runDetails(flowId, run.id, liveProjectId)} className={styles.link}>
      {run.id}
    </Link>
  ) : (
    run.id ?? unavailable
  );

  const durationValue = run.duration !== null
    ? intl.formatMessage(messages.durationSeconds, { seconds: run.duration })
    : unavailable;

  return (
    <div className={styles.runCard}>
      <div className={styles.runHeader}>
        <TimingTag timingState={timingState} />
      </div>
      <dl className={styles.metaRow}>
        <DefinitionItem
          term={intl.formatMessage(messages.labelJobId)}
          className={styles.metaItem}
          termClassName={styles.term}
          valueClassName={styles.value}
        >
          {jobId ?? unavailable}
        </DefinitionItem>
        <DefinitionItem
          term={intl.formatMessage(messages.labelRunId)}
          className={styles.metaItem}
          termClassName={styles.term}
          valueClassName={styles.value}
        >
          {runIdValue}
        </DefinitionItem>
        <DefinitionItem
          term={intl.formatMessage(messages.labelExecutedAt)}
          className={styles.metaItem}
          termClassName={styles.term}
          valueClassName={styles.value}
        >
          {run.executed_at ?? unavailable}
        </DefinitionItem>
        <DefinitionItem
          term={intl.formatMessage(messages.labelDuration)}
          className={styles.metaItem}
          termClassName={styles.term}
          valueClassName={styles.value}
        >
          {durationValue}
        </DefinitionItem>
      </dl>

      <h4 className={styles.subHeading}>{intl.formatMessage(messages.labelSources)}</h4>
      {sources.length === 0 ? (
        <p className={styles.muted}>{intl.formatMessage(messages.noSources)}</p>
      ) : (
        <ul className={styles.plainList} aria-label={intl.formatMessage(messages.labelSources)}>
          {sources.map((src, srcIndex) => (
            <li key={`${src.input ?? 'src'}-${src.name ?? srcIndex}`} className={styles.listItem}>
              {src.input ?? unavailable}
              {' / '}
              {src.name ?? unavailable}
              {src.paths.length > 0 ? ` — ${src.paths.join(', ')}` : ''}
            </li>
          ))}
        </ul>
      )}

      <h4 className={styles.subHeading}>{intl.formatMessage(messages.labelOperators)}</h4>
      {run.operators.length === 0 ? (
        <p className={styles.muted}>{intl.formatMessage(messages.noOperators)}</p>
      ) : (
        <ol className={styles.plainList} aria-label={intl.formatMessage(messages.labelOperators)}>
          {run.operators.map((op, opIndex) => (
            <li key={op.node_id ?? `${op.type ?? 'op'}-${opIndex}`} className={styles.listItem}>
              {op.name ?? unavailable}
              {' ('}
              {op.type ?? unavailable}
              )
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
