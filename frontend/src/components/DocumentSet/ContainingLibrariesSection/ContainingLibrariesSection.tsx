import type React from 'react';
import { useIntl } from 'react-intl';
import { Link } from 'react-router-dom';
import { Button, InlineLoading, InlineNotification } from '@carbon/react';
import { Renew } from '@carbon/icons-react';
import { generateRoute } from '@/config';
import type { DocumentLibraryResponse, NormalizedApiError } from '@/types';
import { classifyAssetError } from '@/utils/documentAssetHelpers';
import { messages } from './ContainingLibrariesSection.messages';
import styles from './ContainingLibrariesSection.module.scss';

interface ContainingLibrariesSectionProps {
  readonly libraries: DocumentLibraryResponse[];
  readonly loading: boolean;
  readonly error: NormalizedApiError | null;
  readonly onRetry: () => void;
}

export function ContainingLibrariesSection({
  libraries,
  loading,
  error,
  onRetry,
}: ContainingLibrariesSectionProps): React.JSX.Element {
  const intl = useIntl();

  const renderContent = (): React.JSX.Element => {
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

    if (libraries.length === 0) {
      return <p className={styles.muted}>{intl.formatMessage(messages.empty)}</p>;
    }

    return (
      <ul className={styles.list}>
        {libraries.map((library) => {
          const id = library.library_id;
          if (!id) { return null; }
          return (
            <li key={id} className={styles.item}>
              <Link
                to={generateRoute.documentLibrary(id, library.project_id)}
                className={styles.link}
              >
                {library.name ?? id}
              </Link>
            </li>
          );
        })}
      </ul>
    );
  };

  return (
    <section className={styles.section} aria-labelledby="containing-libraries-heading">
      <h2 id="containing-libraries-heading" className={styles.heading}>
        {intl.formatMessage(messages.heading)}
      </h2>
      {renderContent()}
    </section>
  );
}
