import type { useIntl } from 'react-intl';
import type {
  AgentSearchResponse,
  GraphCoverageReasonCode,
  NormalizedApiError,
} from '@/types';
import { messages } from './LibraryChat.messages';

export interface TurnErrorText {
  title: string;
  subtitle: string;
  isExpired: boolean;
}

const REASON_MESSAGES: Readonly<Record<GraphCoverageReasonCode, typeof messages.reasonResultLimit>> = {
  result_limit: messages.reasonResultLimit,
  fanout_limit: messages.reasonFanoutLimit,
  candidate_limit: messages.reasonCandidateLimit,
  output_limit: messages.reasonOutputLimit,
  deadline: messages.reasonDeadline,
  unavailable: messages.reasonUnavailable,
  source_unavailable: messages.reasonSourceUnavailable,
};

interface StatusErrorSpec {
  title: typeof messages.serverErrorTitle;
  subtitle?: typeof messages.serverErrorTitle;
  isExpired?: boolean;
}

const ERROR_BY_STATUS: Readonly<Record<number, StatusErrorSpec>> = {
  400: { title: messages.validationErrorTitle },
  401: { title: messages.signInRequiredTitle, subtitle: messages.signInRequiredSubtitle },
  403: { title: messages.accessDeniedTitle, subtitle: messages.accessDeniedSubtitle },
  404: { title: messages.resultExpiredTitle, subtitle: messages.resultExpiredSubtitle, isExpired: true },
  501: { title: messages.serviceDisabledTitle, subtitle: messages.serviceDisabledSubtitle },
  503: { title: messages.serviceBusyTitle, subtitle: messages.serviceBusySubtitle },
};

export function hasAnswerEvidence(answer: AgentSearchResponse): boolean {
  const hasVector = answer.results.some((group) => group.data.length > 0);
  const hasGraph = (answer.additional_info?.graph_evidence?.length ?? 0) > 0;
  return hasVector || hasGraph;
}

export function formatCoverageReason(
  intl: ReturnType<typeof useIntl>,
  code: GraphCoverageReasonCode
): string {
  const descriptor = REASON_MESSAGES[code];
  if (descriptor) {
    return intl.formatMessage(descriptor);
  }
  return intl.formatMessage(messages.reasonUnknown, { code });
}

export function getTurnErrorText(
  intl: ReturnType<typeof useIntl>,
  error: NormalizedApiError | null
): TurnErrorText {
  const spec = error?.status ? ERROR_BY_STATUS[error.status] : undefined;
  if (spec) {
    return {
      title: intl.formatMessage(spec.title),
      subtitle: spec.subtitle ? intl.formatMessage(spec.subtitle) : (error?.message ?? ''),
      isExpired: Boolean(spec.isExpired),
    };
  }
  return {
    title: intl.formatMessage(messages.serverErrorTitle),
    subtitle: error?.message ?? intl.formatMessage(messages.serverErrorTitle),
    isExpired: false,
  };
}
