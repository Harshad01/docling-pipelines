import type React from 'react';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useIntl } from 'react-intl';
import { Button, InlineNotification, TextArea } from '@carbon/react';
import { Reset, Send } from '@carbon/icons-react';
import { useAppDispatch, useAppSelector, useAuth } from '@/hooks';
import {
  activateChatSession,
  clearChatSession,
  resetChatSession,
  runAgentTurn,
  selectChatSession,
} from '@/slices/documentAssetsSlice';
import { ChatTurnBody } from './ChatTurnBody';
import { messages } from './LibraryChat.messages';
import styles from './LibraryChat.module.scss';

interface LibraryChatProps {
  readonly libraryId: string;
  readonly isEmptyLibrary: boolean;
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
                <ChatTurnBody
                  turn={turn}
                  isEmptyLibrary={isEmptyLibrary}
                  hasPendingTurn={hasPendingTurn}
                  onRetry={(query) => { submitQuestion(query, false); }}
                />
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
