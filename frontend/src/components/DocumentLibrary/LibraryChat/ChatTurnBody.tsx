import type React from 'react';
import { useIntl } from 'react-intl';
import { Button, InlineLoading, InlineNotification } from '@carbon/react';
import { Renew } from '@carbon/icons-react';
import type { AgentSearchResponse, ChatTurn } from '@/types';
import { EvidenceDisclosure } from '../EvidenceDisclosure';
import { formatCoverageReason, getTurnErrorText, hasAnswerEvidence } from './chatHelpers';
import { messages } from './LibraryChat.messages';
import styles from './LibraryChat.module.scss';

interface AnswerTextProps {
  readonly answer: AgentSearchResponse;
}

function AnswerText({ answer }: AnswerTextProps): React.JSX.Element {
  const intl = useIntl();
  const hasText = Boolean(answer.generated_text && answer.generated_text.trim().length > 0);
  if (hasText) {
    return <p className={styles.answerText}>{answer.generated_text}</p>;
  }
  if (hasAnswerEvidence(answer)) {
    return <p className={styles.mutedText}>{intl.formatMessage(messages.evidenceOnlyState)}</p>;
  }
  return <p className={styles.mutedText}>{intl.formatMessage(messages.noAnswerState)}</p>;
}

interface ChatTurnBodyProps {
  readonly turn: ChatTurn;
  readonly isEmptyLibrary: boolean;
  readonly hasPendingTurn: boolean;
  readonly onRetry: (query: string) => void;
}

export function ChatTurnBody({
  turn,
  isEmptyLibrary,
  hasPendingTurn,
  onRetry,
}: ChatTurnBodyProps): React.JSX.Element | null {
  const intl = useIntl();

  if (turn.status === 'submitting') {
    return <InlineLoading description={intl.formatMessage(messages.submittingStatus)} />;
  }
  if (turn.status === 'pending') {
    return <InlineLoading description={intl.formatMessage(messages.pollingStatus)} />;
  }
  if (turn.status === 'cancelled') {
    return <p className={styles.mutedText}>{intl.formatMessage(messages.cancelledStatus)}</p>;
  }

  if (turn.status === 'failed') {
    const { title, subtitle, isExpired } = getTurnErrorText(intl, turn.error);
    const canRetry = !isEmptyLibrary && turn.error?.status !== 401 && turn.error?.status !== 403;
    return (
      <div className={styles.turnSection}>
        <InlineNotification
          kind="error"
          lowContrast
          hideCloseButton
          title={title}
          subtitle={subtitle}
        />
        {canRetry && (
          <div className={styles.errorActions}>
            <Button
              kind="tertiary"
              size="sm"
              renderIcon={Renew}
              disabled={hasPendingTurn}
              onClick={() => { onRetry(turn.query); }}
            >
              {intl.formatMessage(isExpired ? messages.submitAgainButton : messages.retryButton)}
            </Button>
          </div>
        )}
      </div>
    );
  }

  const { answer } = turn;
  if (!answer) { return null; }

  const coverage = answer.additional_info?.graph_coverage;
  const isIncomplete = answer.status === 'partial' || coverage?.incomplete === true;
  const reasons = coverage?.reasons ?? [];

  return (
    <div className={styles.turnSection}>
      {isIncomplete && (
        <div className={styles.incompleteBlock}>
          <InlineNotification
            kind="warning"
            lowContrast
            hideCloseButton
            title={intl.formatMessage(messages.incompleteTitle)}
            subtitle={intl.formatMessage(messages.incompleteSubtitle)}
          />
          {reasons.length > 0 && (
            <ul className={styles.reasonList} aria-label={intl.formatMessage(messages.incompleteReasonsLabel)}>
              {reasons.map((code) => (
                <li key={code}>{formatCoverageReason(intl, code)}</li>
              ))}
            </ul>
          )}
        </div>
      )}
      <AnswerText answer={answer} />
      <EvidenceDisclosure
        results={answer.results}
        graphEvidence={answer.additional_info?.graph_evidence}
      />
    </div>
  );
}
