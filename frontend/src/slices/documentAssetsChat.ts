/**
 * Ephemeral, in-memory retrieval-agent chat session state and polling thunk.
 * Sessions are keyed by `(principalKey, libraryId)` with generation guards so
 * late answers after reset, identity switch, or library change are discarded.
 */

import { createAsyncThunk, createSlice, type PayloadAction } from '@reduxjs/toolkit';
import { pollAgentResult, submitAgentQuestion } from '@/services/api/actions/retrieval-agent-actions';
import { isAbortError, normalizeApiError } from '@/services/api/errors';
import type {
  AgentSearchResponse,
  ChatSessionState,
  ChatTurn,
  DocumentAssetsState,
  NormalizedApiError,
} from '@/types';

const DEFAULT_POLL_INTERVAL_MS = 1000;

interface ChatTurnRef {
  sessionKey: string;
  generation: number;
  turnId: string;
}

type SliceState = { documentAssets: DocumentAssetsState };
type ChatDispatch = (action: ReturnType<(typeof chatSlice.actions)[keyof typeof chatSlice.actions]>) => unknown;

export interface RunAgentTurnArgs {
  principalKey: string;
  libraryId: string;
  query: string;
  pollIntervalMs?: number;
}

export const initialChatSession = (generation = 0): ChatSessionState => ({
  sessionKey: null,
  principalKey: null,
  libraryId: null,
  generation,
  turns: [],
  pendingTurnId: null,
  isPolling: false,
});

export const buildChatSessionKey = (principalKey: string, libraryId: string): string =>
  `${encodeURIComponent(principalKey)}::${encodeURIComponent(libraryId)}`;

const isActiveChatGeneration = (
  chat: ChatSessionState,
  sessionKey: string,
  generation: number
): boolean => chat.sessionKey === sessionKey && chat.generation === generation;

const settleActiveTurn = (
  chat: ChatSessionState,
  ref: ChatTurnRef,
  update: Partial<ChatTurn>,
  options?: { isPolling?: boolean; clearPending?: boolean; onlyIfActive?: boolean }
): ChatSessionState => {
  if (!isActiveChatGeneration(chat, ref.sessionKey, ref.generation)) {
    return chat;
  }
  const index = chat.turns.findIndex((item) => item.turnId === ref.turnId);
  if (index === -1) {
    return chat;
  }
  const existing = chat.turns[index];
  if (!existing) {
    return chat;
  }
  if (
    options?.onlyIfActive &&
    (existing.status === 'completed' || existing.status === 'failed' || existing.status === 'cancelled')
  ) {
    return chat;
  }
  const nextTurns = chat.turns.slice();
  nextTurns[index] = { ...existing, ...update };
  const clearing = options?.clearPending && chat.pendingTurnId === ref.turnId;
  return {
    ...chat,
    turns: nextTurns,
    pendingTurnId: clearing ? null : chat.pendingTurnId,
    isPolling: clearing ? false : (options?.isPolling ?? chat.isPolling),
  };
};

const delayWithAbort = (ms: number, signal: AbortSignal): Promise<void> =>
  new Promise((resolve, reject) => {
    if (signal.aborted) {
      reject(new DOMException('Aborted', 'AbortError'));
      return;
    }
    const timer = setTimeout(() => {
      signal.removeEventListener('abort', onAbort);
      resolve();
    }, ms);
    const onAbort = (): void => {
      clearTimeout(timer);
      reject(new DOMException('Aborted', 'AbortError'));
    };
    signal.addEventListener('abort', onAbort, { once: true });
  });

const chatSlice = createSlice({
  name: 'documentAssetsChat',
  initialState: initialChatSession(),
  reducers: {
    activateChatSession: (
      state,
      action: PayloadAction<{ principalKey: string; libraryId: string }>
    ) => {
      const { principalKey, libraryId } = action.payload;
      const nextKey = buildChatSessionKey(principalKey, libraryId);
      if (state.sessionKey === nextKey) {
        return state;
      }
      return {
        sessionKey: nextKey,
        principalKey,
        libraryId,
        generation: state.generation + 1,
        turns: [],
        pendingTurnId: null,
        isPolling: false,
      };
    },
    resetChatSession: (state) => ({
      ...state,
      generation: state.generation + 1,
      turns: [],
      pendingTurnId: null,
      isPolling: false,
    }),
    clearChatSession: (state) => initialChatSession(state.generation + 1),
    chatTurnStarted: (state, action: PayloadAction<ChatTurnRef & { query: string }>) => {
      const { sessionKey, generation, turnId, query } = action.payload;
      if (!isActiveChatGeneration(state, sessionKey, generation)) {
        return state;
      }
      return {
        ...state,
        turns: [
          ...state.turns,
          { turnId, query, queryId: null, status: 'submitting', answer: null, error: null },
        ],
        pendingTurnId: turnId,
        isPolling: false,
      };
    },
    chatTurnAccepted: (state, action: PayloadAction<ChatTurnRef & { queryId: string }>) =>
      settleActiveTurn(
        state,
        action.payload,
        { queryId: action.payload.queryId, status: 'pending' },
        { isPolling: true }
      ),
    chatTurnCompleted: (state, action: PayloadAction<ChatTurnRef & { answer: AgentSearchResponse }>) =>
      settleActiveTurn(
        state,
        action.payload,
        { status: 'completed', answer: action.payload.answer, error: null },
        { clearPending: true }
      ),
    chatTurnCancelled: (state, action: PayloadAction<ChatTurnRef>) =>
      settleActiveTurn(
        state,
        action.payload,
        { status: 'cancelled', error: null },
        { clearPending: true, onlyIfActive: true }
      ),
    chatTurnFailed: (state, action: PayloadAction<ChatTurnRef & { error: NormalizedApiError }>) =>
      settleActiveTurn(
        state,
        action.payload,
        { status: 'failed', error: action.payload.error },
        { clearPending: true }
      ),
  },
});

export const { activateChatSession, resetChatSession, clearChatSession } = chatSlice.actions;

const { chatTurnStarted, chatTurnAccepted, chatTurnCompleted, chatTurnCancelled, chatTurnFailed } = chatSlice.actions;

interface TurnContext {
  turnRef: ChatTurnRef;
  signal: AbortSignal;
  dispatch: ChatDispatch;
  isCurrentGeneration: () => boolean;
  settleIfAborted: () => boolean;
}

const submitTurn = async (
  libraryId: string,
  query: string,
  ctx: TurnContext
): Promise<string | null> => {
  const submitRes = await submitAgentQuestion(
    { document_library_id: libraryId, query },
    { signal: ctx.signal }
  );
  if (ctx.settleIfAborted()) {
    return null;
  }
  const { query_id: queryId } = submitRes.data;
  ctx.dispatch(chatTurnAccepted({ ...ctx.turnRef, queryId }));
  return queryId;
};

const pollForAnswer = async (
  queryId: string,
  pollIntervalMs: number,
  ctx: TurnContext
): Promise<void> => {
  while (ctx.isCurrentGeneration()) {
    if (ctx.settleIfAborted()) {
      return;
    }
    const pollRes = await pollAgentResult(queryId, { signal: ctx.signal });
    if (ctx.settleIfAborted()) {
      return;
    }
    if (pollRes.status === 200) {
      ctx.dispatch(
        chatTurnCompleted({
          ...ctx.turnRef,
          answer: pollRes.data as AgentSearchResponse,
        })
      );
      return;
    }
    if (pollIntervalMs > 0) {
      await delayWithAbort(pollIntervalMs, ctx.signal);
    }
  }
};

export const runAgentTurn = createAsyncThunk<
  void,
  RunAgentTurnArgs,
  { state: SliceState }
>(
  'documentAssets/runAgentTurn',
  async (
    { principalKey, libraryId, query, pollIntervalMs = DEFAULT_POLL_INTERVAL_MS },
    { dispatch, getState, signal, requestId }
  ) => {
    const trimmed = query.trim();
    if (!trimmed || signal.aborted) {
      return;
    }

    const sessionKey = buildChatSessionKey(principalKey, libraryId);
    const initialChat = getState().documentAssets.chat;
    if (initialChat.sessionKey !== sessionKey || initialChat.pendingTurnId !== null) {
      return;
    }

    const { generation } = initialChat;
    const turnRef: ChatTurnRef = { sessionKey, generation, turnId: requestId };
    dispatch(chatTurnStarted({ ...turnRef, query: trimmed }));

    const isCurrentGeneration = (): boolean =>
      isActiveChatGeneration(getState().documentAssets.chat, sessionKey, generation);
    const onAbort = (): void => {
      if (isCurrentGeneration()) {
        dispatch(chatTurnCancelled(turnRef));
      }
    };
    signal.addEventListener('abort', onAbort, { once: true });

    const settleIfAborted = (): boolean => {
      if (!isCurrentGeneration()) {
        return true;
      }
      if (signal.aborted) {
        dispatch(chatTurnCancelled(turnRef));
        return true;
      }
      return false;
    };

    const ctx: TurnContext = { turnRef, signal, dispatch, isCurrentGeneration, settleIfAborted };

    try {
      const queryId = await submitTurn(libraryId, trimmed, ctx);
      if (queryId === null) {
        return;
      }
      await pollForAnswer(queryId, pollIntervalMs, ctx);
    } catch (error) {
      if (!isCurrentGeneration()) {
        return;
      }
      if (isAbortError(error) || signal.aborted) {
        dispatch(chatTurnCancelled(turnRef));
        return;
      }
      dispatch(chatTurnFailed({ ...turnRef, error: normalizeApiError(error) }));
    } finally {
      signal.removeEventListener('abort', onAbort);
    }
  }
);

export const selectChatSession = (state: SliceState): ChatSessionState => state.documentAssets.chat;

export const chatReducer = chatSlice.reducer;
