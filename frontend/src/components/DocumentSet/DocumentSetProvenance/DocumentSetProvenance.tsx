import type React from 'react';
import { useIntl } from 'react-intl';
import { Link } from 'react-router-dom';
import { Tag } from '@carbon/react';
import { generateRoute } from '@/config';
import type { DataCardFlow, DataCardResponse, DataCardSource, NormalizedApiError } from '@/types';
import { selectLatestRunsForFlow, type RunTimingState } from '@/utils/documentAssetHelpers';
import { messages } from './DocumentSetProvenance.messages';
import styles from './DocumentSetProvenance.module.scss';

export type ProducerFlowResolution =
  | { status: 'found'; projectId: string | null }
  | { status: 'missing' }
  | { status: 'error'; error: NormalizedApiError };

interface DocumentSetProvenanceProps {
  readonly card: DataCardResponse | null;
  readonly flowResolutions: Record<string, ProducerFlowResolution>;
}

function collectSources(operators: DataCardFlow['details']['jobs'][number]['runs'][number]['operators']): DataCardSource[] {
  return operators.flatMap((op) => op.sources);
}

export function DocumentSetProvenance({
  card,
  flowResolutions,
}: DocumentSetProvenanceProps): React.JSX.Element {
  const intl = useIntl();
  const unavailable = intl.formatMessage(messages.unavailable);

  const renderTimingTag = (timingState: RunTimingState): React.JSX.Element | null => {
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
  };

  if (!card || card.flows.length === 0) {
    return (
      <section className={styles.section} aria-labelledby="document-set-provenance-heading">
        <h2 id="document-set-provenance-heading" className={styles.heading}>
          {intl.formatMessage(messages.heading)}
        </h2>
        <p className={styles.muted}>{intl.formatMessage(messages.noFlows)}</p>
      </section>
    );
  }

  return (
    <section className={styles.section} aria-labelledby="document-set-provenance-heading">
      <h2 id="document-set-provenance-heading" className={styles.heading}>
        {intl.formatMessage(messages.heading)}
      </h2>
      <div className={styles.flowList}>
        {card.flows.map((flow, flowIndex) => {
          const flowId = flow.details.id;
          const flowLabel = flow.details.name ?? flowId ?? unavailable;
          const resolution = flowId ? flowResolutions[flowId] : undefined;
          const liveProjectId = resolution?.status === 'found' ? resolution.projectId : null;
          const canLink = Boolean(flowId && liveProjectId);
          const selection = selectLatestRunsForFlow(flow);
          const flowKey = flowId ?? `flow-${flowIndex}`;

          return (
            <article key={flowKey} className={styles.flowCard}>
              <div className={styles.flowHeader}>
                <h3 className={styles.flowTitle}>
                  {canLink && flowId && liveProjectId ? (
                    <Link
                      to={generateRoute.flowDetail(flowId, liveProjectId)}
                      className={styles.link}
                    >
                      {flowLabel}
                    </Link>
                  ) : (
                    flowLabel
                  )}
                </h3>
                {!canLink && (
                  <Tag type="gray" size="sm">{intl.formatMessage(messages.tagFlowUnavailable)}</Tag>
                )}
              </div>

              <dl className={styles.metaRow}>
                <div className={styles.metaItem}>
                  <dt className={styles.term}>{intl.formatMessage(messages.labelFlowId)}</dt>
                  <dd className={styles.value}>{flowId ?? unavailable}</dd>
                </div>
              </dl>

              {selection.runs.length === 0 ? (
                <p className={styles.muted}>{intl.formatMessage(messages.noRuns)}</p>
              ) : (
                <div className={styles.runList}>
                  {selection.runs.map(({ jobId, run }, runIndex) => {
                    const sources = collectSources(run.operators);
                    const runKey = `${jobId ?? 'job'}:${run.id ?? runIndex}`;
                    return (
                      <div key={runKey} className={styles.runCard}>
                        <div className={styles.runHeader}>
                          {renderTimingTag(selection.timingState)}
                        </div>
                        <dl className={styles.metaRow}>
                          <div className={styles.metaItem}>
                            <dt className={styles.term}>{intl.formatMessage(messages.labelJobId)}</dt>
                            <dd className={styles.value}>{jobId ?? unavailable}</dd>
                          </div>
                          <div className={styles.metaItem}>
                            <dt className={styles.term}>{intl.formatMessage(messages.labelRunId)}</dt>
                            <dd className={styles.value}>
                              {canLink && flowId && liveProjectId && run.id ? (
                                <Link
                                  to={generateRoute.runDetails(flowId, run.id, liveProjectId)}
                                  className={styles.link}
                                >
                                  {run.id}
                                </Link>
                              ) : (
                                run.id ?? unavailable
                              )}
                            </dd>
                          </div>
                          <div className={styles.metaItem}>
                            <dt className={styles.term}>{intl.formatMessage(messages.labelExecutedAt)}</dt>
                            <dd className={styles.value}>{run.executed_at ?? unavailable}</dd>
                          </div>
                          <div className={styles.metaItem}>
                            <dt className={styles.term}>{intl.formatMessage(messages.labelDuration)}</dt>
                            <dd className={styles.value}>
                              {run.duration !== null
                                ? intl.formatMessage(messages.durationSeconds, { seconds: run.duration })
                                : unavailable}
                            </dd>
                          </div>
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
                  })}
                </div>
              )}
            </article>
          );
        })}
      </div>
    </section>
  );
}
