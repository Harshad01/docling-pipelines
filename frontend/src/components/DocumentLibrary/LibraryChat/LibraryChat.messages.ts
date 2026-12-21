import { defineMessages } from 'react-intl';

export const messages = defineMessages({
  heading: {
    id: 'src.components.DocumentLibrary.LibraryChat.heading',
    defaultMessage: 'Library chat',
  },
  sessionNotice: {
    id: 'src.components.DocumentLibrary.LibraryChat.sessionNotice',
    defaultMessage:
      'Each question is independent and kept in memory only. Leaving Chat, starting a new session, changing identity, or reloading stops local polling and clears turns, and does not cancel server work.',
  },
  emptyLibrary: {
    id: 'src.components.DocumentLibrary.LibraryChat.emptyLibrary',
    defaultMessage: 'There are no document sets in this library to query.',
  },
  emptyTranscript: {
    id: 'src.components.DocumentLibrary.LibraryChat.emptyTranscript',
    defaultMessage: 'Ask a question about the document sets in this library.',
  },
  composerLabel: {
    id: 'src.components.DocumentLibrary.LibraryChat.composerLabel',
    defaultMessage: 'Ask a question',
  },
  composerPlaceholder: {
    id: 'src.components.DocumentLibrary.LibraryChat.composerPlaceholder',
    defaultMessage: 'Enter a question about this document library',
  },
  sendButton: {
    id: 'src.components.DocumentLibrary.LibraryChat.sendButton',
    defaultMessage: 'Send',
  },
  newSessionButton: {
    id: 'src.components.DocumentLibrary.LibraryChat.newSessionButton',
    defaultMessage: 'New session',
  },
  retryButton: {
    id: 'src.components.DocumentLibrary.LibraryChat.retryButton',
    defaultMessage: 'Retry',
  },
  submitAgainButton: {
    id: 'src.components.DocumentLibrary.LibraryChat.submitAgainButton',
    defaultMessage: 'Submit again',
  },
  userLabel: {
    id: 'src.components.DocumentLibrary.LibraryChat.userLabel',
    defaultMessage: 'Question',
  },
  assistantLabel: {
    id: 'src.components.DocumentLibrary.LibraryChat.assistantLabel',
    defaultMessage: 'Answer',
  },
  submittingStatus: {
    id: 'src.components.DocumentLibrary.LibraryChat.submittingStatus',
    defaultMessage: 'Submitting question...',
  },
  pollingStatus: {
    id: 'src.components.DocumentLibrary.LibraryChat.pollingStatus',
    defaultMessage: 'Waiting for answer...',
  },
  answerReadyAnnouncement: {
    id: 'src.components.DocumentLibrary.LibraryChat.answerReadyAnnouncement',
    defaultMessage: 'Answer ready.',
  },
  errorAnnouncement: {
    id: 'src.components.DocumentLibrary.LibraryChat.errorAnnouncement',
    defaultMessage: 'Question failed.',
  },
  cancelledStatus: {
    id: 'src.components.DocumentLibrary.LibraryChat.cancelledStatus',
    defaultMessage: 'Stopped waiting for this answer. Server work may still finish.',
  },
  noAnswerState: {
    id: 'src.components.DocumentLibrary.LibraryChat.noAnswerState',
    defaultMessage: 'No answer or supporting evidence was returned.',
  },
  evidenceOnlyState: {
    id: 'src.components.DocumentLibrary.LibraryChat.evidenceOnlyState',
    defaultMessage: 'Answer text is unavailable.',
  },
  incompleteTitle: {
    id: 'src.components.DocumentLibrary.LibraryChat.incompleteTitle',
    defaultMessage: 'Incomplete results',
  },
  incompleteSubtitle: {
    id: 'src.components.DocumentLibrary.LibraryChat.incompleteSubtitle',
    defaultMessage: 'Some sources could not be fully searched.',
  },
  incompleteReasonsLabel: {
    id: 'src.components.DocumentLibrary.LibraryChat.incompleteReasonsLabel',
    defaultMessage: 'Reasons',
  },
  reasonResultLimit: {
    id: 'src.components.DocumentLibrary.LibraryChat.reasonResultLimit',
    defaultMessage: 'Result limit reached',
  },
  reasonFanoutLimit: {
    id: 'src.components.DocumentLibrary.LibraryChat.reasonFanoutLimit',
    defaultMessage: 'Graph traversal fan-out limit reached',
  },
  reasonCandidateLimit: {
    id: 'src.components.DocumentLibrary.LibraryChat.reasonCandidateLimit',
    defaultMessage: 'Candidate limit reached',
  },
  reasonOutputLimit: {
    id: 'src.components.DocumentLibrary.LibraryChat.reasonOutputLimit',
    defaultMessage: 'Output limit reached',
  },
  reasonDeadline: {
    id: 'src.components.DocumentLibrary.LibraryChat.reasonDeadline',
    defaultMessage: 'Search deadline reached',
  },
  reasonUnavailable: {
    id: 'src.components.DocumentLibrary.LibraryChat.reasonUnavailable',
    defaultMessage: 'Graph source unavailable',
  },
  reasonSourceUnavailable: {
    id: 'src.components.DocumentLibrary.LibraryChat.reasonSourceUnavailable',
    defaultMessage: 'Source content unavailable',
  },
  reasonUnknown: {
    id: 'src.components.DocumentLibrary.LibraryChat.reasonUnknown',
    defaultMessage: 'Partial search limit reached ({code})',
  },
  signInRequiredTitle: {
    id: 'src.components.DocumentLibrary.LibraryChat.signInRequiredTitle',
    defaultMessage: 'Sign in required',
  },
  signInRequiredSubtitle: {
    id: 'src.components.DocumentLibrary.LibraryChat.signInRequiredSubtitle',
    defaultMessage: 'Sign in to ask questions about this document library.',
  },
  accessDeniedTitle: {
    id: 'src.components.DocumentLibrary.LibraryChat.accessDeniedTitle',
    defaultMessage: 'Access denied',
  },
  accessDeniedSubtitle: {
    id: 'src.components.DocumentLibrary.LibraryChat.accessDeniedSubtitle',
    defaultMessage: 'You do not have permission to query this document library.',
  },
  validationErrorTitle: {
    id: 'src.components.DocumentLibrary.LibraryChat.validationErrorTitle',
    defaultMessage: 'Invalid question',
  },
  resultExpiredTitle: {
    id: 'src.components.DocumentLibrary.LibraryChat.resultExpiredTitle',
    defaultMessage: 'Result unavailable',
  },
  resultExpiredSubtitle: {
    id: 'src.components.DocumentLibrary.LibraryChat.resultExpiredSubtitle',
    defaultMessage: 'The result is unavailable or expired. Submit the question again to start a new search.',
  },
  serviceDisabledTitle: {
    id: 'src.components.DocumentLibrary.LibraryChat.serviceDisabledTitle',
    defaultMessage: 'Service unavailable',
  },
  serviceDisabledSubtitle: {
    id: 'src.components.DocumentLibrary.LibraryChat.serviceDisabledSubtitle',
    defaultMessage: 'Chat service is currently unavailable.',
  },
  serviceBusyTitle: {
    id: 'src.components.DocumentLibrary.LibraryChat.serviceBusyTitle',
    defaultMessage: 'Service busy',
  },
  serviceBusySubtitle: {
    id: 'src.components.DocumentLibrary.LibraryChat.serviceBusySubtitle',
    defaultMessage: 'Chat service is currently busy. Please try again.',
  },
  serverErrorTitle: {
    id: 'src.components.DocumentLibrary.LibraryChat.serverErrorTitle',
    defaultMessage: 'Request failed',
  },
});
