import type React from 'react';
import { useMemo } from 'react';
import { useIntl } from 'react-intl';
import ReactMarkdown, { type Components } from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { safeHttpUrl } from '../EvidenceDisclosure';
import { remarkCitations, remarkLineBreaks } from './remarkCitations';
import { messages } from './AnswerMarkdown.messages';
import styles from './AnswerMarkdown.module.scss';

export interface CitationEvidenceMeta {
  readonly documentName: string | null;
  readonly hasEvidence: boolean;
}

interface AnswerMarkdownProps {
  readonly content: string;
  readonly citationNumbers: ReadonlyMap<string, number>;
  readonly evidenceByDocId: ReadonlyMap<string, CitationEvidenceMeta>;
  readonly onActivateCitation?: (docId: string) => void;
}

type CitationSupProps = React.ComponentPropsWithoutRef<'sup'> & {
  'data-citation-doc-id'?: string;
  'data-citation-number'?: string;
};

export function AnswerMarkdown({
  content,
  citationNumbers,
  evidenceByDocId,
  onActivateCitation,
}: AnswerMarkdownProps): React.JSX.Element {
  const intl = useIntl();

  const remarkPlugins = useMemo(
    () => [remarkGfm, remarkLineBreaks, () => remarkCitations(citationNumbers)],
    [citationNumbers]
  );

  const components = useMemo<Components>(() => ({
    // Shift answer headings under page <h1> and panel <h2> so document heading order stays valid.
    h1: ({ children }) => <h3 className={styles.headingPrimary}>{children}</h3>,
    h2: ({ children }) => <h4 className={styles.headingSecondary}>{children}</h4>,
    h3: ({ children }) => <h5 className={styles.headingTertiary}>{children}</h5>,
    h4: ({ children }) => <h6 className={styles.headingSmall}>{children}</h6>,
    h5: ({ children }) => <h6 className={styles.headingSmall}>{children}</h6>,
    h6: ({ children }) => <h6 className={styles.headingSmall}>{children}</h6>,
    a: ({ href, children }) => {
      const safeHref = safeHttpUrl(href);
      if (!safeHref) {
        return <span>{children}</span>;
      }
      return (
        <a href={safeHref} target="_blank" rel="noopener noreferrer" className={styles.link}>
          {children}
        </a>
      );
    },
    img: ({ alt }) => (alt ? <span>{alt}</span> : null),
    pre: ({ children }) => (
      <pre
        className={styles.codeScroll}
        tabIndex={0}
        role="region"
        aria-label={intl.formatMessage(messages.answerCodeRegion)}
      >
        {children}
      </pre>
    ),
    table: ({ children }) => (
      <div
        className={styles.tableScroll}
        tabIndex={0}
        role="region"
        aria-label={intl.formatMessage(messages.answerTableRegion)}
      >
        <table className={styles.table}>{children}</table>
      </div>
    ),
    sup: (props) => {
      const {
        children,
        'data-citation-doc-id': docId,
        'data-citation-number': numStr,
      } = props as CitationSupProps;
      if (!docId || !numStr) {
        return <sup>{children}</sup>;
      }
      const meta = evidenceByDocId.get(docId);
      const label = intl.formatMessage(messages.citationLabel, {
        number: numStr,
        target: meta?.documentName ?? docId,
      });
      if (meta?.hasEvidence && onActivateCitation) {
        return (
          <sup className={styles.citationSup}>
            <button
              type="button"
              className={styles.citationButton}
              aria-label={label}
              onClick={() => { onActivateCitation(docId); }}
            >
              {numStr}
            </button>
          </sup>
        );
      }
      return (
        <sup className={styles.citationSup}>
          <span className={styles.citationStatic}>
            <span className={styles.srOnly}>{label}</span>
            <span aria-hidden="true">{numStr}</span>
          </span>
        </sup>
      );
    },
  }), [evidenceByDocId, intl, onActivateCitation]);

  return (
    <div className={styles.markdown}>
      <ReactMarkdown
        remarkPlugins={remarkPlugins}
        urlTransform={(url) => safeHttpUrl(url) ?? ''}
        components={components}
      >
        {content}
      </ReactMarkdown>
    </div>
  );
}
