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

const AT_BOTTOM_THRESHOLD_PX = 24;

export function LibraryChat({ libraryId, isEmptyLibrary }: LibraryChatProps): React.JSX.Element {
  const intl = useIntl();
  const dispatch = useAppDispatch();
  const { user, isAuthenticated, isLoading: authLoading } = useAuth();
  const chat = useAppSelector(selectChatSession);

  const [draft, setDraft] = useState('');
  const activeTurnRef = useRef<{ abort: () => void } | null>(null);
  const composerRef = useRef<HTMLTextAreaElement | null>(null);
  const transcriptAreaRef = useRef<HTMLDivElement | null>(null);
  const lastTurnRef = useRef<HTMLLIElement | null>(null);
  const isAtBottomRef = useRef(true);
  const prevTurnsLengthRef = useRef(0);
  const prevLastStatusRef = useRef<string | null>(null);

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

  useEffect(() => {
    const el = composerRef.current;
    if (!el || el.scrollHeight === 0) {
      return;
    }
    el.style.height = 'auto';
    const maxHeight = Number.parseFloat(getComputedStyle(el).maxHeight || '0');
    const nextHeight = maxHeight > 0 ? Math.min(el.scrollHeight, maxHeight) : el.scrollHeight;
    el.style.height = `${nextHeight}px`;
  }, [draft]);

  useEffect(() => {
    const count = chat.turns.length;
    const lastTurn = count > 0 ? chat.turns[count - 1] : undefined;
    const lastStatus = lastTurn?.status ?? null;
    const scrollArea = transcriptAreaRef.current;

    if (count === 0) {
      isAtBottomRef.current = true;
    } else if (count > prevTurnsLengthRef.current) {
      isAtBottomRef.current = true;
      if (scrollArea) {
        scrollArea.scrollTop = scrollArea.scrollHeight;
      }
    } else if (
      lastStatus !== prevLastStatusRef.current &&
      (lastStatus === 'completed' || lastStatus === 'failed') &&
      isAtBottomRef.current &&
      scrollArea
    ) {
      const turnEl = lastTurnRef.current;
      if (turnEl && turnEl.offsetHeight > scrollArea.clientHeight && scrollArea.clientHeight > 0) {
        scrollArea.scrollTop = Math.max(0, turnEl.offsetTop - 16);
      } else {
        scrollArea.scrollTop = scrollArea.scrollHeight;
      }
    }

    prevTurnsLengthRef.current = count;
    prevLastStatusRef.current = lastStatus;
  }, [chat.turns]);

  const handleTranscriptScroll = useCallback((): void => {
    const el = transcriptAreaRef.current;
    if (!el) {
      return;
    }
    isAtBottomRef.current = el.scrollHeight - el.scrollTop - el.clientHeight <= AT_BOTTOM_THRESHOLD_PX;
  }, []);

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

  const handleComposerKeyDown = (event: React.KeyboardEvent<HTMLTextAreaElement>): void => {
    if (event.key !== 'Enter' || event.shiftKey) {
      return;
    }
    if (event.nativeEvent.isComposing || event.keyCode === 229) {
      return;
    }
    event.preventDefault();
    submitQuestion(draft, true);
  };

  const handleNewSession = (): void => {
    abortActiveTurn();
    dispatch(resetChatSession());
    setDraft('');
    isAtBottomRef.current = true;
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
        <div className={styles.readingColumn}>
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
        </div>
      </section>
    );
  }

  return (
    <section className={styles.chat} aria-labelledby="library-chat-heading">
      <div className={styles.headerBand}>
        <div className={styles.readingColumn}>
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

          {isEmptyLibrary && (
            <div className={styles.noticeRow}>
              <InlineNotification
                kind="warning"
                lowContrast
                hideCloseButton
                title={intl.formatMessage(messages.emptyLibrary)}
              />
            </div>
          )}
        </div>
      </div>

      <div role="status" aria-live="polite" aria-atomic="true" className={styles.liveRegion}>
        {announcement}
      </div>

      <div
        ref={transcriptAreaRef}
        className={styles.transcriptArea}
        onScroll={handleTranscriptScroll}
      >
        <div className={styles.readingColumn}>
          {chat.turns.length === 0 ? (
            <div className={styles.emptyStateBox}>
              <p className={styles.emptyState}>{intl.formatMessage(messages.emptyTranscript)}</p>
            </div>
          ) : (
            <ol className={styles.transcript}>
              {chat.turns.map((turn, index) => (
                <li
                  key={turn.turnId}
                  ref={index === chat.turns.length - 1 ? lastTurnRef : undefined}
                  className={styles.turn}
                >
                  <div className={styles.questionBubble}>
                    <span className={styles.srOnly}>{intl.formatMessage(messages.userLabel)}</span>
                    <p className={styles.queryText}>{turn.query}</p>
                  </div>
                  <div className={styles.answerBlock}>
                    <span className={styles.srOnly}>{intl.formatMessage(messages.assistantLabel)}</span>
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
        </div>
      </div>

      <div className={styles.composerBand}>
        <div className={styles.readingColumn}>
          <form className={styles.composerForm} onSubmit={handleSubmit}>
            <div className={styles.composerRow}>
              <div className={styles.composerInputWrap}>
                <TextArea
                  ref={composerRef}
                  id={`library-chat-input-${libraryId}`}
                  hideLabel
                  labelText={intl.formatMessage(messages.composerLabel)}
                  placeholder={intl.formatMessage(messages.composerPlaceholder)}
                  value={draft}
                  rows={1}
                  onChange={(event) => { setDraft(event.target.value); }}
                  onKeyDown={handleComposerKeyDown}
                />
              </div>
              <Button
                type="submit"
                kind="primary"
                size="md"
                hasIconOnly
                renderIcon={Send}
                iconDescription={intl.formatMessage(messages.sendButton)}
                tooltipPosition="left"
                disabled={!canSubmit}
              />
            </div>
            <p className={styles.helperText}>{intl.formatMessage(messages.sessionNotice)}</p>
          </form>
        </div>
      </div>
    </section>
  );
}
