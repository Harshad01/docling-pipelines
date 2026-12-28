import type React from 'react';
import { useIntl } from 'react-intl';
import { Button } from '@carbon/react';
import { ChevronLeft, ChevronRight } from '@carbon/icons-react';
import { documentAssetMessages } from './documentAssets.messages';
import styles from './DocumentAssets.module.scss';

interface AssetPaginationBarProps {
  readonly currentPage: number;
  readonly hasPrevious: boolean;
  readonly hasNext: boolean;
  readonly disabled?: boolean;
  readonly onPrevious: () => void;
  readonly onNext: () => void;
}

export function AssetPaginationBar({
  currentPage,
  hasPrevious,
  hasNext,
  disabled = false,
  onPrevious,
  onNext,
}: AssetPaginationBarProps): React.JSX.Element {
  const intl = useIntl();
  return (
    <div className={styles.paginationBar}>
      <span className={styles.pageIndicator}>
        {intl.formatMessage(documentAssetMessages.pageLabel, { page: currentPage })}
      </span>
      <Button
        kind="ghost"
        size="sm"
        hasIconOnly
        renderIcon={ChevronLeft}
        iconDescription={intl.formatMessage(documentAssetMessages.previousPage)}
        disabled={!hasPrevious || disabled}
        onClick={onPrevious}
      />
      <Button
        kind="ghost"
        size="sm"
        hasIconOnly
        renderIcon={ChevronRight}
        iconDescription={intl.formatMessage(documentAssetMessages.nextPage)}
        disabled={!hasNext || disabled}
        onClick={onNext}
      />
    </div>
  );
}
