import type React from 'react';
import { useIntl } from 'react-intl';
import { Button, InlineLoading, InlineNotification, Tag } from '@carbon/react';
import { Renew } from '@carbon/icons-react';
import type { DataCardResponse, NormalizedApiError } from '@/types';
import { classifyAssetError } from '@/utils/documentAssetHelpers';
import { messages } from './DocumentSetDataCard.messages';
import styles from './DocumentSetDataCard.module.scss';

interface DocumentSetDataCardProps {
  readonly card: DataCardResponse | null;
  readonly loading: boolean;
  readonly absent: boolean;
  readonly error: NormalizedApiError | null;
  readonly onRetry: () => void;
}

export function DocumentSetDataCard({
  card,
  loading,
  absent,
  error,
  onRetry,
}: DocumentSetDataCardProps): React.JSX.Element {
  const intl = useIntl();
  const notProvided = intl.formatMessage(messages.notProvided);

  const renderBody = (): React.JSX.Element => {
    if (loading) {
      return <InlineLoading description={intl.formatMessage(messages.loading)} />;
    }

    if (error) {
      const kind = classifyAssetError(error);
      const title = kind === 'unauthorized'
        ? intl.formatMessage(messages.unauthorizedTitle)
        : kind === 'forbidden'
          ? intl.formatMessage(messages.forbiddenTitle)
          : intl.formatMessage(messages.errorTitle);
      return (
        <div>
          <InlineNotification
            kind="error"
            lowContrast
            hideCloseButton
            className={styles.notice}
            title={title}
            subtitle={error.message}
          />
          {kind === 'error' && (
            <Button kind="tertiary" size="sm" renderIcon={Renew} onClick={onRetry}>
              {intl.formatMessage(messages.retry)}
            </Button>
          )}
        </div>
      );
    }

    if (absent || !card) {
      return (
        <InlineNotification
          kind="info"
          lowContrast
          hideCloseButton
          title={intl.formatMessage(messages.absentTitle)}
          subtitle={intl.formatMessage(messages.absentSubtitle)}
        />
      );
    }

    const curatorText = card.curator?.id
      ? card.curator.type
        ? `${card.curator.id} (${card.curator.type})`
        : card.curator.id
      : null;

    const renderAcl = (): React.JSX.Element => {
      if (card.propagate_source_acls === true) {
        return <Tag type="green" size="sm">{intl.formatMessage(messages.aclPropagated)}</Tag>;
      }
      if (card.propagate_source_acls === false) {
        return <Tag type="gray" size="sm">{intl.formatMessage(messages.aclNotPropagated)}</Tag>;
      }
      return (
        <div>
          <Tag type="warm-gray" size="sm">{intl.formatMessage(messages.aclUnknown)}</Tag>
          <p className={styles.aclHint}>{intl.formatMessage(messages.aclUnknownHint)}</p>
        </div>
      );
    };

    return (
      <dl className={styles.grid}>
        <div className={styles.item}>
          <dt className={styles.term}>{intl.formatMessage(messages.labelCurator)}</dt>
          <dd className={styles.value}>
            {curatorText ?? <span className={styles.muted}>{notProvided}</span>}
          </dd>
        </div>
        <div className={styles.item}>
          <dt className={styles.term}>{intl.formatMessage(messages.labelPurpose)}</dt>
          <dd className={styles.value}>
            {card.purpose ?? <span className={styles.muted}>{notProvided}</span>}
          </dd>
        </div>
        <div className={styles.item}>
          <dt className={styles.term}>{intl.formatMessage(messages.labelSummary)}</dt>
          <dd className={styles.value}>
            {card.summary ?? <span className={styles.muted}>{notProvided}</span>}
          </dd>
        </div>
        <div className={styles.item}>
          <dt className={styles.term}>{intl.formatMessage(messages.labelLanguage)}</dt>
          <dd className={styles.value}>
            {card.language ?? <span className={styles.muted}>{notProvided}</span>}
          </dd>
        </div>
        <div className={styles.item}>
          <dt className={styles.term}>{intl.formatMessage(messages.labelCriteria)}</dt>
          <dd className={styles.value}>
            {card.collection_criteria ?? <span className={styles.muted}>{notProvided}</span>}
          </dd>
        </div>
        <div className={styles.item}>
          <dt className={styles.term}>{intl.formatMessage(messages.labelAcl)}</dt>
          <dd className={styles.value}>{renderAcl()}</dd>
        </div>
      </dl>
    );
  };

  return (
    <section className={styles.section} aria-labelledby="document-set-data-card-heading">
      <h2 id="document-set-data-card-heading" className={styles.heading}>
        {intl.formatMessage(messages.heading)}
      </h2>
      {renderBody()}
    </section>
  );
}
