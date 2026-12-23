import type React from 'react';
import { useIntl } from 'react-intl';
import { Button, InlineNotification } from '@carbon/react';
import { Renew } from '@carbon/icons-react';
import type { NormalizedApiError } from '@/types';
import { resolveAssetErrorText } from './assetErrorHelpers';
import { documentAssetMessages } from './documentAssets.messages';
import styles from './DocumentAssets.module.scss';

interface AssetErrorNoticeProps {
  readonly error: NormalizedApiError | null | undefined;
  readonly errorTitle: string;
  readonly unauthorizedSubtitle?: string;
  readonly forbiddenSubtitle?: string;
  readonly onRetry?: () => void;
  readonly className?: string;
}

export function AssetErrorNotice({
  error,
  errorTitle,
  unauthorizedSubtitle,
  forbiddenSubtitle,
  onRetry,
  className,
}: AssetErrorNoticeProps): React.JSX.Element {
  const intl = useIntl();
  const { kind, title, subtitle } = resolveAssetErrorText({
    intl,
    error,
    errorTitle,
    unauthorizedSubtitle,
    forbiddenSubtitle,
  });

  return (
    <div>
      <InlineNotification
        kind="error"
        lowContrast
        hideCloseButton
        className={className ?? styles.notice}
        title={title}
        subtitle={subtitle}
      />
      {kind === 'error' && onRetry && (
        <Button kind="tertiary" size="sm" renderIcon={Renew} onClick={onRetry}>
          {intl.formatMessage(documentAssetMessages.retry)}
        </Button>
      )}
    </div>
  );
}
