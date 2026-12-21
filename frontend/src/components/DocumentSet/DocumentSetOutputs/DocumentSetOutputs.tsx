import type React from 'react';
import { useMemo } from 'react';
import { useIntl } from 'react-intl';
import { Button, InlineNotification, Tag } from '@carbon/react';
import { Renew } from '@carbon/icons-react';
import { SharedDataTable, type SharedDataTableHeader, type SharedDataTableRow } from '@/components/common';
import type { DocumentSetDerivativesResponse, NormalizedApiError } from '@/types';
import { classifyAssetError } from '@/utils/documentAssetHelpers';
import { messages } from './DocumentSetOutputs.messages';
import styles from './DocumentSetOutputs.module.scss';

interface DocumentSetOutputsProps {
  readonly derivatives: DocumentSetDerivativesResponse | null;
  readonly loading: boolean;
  readonly error: NormalizedApiError | null;
  readonly queryUnavailable?: boolean;
  readonly onRetry: () => void;
}

function formatConnection(providerOrBackend: string, connection: string | null): string {
  return connection ? `${providerOrBackend} / ${connection}` : providerOrBackend;
}

export function DocumentSetOutputs({
  derivatives,
  loading,
  error,
  queryUnavailable = false,
  onRetry,
}: DocumentSetOutputsProps): React.JSX.Element {
  const intl = useIntl();
  const unavailable = intl.formatMessage(messages.unavailable);

  const headers: SharedDataTableHeader[] = useMemo(() => [
    { key: 'name', header: intl.formatMessage(messages.headerName) },
    { key: 'connection', header: intl.formatMessage(messages.headerConnection) },
    { key: 'path', header: intl.formatMessage(messages.headerPath) },
    { key: 'kind', header: intl.formatMessage(messages.headerKind) },
    { key: 'availability', header: intl.formatMessage(messages.headerAvailability) },
  ], [intl]);

  const rows: SharedDataTableRow[] = useMemo(() => {
    if (!derivatives) { return []; }
    const vectorRows: SharedDataTableRow[] = derivatives.vector_stores.map((store, index) => {
      const pathValue = store.path || unavailable;
      return {
        id: `vector-${index}-${store.provider}-${store.connection ?? 'default'}-${pathValue}`,
        name: intl.formatMessage(messages.vectorName, { path: pathValue }),
        connection: formatConnection(store.provider, store.connection),
        path: pathValue,
        kind: intl.formatMessage(messages.kindVector),
        availability: (
          <Tag type="blue" size="sm">
            {intl.formatMessage(messages.vectorAvailable)}
          </Tag>
        ),
      };
    });

    // Retain every returned graph row without browser-side deduplication so distinct
    // (backend, connection, namespace) targets stay visible.
    const graphRows: SharedDataTableRow[] = derivatives.graph_stores.map((store, index) => {
      const namespaceValue = store.namespace || unavailable;
      return {
        id: `graph-${index}-${store.backend}-${store.connection ?? 'default'}-${namespaceValue}`,
        name: intl.formatMessage(messages.graphName, { namespace: namespaceValue }),
        connection: formatConnection(store.backend, store.connection),
        path: namespaceValue,
        kind: intl.formatMessage(messages.kindGraph),
        availability: (
          <div className={styles.availabilityCell}>
            {store.retrievable ? (
              <Tag type="green" size="sm">
                {intl.formatMessage(messages.graphPersistent)}
              </Tag>
            ) : (
              <Tag type="gray" size="sm">
                {intl.formatMessage(messages.graphNotRetrievable)}
              </Tag>
            )}
          </div>
        ),
      };
    });

    return [...vectorRows, ...graphRows];
  }, [derivatives, intl, unavailable]);

  const renderContent = (): React.JSX.Element => {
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

    if (!loading && rows.length === 0) {
      return <p className={styles.muted}>{intl.formatMessage(messages.empty)}</p>;
    }

    return (
      <>
        {derivatives?.conflicts.map((conflict, index) => (
          <InlineNotification
            key={`${conflict.provider}-${conflict.kind}-${index}`}
            kind="warning"
            lowContrast
            hideCloseButton
            className={styles.notice}
            title={intl.formatMessage(messages.conflictTitle, { provider: conflict.provider })}
            subtitle={intl.formatMessage(messages.conflictSubtitle, { kind: conflict.kind })}
          />
        ))}
        {queryUnavailable && (
          <InlineNotification
            kind="warning"
            lowContrast
            hideCloseButton
            className={styles.notice}
            title={intl.formatMessage(messages.queryUnavailableTitle)}
            subtitle={intl.formatMessage(messages.queryUnavailableSubtitle)}
          />
        )}
        <SharedDataTable
          headers={headers}
          rows={rows}
          paginated={false}
          loading={loading}
          size="md"
        />
      </>
    );
  };

  return (
    <section className={styles.section} aria-labelledby="document-set-outputs-heading">
      <h2 id="document-set-outputs-heading" className={styles.heading}>
        {intl.formatMessage(messages.heading)}
      </h2>
      {renderContent()}
    </section>
  );
}
