import { defineMessages } from 'react-intl';

export const messages = defineMessages({
  heading: {
    id: 'src.components.DocumentSet.ContainingLibrariesSection.heading',
    defaultMessage: 'Containing libraries',
  },
  empty: {
    id: 'src.components.DocumentSet.ContainingLibrariesSection.empty',
    defaultMessage: 'Not included in any document libraries.',
  },
  loading: {
    id: 'src.components.DocumentSet.ContainingLibrariesSection.loading',
    defaultMessage: 'Loading containing libraries...',
  },
  errorTitle: {
    id: 'src.components.DocumentSet.ContainingLibrariesSection.errorTitle',
    defaultMessage: 'Failed to load containing libraries',
  },
});
