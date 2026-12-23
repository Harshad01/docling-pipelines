import type React from 'react';
import { useCallback, useMemo, useState } from 'react';
import { useIntl } from 'react-intl';
import { Button, InlineLoading, InlineNotification } from '@carbon/react';
import { Renew, WarningAlt } from '@carbon/icons-react';
import type { AgentSearchResponse, ChatTurn } from '@/types';
import { AnswerMarkdown, collectCitations } from '../AnswerMarkdown';
import { EvidenceDisclosure, type EvidenceFocusRequest } from '../EvidenceDisclosure';
import {
  buildEvidenceByDocId,
  formatCoverageReason,
  getTurnErrorText,
  hasAnswerEvidence,
} from './chatHelpers';
import { messages } from './LibraryChat.messages';
import styles from './LibraryChat.module.scss';

interface AnswerTextProps {
  readonly answer: AgentSearchResponse;
  readonly citationNumbers: ReadonlyMap<string, number>;
  readonly onActivateCitation: (docId: string) => void;
}

function AnswerText({
  answer,
  citationNumbers,
  onActivateCitation,
}: AnswerTextProps): React.JSX.Element {
  const intl = useIntl();
  const evidenceByDocId = useMemo(() => buildEvidenceByDocId(answer), [answer]);
  const hasText = Boolean(answer.generated_text && answer.generated_text.trim().length > 0);

  if (hasText && answer.generated_text) {
    return (
      <AnswerMarkdown
        content={answer.generated_text}
        citationNumbers={citationNumbers}
        evidenceByDocId={evidenceByDocId}
        onActivateCitation={onActivateCitation}
      />
    );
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
  const [sourcesOpen, setSourcesOpen] = useState(false);
  const [focusRequest, setFocusRequest] = useState<EvidenceFocusRequest | null>(null);

  const generatedText = turn.answer?.generated_text ?? '';
  const citationNumbers = useMemo(() => collectCitations(generatedText), [generatedText]);

  const handleActivateCitation = useCallback((docId: string): void => {
    setSourcesOpen(true);
    setFocusRequest((prev) => ({ docId, seq: (prev?.seq ?? 0) + 1 }));
  }, []);

  const handleSourcesOpenChange = useCallback((nextOpen: boolean): void => {
    setSourcesOpen(nextOpen);
    if (!nextOpen) {
      setFocusRequest(null);
    }
  }, []);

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
      <div className={styles.answerBody}>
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
  const reasonText = reasons.map((code) => formatCoverageReason(intl, code)).join(', ');

  return (
    <div className={styles.answerBody}>
      <AnswerText
        answer={answer}
        citationNumbers={citationNumbers}
        onActivateCitation={handleActivateCitation}
      />
      {isIncomplete && (
        <div className={styles.incompleteLine} role="note">
          <WarningAlt size={16} className={styles.incompleteIcon} aria-hidden="true" />
          <span className={styles.incompleteText}>
            {reasonText
              ? `${intl.formatMessage(messages.incompleteTitle)}: ${reasonText}`
              : `${intl.formatMessage(messages.incompleteTitle)} — ${intl.formatMessage(messages.incompleteSubtitle)}`}
          </span>
        </div>
      )}
      <EvidenceDisclosure
        results={answer.results}
        graphEvidence={answer.additional_info?.graph_evidence}
        citationNumbers={citationNumbers}
        open={sourcesOpen}
        onOpenChange={handleSourcesOpenChange}
        focusRequest={focusRequest}
      />
    </div>
  );
}
