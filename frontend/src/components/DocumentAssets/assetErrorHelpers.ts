import type { useIntl } from 'react-intl';
import type { NormalizedApiError } from '@/types';
import { classifyAssetError, type AssetErrorKind } from '@/utils/documentAssetHelpers';
import { documentAssetMessages } from './documentAssets.messages';

export interface ResolvedAssetErrorText {
  kind: AssetErrorKind;
  title: string;
  subtitle: string | undefined;
}

export interface ResolveAssetErrorArgs {
  intl: ReturnType<typeof useIntl>;
  error: NormalizedApiError | null | undefined;
  errorTitle: string;
  unauthorizedSubtitle?: string;
  forbiddenSubtitle?: string;
}

export function resolveAssetErrorText({
  intl,
  error,
  errorTitle,
  unauthorizedSubtitle,
  forbiddenSubtitle,
}: ResolveAssetErrorArgs): ResolvedAssetErrorText {
  const kind = classifyAssetError(error);
  if (kind === 'unauthorized') {
    return {
      kind,
      title: intl.formatMessage(documentAssetMessages.unauthorizedTitle),
      subtitle: unauthorizedSubtitle ?? error?.message,
    };
  }
  if (kind === 'forbidden') {
    return {
      kind,
      title: intl.formatMessage(documentAssetMessages.forbiddenTitle),
      subtitle: forbiddenSubtitle ?? error?.message,
    };
  }
  return {
    kind,
    title: errorTitle,
    subtitle: error?.message,
  };
}
