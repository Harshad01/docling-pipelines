import type React from 'react';
import { useIntl } from 'react-intl';
import { InlineLoading } from '@carbon/react';
import { Renew } from '@carbon/icons-react';
import { ErrorEmptyState, NotFoundEmptyState } from '@carbon/ibm-products';
import { PageLayout } from '@/components/layout';
import { useTheme } from '@/hooks';
import type { NormalizedApiError } from '@/types';
import { resolveAssetErrorText } from './assetErrorHelpers';
import { documentAssetMessages } from './documentAssets.messages';
import styles from './DocumentAssets.module.scss';

interface AssetLoadingPageProps {
  readonly description: string;
}

export function AssetLoadingPage({ description }: AssetLoadingPageProps): React.JSX.Element {
  return (
    <PageLayout fullBleed>
      <div className={styles.centeredState}>
        <InlineLoading description={description} />
      </div>
    </PageLayout>
  );
}

interface AssetNotFoundPageProps {
  readonly title: string;
  readonly subtitle: string;
}

export function AssetNotFoundPage({ title, subtitle }: AssetNotFoundPageProps): React.JSX.Element {
  const { isDarkMode } = useTheme();
  return (
    <PageLayout fullBleed>
      <div className={styles.centeredState}>
        <NotFoundEmptyState
          illustrationTheme={isDarkMode ? 'dark' : 'light'}
          title={title}
          subtitle={subtitle}
        />
      </div>
    </PageLayout>
  );
}

interface AssetErrorPageProps {
  readonly error: NormalizedApiError | null | undefined;
  readonly errorTitle: string;
  readonly unauthorizedSubtitle?: string;
  readonly forbiddenSubtitle?: string;
  readonly onRetry: () => void;
}

export function AssetErrorPage({
  error,
  errorTitle,
  unauthorizedSubtitle,
  forbiddenSubtitle,
  onRetry,
}: AssetErrorPageProps): React.JSX.Element {
  const intl = useIntl();
  const { isDarkMode } = useTheme();
  const { kind, title, subtitle } = resolveAssetErrorText({
    intl,
    error,
    errorTitle,
    unauthorizedSubtitle,
    forbiddenSubtitle,
  });

  const action = kind === 'error'
    ? {
        text: intl.formatMessage(documentAssetMessages.retry),
        onClick: onRetry,
        renderIcon: Renew,
        kind: 'tertiary' as const,
      }
    : undefined;

  return (
    <PageLayout fullBleed>
      <div className={styles.centeredState}>
        <ErrorEmptyState
          illustrationTheme={isDarkMode ? 'dark' : 'light'}
          title={title}
          subtitle={subtitle}
          action={action}
        />
      </div>
    </PageLayout>
  );
}
