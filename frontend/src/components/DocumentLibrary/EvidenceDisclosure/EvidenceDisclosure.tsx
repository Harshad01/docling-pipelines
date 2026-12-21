import type React from 'react';
import { useId } from 'react';
import { useIntl } from 'react-intl';
import { Accordion, AccordionItem } from '@carbon/react';
import type {
  GraphEvidenceEntry,
  GraphEvidenceItem,
  VectorResultResponse,
} from '@/types';
import { safeHttpUrl } from './evidenceHelpers';
import { messages } from './EvidenceDisclosure.messages';
import styles from './EvidenceDisclosure.module.scss';

interface EvidenceDisclosureProps {
  readonly results: VectorResultResponse[];
  readonly graphEvidence?: GraphEvidenceItem[];
}

function renderLocation(location: string): React.JSX.Element {
  const href = safeHttpUrl(location);
  if (!href) {
    return <span>{location}</span>;
  }
  return (
    <a href={href} target="_blank" rel="noopener noreferrer" className={styles.safeLink}>
      {location}
    </a>
  );
}

function GraphEntryCard({ entry }: { readonly entry: GraphEvidenceEntry }): React.JSX.Element {
  const intl = useIntl();
  const hasPages = Array.isArray(entry.pages) && entry.pages.length > 0;
  const pageText = hasPages
    ? entry.pages!.join(', ')
    : intl.formatMessage(messages.pageUnavailable);

  return (
    <li className={styles.entryCard}>
      <dl className={styles.metaGrid}>
        <div className={styles.metaItem}>
          <dt className={styles.metaTerm}>{intl.formatMessage(messages.labelDocumentId)}</dt>
          <dd className={styles.metaValue}>{entry.document_id}</dd>
        </div>
        <div className={styles.metaItem}>
          <dt className={styles.metaTerm}>{intl.formatMessage(messages.labelChunk)}</dt>
          <dd className={styles.metaValue}>{String(entry.chunk_sequence_number)}</dd>
        </div>
        <div className={styles.metaItem}>
          <dt className={styles.metaTerm}>{intl.formatMessage(messages.labelPages)}</dt>
          <dd className={hasPages ? styles.metaValue : `${styles.metaValue} ${styles.mutedText}`}>
            {pageText}
          </dd>
        </div>
        {entry.document_name && (
          <div className={styles.metaItem}>
            <dt className={styles.metaTerm}>{intl.formatMessage(messages.labelDocumentName)}</dt>
            <dd className={styles.metaValue}>{entry.document_name}</dd>
          </div>
        )}
        {entry.source_refs.length > 0 && (
          <div className={styles.metaItem}>
            <dt className={styles.metaTerm}>{intl.formatMessage(messages.labelSourceRefs)}</dt>
            <dd className={styles.metaValue}>{entry.source_refs.join(', ')}</dd>
          </div>
        )}
        {entry.document_location && (
          <div className={styles.metaItem}>
            <dt className={styles.metaTerm}>{intl.formatMessage(messages.labelLocation)}</dt>
            <dd className={styles.metaValue}>{renderLocation(entry.document_location)}</dd>
          </div>
        )}
        {entry.quote && (
          <div className={styles.metaItem}>
            <dt className={styles.metaTerm}>{intl.formatMessage(messages.labelQuote)}</dt>
            <dd className={styles.metaValue}>{entry.quote}</dd>
          </div>
        )}
      </dl>
    </li>
  );
}

export function EvidenceDisclosure({
  results,
  graphEvidence = [],
}: EvidenceDisclosureProps): React.JSX.Element | null {
  const intl = useIntl();
  const baseId = useId();
  const vectorHeadingId = `${baseId}-vector-heading`;
  const graphHeadingId = `${baseId}-graph-heading`;
  const vectorGroups = results.filter((group) => group.data.length > 0);
  const vectorHitCount = vectorGroups.reduce((sum, group) => sum + group.data.length, 0);
  const totalCount = vectorHitCount + graphEvidence.length;

  if (totalCount === 0) {
    return null;
  }

  return (
    <div className={styles.wrapper}>
      <Accordion align="start">
        <AccordionItem title={intl.formatMessage(messages.sourcesHeading, { count: totalCount })}>
          <div className={styles.content}>
            {vectorGroups.length > 0 && (
              <section className={styles.section} aria-labelledby={vectorHeadingId}>
                <h3 id={vectorHeadingId} className={styles.sectionHeading}>
                  {intl.formatMessage(messages.vectorResultsHeading)}
                </h3>
                {vectorGroups.map((group) => (
                  <div key={group.metadata.document_set_id} className={styles.group}>
                    {group.metadata.document_set_id && (
                      <p className={styles.groupLabel}>
                        {intl.formatMessage(messages.documentSetLabel)}
                        {': '}
                        {group.metadata.document_set_id}
                      </p>
                    )}
                    <div className={styles.tableScroll}>
                      <table className={styles.table}>
                        <thead>
                          <tr>
                            <th scope="col">{intl.formatMessage(messages.headerDocumentId)}</th>
                            <th scope="col">{intl.formatMessage(messages.headerScore)}</th>
                            <th scope="col">{intl.formatMessage(messages.headerExcerpt)}</th>
                          </tr>
                        </thead>
                        <tbody>
                          {group.data.map((hit) => (
                            <tr key={`${group.metadata.document_set_id}-${hit.document_id}-${hit.score}-${hit.text ?? ''}`}>
                              <td>{hit.document_id}</td>
                              <td>{String(hit.score)}</td>
                              <td>{hit.text ?? ''}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                ))}
              </section>
            )}

            {graphEvidence.length > 0 && (
              <section className={styles.section} aria-labelledby={graphHeadingId}>
                <h3 id={graphHeadingId} className={styles.sectionHeading}>
                  {intl.formatMessage(messages.graphEvidenceHeading)}
                </h3>
                <ul className={styles.graphList}>
                  {graphEvidence.map((item) => (
                    <li key={`${item.graph_id}-${item.fact_id}`} className={styles.graphItem}>
                      {item.statement && <p className={styles.statement}>{item.statement}</p>}
                      {item.evidence.length > 0 && (
                        <ul className={styles.entryList}>
                          {item.evidence.map((entry) => (
                            <GraphEntryCard
                              key={`${item.fact_id}-${entry.document_id}-${entry.chunk_sequence_number}-${entry.quote_start ?? 'na'}-${entry.quote_end ?? 'na'}-${entry.quote}`}
                              entry={entry}
                            />
                          ))}
                        </ul>
                      )}
                    </li>
                  ))}
                </ul>
              </section>
            )}
          </div>
        </AccordionItem>
      </Accordion>
    </div>
  );
}
