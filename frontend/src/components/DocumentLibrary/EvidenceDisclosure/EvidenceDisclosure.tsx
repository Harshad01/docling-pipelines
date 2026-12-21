import type React from 'react';
import { useId } from 'react';
import { useIntl } from 'react-intl';
import { Accordion, AccordionItem } from '@carbon/react';
import { DefinitionItem } from '@/components/DocumentAssets';
import type { GraphEvidenceEntry, GraphEvidenceItem, VectorResultResponse } from '@/types';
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

function buildEntryKey(factId: string, entry: GraphEvidenceEntry): string {
  const start = entry.quote_start ?? 'na';
  const end = entry.quote_end ?? 'na';
  return `${factId}:${entry.document_id}:${entry.chunk_sequence_number}:${start}:${end}:${entry.quote}`;
}

function buildVectorGroupKey(group: VectorResultResponse, index: number): string {
  const setId = group.metadata?.document_set_id;
  return setId ? `vector-group:${setId}` : `vector-group:${index}`;
}

function GraphEntryCard({ entry }: { readonly entry: GraphEvidenceEntry }): React.JSX.Element {
  const intl = useIntl();
  const pages = Array.isArray(entry.pages) && entry.pages.length > 0 ? entry.pages : null;
  const pageText = pages ? pages.join(', ') : intl.formatMessage(messages.pageUnavailable);
  const pageValueClass = pages ? styles.metaValue : `${styles.metaValue} ${styles.mutedText}`;

  return (
    <li className={styles.entryCard}>
      <dl className={styles.metaGrid}>
        <DefinitionItem
          term={intl.formatMessage(messages.labelDocumentId)}
          className={styles.metaItem}
          termClassName={styles.metaTerm}
          valueClassName={styles.metaValue}
        >
          {entry.document_id}
        </DefinitionItem>
        <DefinitionItem
          term={intl.formatMessage(messages.labelChunk)}
          className={styles.metaItem}
          termClassName={styles.metaTerm}
          valueClassName={styles.metaValue}
        >
          {String(entry.chunk_sequence_number)}
        </DefinitionItem>
        <DefinitionItem
          term={intl.formatMessage(messages.labelPages)}
          className={styles.metaItem}
          termClassName={styles.metaTerm}
          valueClassName={pageValueClass}
        >
          {pageText}
        </DefinitionItem>
        {entry.document_name && (
          <DefinitionItem
            term={intl.formatMessage(messages.labelDocumentName)}
            className={styles.metaItem}
            termClassName={styles.metaTerm}
            valueClassName={styles.metaValue}
          >
            {entry.document_name}
          </DefinitionItem>
        )}
        {entry.source_refs.length > 0 && (
          <DefinitionItem
            term={intl.formatMessage(messages.labelSourceRefs)}
            className={styles.metaItem}
            termClassName={styles.metaTerm}
            valueClassName={styles.metaValue}
          >
            {entry.source_refs.join(', ')}
          </DefinitionItem>
        )}
        {entry.document_location && (
          <DefinitionItem
            term={intl.formatMessage(messages.labelLocation)}
            className={styles.metaItem}
            termClassName={styles.metaTerm}
            valueClassName={styles.metaValue}
          >
            {renderLocation(entry.document_location)}
          </DefinitionItem>
        )}
        {entry.quote && (
          <DefinitionItem
            term={intl.formatMessage(messages.labelQuote)}
            className={styles.metaItem}
            termClassName={styles.metaTerm}
            valueClassName={styles.metaValue}
          >
            {entry.quote}
          </DefinitionItem>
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
                {vectorGroups.map((group, groupIndex) => (
                  <div key={buildVectorGroupKey(group, groupIndex)} className={styles.group}>
                    {group.metadata?.document_set_id && (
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
                            <tr key={`${group.metadata?.document_set_id ?? 'set'}:${hit.document_id}:${hit.score}:${hit.text ?? ''}`}>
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
                    <li key={`${item.graph_id}:${item.fact_id}`} className={styles.graphItem}>
                      {item.statement && <p className={styles.statement}>{item.statement}</p>}
                      {item.evidence.length > 0 && (
                        <ul className={styles.entryList}>
                          {item.evidence.map((entry) => (
                            <GraphEntryCard
                              key={buildEntryKey(item.fact_id, entry)}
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
