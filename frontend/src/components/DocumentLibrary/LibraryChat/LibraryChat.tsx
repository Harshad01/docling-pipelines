import type React from 'react';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useIntl } from 'react-intl';
import { Button, InlineLoading, InlineNotification, TextArea } from '@carbon/react';
import { Renew, Reset, Send } from '@carbon/icons-react';
import { useAppDispatch, useAppSelector, useAuth } from '@/hooks';
import {
  activateChatSession,
  clearChatSession,
  resetChatSession,
  runAgentTurn,
  selectChatSession,
} from '@/slices/documentAssetsSlice';
import type {
  AgentSearchResponse,
  ChatTurn,
  GraphCoverageReasonCode,
  NormalizedApiError,
} from '@/types';
import { EvidenceDisclosure } from '../EvidenceDisclosure';
import { messages } from './LibraryChat.messages';
import styles from './LibraryChat.module.scss';

interface LibraryChatProps {
  readonly libraryId: string;
  readonly isEmptyLibrary: boolean;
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

function hasAnswerEvidence(answer: AgentSearchResponse): boolean {
  const hasVector = answer.results.some((group) => group.data.length > 0);
  const hasGraph = (answer.additional_info?.graph_evidence?.length ?? 0) > 0;
  return hasVector || hasGraph;
}

function getTurnErrorText(
  intl: ReturnType<typeof useIntl>,
  error: NormalizedApiError | null
): { title: string; subtitle: string; isExpired: boolean } {
  switch (error?.status) {
    case 400:
      return {
        title: intl.formatMessage(messages.validationErrorTitle),
        subtitle: error.message,
        isExpired: false,
      };
    case 401:
      return {
        title: intl.formatMessage(messages.signInRequiredTitle),
        subtitle: intl.formatMessage(messages.signInRequiredSubtitle),
        isExpired: false,
      };
    case 403:
      return {
        title: intl.formatMessage(messages.accessDeniedTitle),
        subtitle: intl.formatMessage(messages.accessDeniedSubtitle),
        isExpired: false,
      };
    case 404:
      return {
        title: intl.formatMessage(messages.resultExpiredTitle),
        subtitle: intl.formatMessage(messages.resultExpiredSubtitle),
        isExpired: true,
      };
    case 501:
      return {
        title: intl.formatMessage(messages.serviceDisabledTitle),
        subtitle: intl.formatMessage(messages.serviceDisabledSubtitle),
        isExpired: false,
      };
    case 503:
      return {
        title: intl.formatMessage(messages.serviceBusyTitle),
        subtitle: intl.formatMessage(messages.serviceBusySubtitle),
        isExpired: false,
      };
    default:
      return {
        title: intl.formatMessage(messages.serverErrorTitle),
        subtitle: error?.message ?? intl.formatMessage(messages.serverErrorTitle),
        isExpired: false,
      };
  }
}

export function LibraryChat({ libraryId, isEmptyLibrary }: LibraryChatProps): React.JSX.Element {
  const intl = useIntl();
  const dispatch = useAppDispatch();
  const { user, isAuthenticated, isLoading: authLoading } = useAuth();
  const chat = useAppSelector(selectChatSession);

  const [draft, setDraft] = useState('');
  const activeTurnRef = useRef<{ abort: () => void } | null>(null);
  const composerRef = useRef<HTMLTextAreaElement | null>(null);

  const principalKey = user?.username ?? null;
  const hasPendingTurn = chat.pendingTurnId !== null;
  const canSubmit = !isEmptyLibrary && !hasPendingTurn && principalKey !== null && draft.trim().length > 0;

  const abortActiveTurn = useCallback((): void => {
    activeTurnRef.current?.abort();
    activeTurnRef.current = null;
  }, []);

  useEffect(() => {
    if (!principalKey || !libraryId) {
      abortActiveTurn();
      dispatch(clearChatSession());
      return;
    }
    abortActiveTurn();
    dispatch(activateChatSession({ principalKey, libraryId }));
  }, [abortActiveTurn, dispatch, libraryId, principalKey]);

  useEffect(() => () => {
    // Stop local polling immediately on leaving Chat or unmounting; server work may still complete.
    abortActiveTurn();
    dispatch(clearChatSession());
  }, [abortActiveTurn, dispatch]);

  const submitQuestion = useCallback((rawQuery: string, clearDraft: boolean): void => {
    const trimmed = rawQuery.trim();
    if (!trimmed || !principalKey || isEmptyLibrary || hasPendingTurn) {
      return;
    }
    const handle = dispatch(runAgentTurn({ principalKey, libraryId, query: trimmed }));
    activeTurnRef.current = handle;
    if (clearDraft) {
      setDraft('');
    }
    composerRef.current?.focus();
  }, [dispatch, hasPendingTurn, isEmptyLibrary, libraryId, principalKey]);

  const handleSubmit = (event: React.FormEvent<HTMLFormElement>): void => {
    event.preventDefault();
    submitQuestion(draft, true);
  };

  const handleNewSession = (): void => {
    abortActiveTurn();
    dispatch(resetChatSession());
    setDraft('');
    composerRef.current?.focus();
  };

  const announcement = useMemo((): string => {
    const lastTurn = chat.turns[chat.turns.length - 1];
    if (!lastTurn) { return ''; }
    if (lastTurn.status === 'submitting') { return intl.formatMessage(messages.submittingStatus); }
    if (lastTurn.status === 'pending') { return intl.formatMessage(messages.pollingStatus); }
    if (lastTurn.status === 'completed') { return intl.formatMessage(messages.answerReadyAnnouncement); }
    if (lastTurn.status === 'failed') { return intl.formatMessage(messages.errorAnnouncement); }
    if (lastTurn.status === 'cancelled') { return intl.formatMessage(messages.cancelledStatus); }
    return '';
  }, [chat.turns, intl]);

  const formatReason = (code: GraphCoverageReasonCode): string => {
    const descriptor = REASON_MESSAGES[code];
    if (descriptor) {
      return intl.formatMessage(descriptor);
    }
    return intl.formatMessage(messages.reasonUnknown, { code });
  };

  const renderAnswerBody = (turn: ChatTurn): React.JSX.Element | null => {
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
      return (
        <div className={styles.turnSection}>
          <InlineNotification
            kind="error"
            lowContrast
            hideCloseButton
            title={title}
            subtitle={subtitle}
          />
          {!isEmptyLibrary && turn.error?.status !== 401 && turn.error?.status !== 403 && (
            <div className={styles.errorActions}>
              <Button
                kind="tertiary"
                size="sm"
                renderIcon={Renew}
                disabled={hasPendingTurn}
                onClick={() => { submitQuestion(turn.query, false); }}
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

    const hasText = Boolean(answer.generated_text && answer.generated_text.trim().length > 0);
    const hasEvidence = hasAnswerEvidence(answer);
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
                  <li key={code}>{formatReason(code)}</li>
                ))}
              </ul>
            )}
          </div>
        )}
        {hasText ? (
          <p className={styles.answerText}>{answer.generated_text}</p>
        ) : hasEvidence ? (
          <p className={styles.mutedText}>{intl.formatMessage(messages.evidenceOnlyState)}</p>
        ) : (
          <p className={styles.mutedText}>{intl.formatMessage(messages.noAnswerState)}</p>
        )}
        <EvidenceDisclosure
          results={answer.results}
          graphEvidence={answer.additional_info?.graph_evidence}
        />
      </div>
    );
  };

  if (!authLoading && (!isAuthenticated || principalKey === null)) {
    return (
      <section className={styles.chat} aria-labelledby="library-chat-heading">
        <h2 id="library-chat-heading" className={styles.heading}>
          {intl.formatMessage(messages.heading)}
        </h2>
        <InlineNotification
          kind="error"
          lowContrast
          hideCloseButton
          title={intl.formatMessage(messages.signInRequiredTitle)}
          subtitle={intl.formatMessage(messages.signInRequiredSubtitle)}
        />
      </section>
    );
  }

  return (
    <section className={styles.chat} aria-labelledby="library-chat-heading">
      <div className={styles.headerRow}>
        <h2 id="library-chat-heading" className={styles.heading}>
          {intl.formatMessage(messages.heading)}
        </h2>
        <Button
          kind="ghost"
          size="sm"
          renderIcon={Reset}
          onClick={handleNewSession}
          disabled={chat.turns.length === 0 && !hasPendingTurn && draft.length === 0}
        >
          {intl.formatMessage(messages.newSessionButton)}
        </Button>
      </div>

      <InlineNotification
        kind="info"
        lowContrast
        hideCloseButton
        className={styles.sessionNotice}
        title={intl.formatMessage(messages.sessionNotice)}
      />

      {isEmptyLibrary && (
        <InlineNotification
          kind="warning"
          lowContrast
          hideCloseButton
          title={intl.formatMessage(messages.emptyLibrary)}
        />
      )}

      <div role="status" aria-live="polite" aria-atomic="true" className={styles.liveRegion}>
        {announcement}
      </div>

      {chat.turns.length === 0 ? (
        <p className={styles.emptyState}>{intl.formatMessage(messages.emptyTranscript)}</p>
      ) : (
        <ol className={styles.transcript}>
          {chat.turns.map((turn) => (
            <li key={turn.turnId} className={styles.turnCard}>
              <div className={styles.turnSection}>
                <span className={styles.turnLabel}>{intl.formatMessage(messages.userLabel)}</span>
                <p className={styles.queryText}>{turn.query}</p>
              </div>
              <div className={styles.turnSection}>
                <span className={styles.turnLabel}>{intl.formatMessage(messages.assistantLabel)}</span>
                {renderAnswerBody(turn)}
              </div>
            </li>
          ))}
        </ol>
      )}

      <form className={styles.composerForm} onSubmit={handleSubmit}>
        <TextArea
          ref={composerRef}
          id={`library-chat-input-${libraryId}`}
          labelText={intl.formatMessage(messages.composerLabel)}
          placeholder={intl.formatMessage(messages.composerPlaceholder)}
          value={draft}
          rows={3}
          onChange={(event) => { setDraft(event.target.value); }}
        />
        <div className={styles.composerActions}>
          <Button
            type="submit"
            kind="primary"
            size="md"
            renderIcon={Send}
            disabled={!canSubmit}
          >
            {intl.formatMessage(messages.sendButton)}
          </Button>
        </div>
      </form>
    </section>
  );
}
