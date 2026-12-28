import type React from 'react';
import { useIntl } from 'react-intl';
import { InlineLoading, InlineNotification, Tag } from '@carbon/react';
import { AssetErrorNotice, DefinitionItem } from '@/components/DocumentAssets';
import type { DataCardCurator, DataCardResponse, NormalizedApiError } from '@/types';
import { messages } from './DocumentSetDataCard.messages';
import styles from './DocumentSetDataCard.module.scss';

interface DocumentSetDataCardProps {
  readonly card: DataCardResponse | null;
  readonly loading: boolean;
  readonly absent: boolean;
  readonly error: NormalizedApiError | null;
  readonly onRetry: () => void;
}

function formatCurator(curator: DataCardCurator | null): string | null {
  if (!curator?.id) { return null; }
  return curator.type ? `${curator.id} (${curator.type})` : curator.id;
}

function AclValue({ propagated }: { readonly propagated: boolean | null }): React.JSX.Element {
  const intl = useIntl();
  if (propagated === true) {
    return <Tag type="green" size="sm">{intl.formatMessage(messages.aclPropagated)}</Tag>;
  }
  if (propagated === false) {
    return <Tag type="gray" size="sm">{intl.formatMessage(messages.aclNotPropagated)}</Tag>;
  }
  return (
    <div>
      <Tag type="warm-gray" size="sm">{intl.formatMessage(messages.aclUnknown)}</Tag>
      <p className={styles.aclHint}>{intl.formatMessage(messages.aclUnknownHint)}</p>
    </div>
  );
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

  const renderFieldValue = (value: string | null): React.JSX.Element | string => (
    value ?? <span className={styles.muted}>{notProvided}</span>
  );

  const renderBody = (): React.JSX.Element => {
    if (loading) {
      return <InlineLoading description={intl.formatMessage(messages.loading)} />;
    }

    if (error) {
      return (
        <AssetErrorNotice
          error={error}
          errorTitle={intl.formatMessage(messages.errorTitle)}
          onRetry={onRetry}
          className={styles.notice}
        />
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

    const curatorText = formatCurator(card.curator);

    const itemProps = {
      className: styles.item,
      termClassName: styles.term,
      valueClassName: styles.value,
    };

    return (
      <dl className={styles.grid}>
        <DefinitionItem
          term={intl.formatMessage(messages.labelCurator)}
          className={itemProps.className}
          termClassName={itemProps.termClassName}
          valueClassName={itemProps.valueClassName}
        >
          {renderFieldValue(curatorText)}
        </DefinitionItem>
        <DefinitionItem
          term={intl.formatMessage(messages.labelPurpose)}
          className={itemProps.className}
          termClassName={itemProps.termClassName}
          valueClassName={itemProps.valueClassName}
        >
          {renderFieldValue(card.purpose)}
        </DefinitionItem>
        <DefinitionItem
          term={intl.formatMessage(messages.labelSummary)}
          className={itemProps.className}
          termClassName={itemProps.termClassName}
          valueClassName={itemProps.valueClassName}
        >
          {renderFieldValue(card.summary)}
        </DefinitionItem>
        <DefinitionItem
          term={intl.formatMessage(messages.labelLanguage)}
          className={itemProps.className}
          termClassName={itemProps.termClassName}
          valueClassName={itemProps.valueClassName}
        >
          {renderFieldValue(card.language)}
        </DefinitionItem>
        <DefinitionItem
          term={intl.formatMessage(messages.labelCriteria)}
          className={itemProps.className}
          termClassName={itemProps.termClassName}
          valueClassName={itemProps.valueClassName}
        >
          {renderFieldValue(card.collection_criteria)}
        </DefinitionItem>
        <DefinitionItem
          term={intl.formatMessage(messages.labelAcl)}
          className={itemProps.className}
          termClassName={itemProps.termClassName}
          valueClassName={itemProps.valueClassName}
        >
          <AclValue propagated={card.propagate_source_acls} />
        </DefinitionItem>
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
