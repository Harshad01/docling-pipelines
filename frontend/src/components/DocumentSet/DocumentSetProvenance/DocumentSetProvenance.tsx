import type React from 'react';
import { useIntl } from 'react-intl';
import { Link } from 'react-router-dom';
import { Tag } from '@carbon/react';
import { AssetErrorNotice, DefinitionItem } from '@/components/DocumentAssets';
import { generateRoute } from '@/config';
import type { DataCardFlow, DataCardResponse } from '@/types';
import { selectLatestRunsForFlow, type FlowResolution } from '@/utils/documentAssetHelpers';
import { ProvenanceRunCard } from './ProvenanceRunCard';
import { messages } from './DocumentSetProvenance.messages';
import styles from './DocumentSetProvenance.module.scss';

interface DocumentSetProvenanceProps {
  readonly card: DataCardResponse | null;
  readonly flowResolutions: Record<string, FlowResolution>;
  readonly onRetryFlow?: () => void;
}

interface FlowCardProps {
  readonly flow: DataCardFlow;
  readonly resolution: FlowResolution | undefined;
  readonly onRetryFlow?: () => void;
}

function FlowCard({ flow, resolution, onRetryFlow }: FlowCardProps): React.JSX.Element {
  const intl = useIntl();
  const unavailable = intl.formatMessage(messages.unavailable);
  const flowId = flow.details.id;
  const flowLabel = flow.details.name ?? flowId ?? unavailable;
  const liveProjectId = resolution?.status === 'found' ? resolution.projectId : null;
  const canLink = Boolean(flowId && liveProjectId);
  const isLookupError = resolution?.status === 'error';
  const selection = selectLatestRunsForFlow(flow);

  const headingContent = canLink && flowId && liveProjectId ? (
    <Link to={generateRoute.flowDetail(flowId, liveProjectId)} className={styles.link}>
      {flowLabel}
    </Link>
  ) : flowLabel;

  return (
    <article className={styles.flowCard}>
      <div className={styles.flowHeader}>
        <h3 className={styles.flowTitle}>{headingContent}</h3>
        {!canLink && !isLookupError && (
          <Tag type="gray" size="sm">{intl.formatMessage(messages.tagFlowUnavailable)}</Tag>
        )}
      </div>

      {isLookupError && (
        <AssetErrorNotice
          error={resolution.error}
          errorTitle={intl.formatMessage(messages.flowErrorTitle)}
          onRetry={onRetryFlow}
        />
      )}

      <dl className={styles.metaRow}>
        <DefinitionItem
          term={intl.formatMessage(messages.labelFlowId)}
          className={styles.metaItem}
          termClassName={styles.term}
          valueClassName={styles.value}
        >
          {flowId ?? unavailable}
        </DefinitionItem>
      </dl>

      {selection.runs.length === 0 ? (
        <p className={styles.muted}>{intl.formatMessage(messages.noRuns)}</p>
      ) : (
        <div className={styles.runList}>
          {selection.runs.map((selected, runIndex) => (
            <ProvenanceRunCard
              key={`${selected.jobId ?? 'job'}:${selected.run.id ?? runIndex}`}
              flowId={flowId}
              liveProjectId={liveProjectId}
              canLink={canLink}
              timingState={selection.timingState}
              selected={selected}
            />
          ))}
        </div>
      )}
    </article>
  );
}

export function DocumentSetProvenance({
  card,
  flowResolutions,
  onRetryFlow,
}: DocumentSetProvenanceProps): React.JSX.Element {
  const intl = useIntl();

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
          return (
            <FlowCard
              key={flowId ?? `flow-${flowIndex}`}
              flow={flow}
              resolution={flowId ? flowResolutions[flowId] : undefined}
              onRetryFlow={onRetryFlow}
            />
          );
        })}
      </div>
    </section>
  );
}
