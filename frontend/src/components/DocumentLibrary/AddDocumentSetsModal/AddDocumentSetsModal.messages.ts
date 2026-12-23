import { defineMessages } from 'react-intl';

export const messages = defineMessages({
  heading: {
    id: 'src.components.DocumentLibrary.AddDocumentSetsModal.heading',
    defaultMessage: 'Add document sets',
  },
  primaryButton: {
    id: 'src.components.DocumentLibrary.AddDocumentSetsModal.primaryButton',
    defaultMessage: 'Add',
  },
  cancelButton: {
    id: 'src.components.DocumentLibrary.AddDocumentSetsModal.cancelButton',
    defaultMessage: 'Cancel',
  },
  loading: {
    id: 'src.components.DocumentLibrary.AddDocumentSetsModal.loading',
    defaultMessage: 'Loading eligible document sets...',
  },
  noEligible: {
    id: 'src.components.DocumentLibrary.AddDocumentSetsModal.noEligible',
    defaultMessage: 'No eligible document sets found in this project.',
  },
  allOnPageAdded: {
    id: 'src.components.DocumentLibrary.AddDocumentSetsModal.allOnPageAdded',
    defaultMessage: 'All document sets on this page are already in this library.',
  },
  loadError: {
    id: 'src.components.DocumentLibrary.AddDocumentSetsModal.loadError',
    defaultMessage: 'Failed to load eligible document sets',
  },
  addErrorTitle: {
    id: 'src.components.DocumentLibrary.AddDocumentSetsModal.addErrorTitle',
    defaultMessage: 'Failed to add document sets',
  },
  selectionListLabel: {
    id: 'src.components.DocumentLibrary.AddDocumentSetsModal.selectionListLabel',
    defaultMessage: 'Eligible document sets',
  },
});
