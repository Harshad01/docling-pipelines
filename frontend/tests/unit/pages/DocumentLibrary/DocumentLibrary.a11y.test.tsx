import fs from 'node:fs';
import path from 'node:path';
import { describe, expect, it } from 'vitest';
import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Routes, Route } from 'react-router-dom';
import { http, HttpResponse } from 'msw';
import { renderWithProviders } from '../../../utils/renderWithProviders';
import { DocumentLibrary } from '@/pages/DocumentLibrary';
import { server } from '../../../mocks/server';
import {
  agentGraphOnlyFixture,
  agentMixedPartialFixture,
  libraryFixture,
  libraryMemberFixture,
} from '../../../mocks/fixtures/documentAssets.fixture';

const SCSS_ROOTS = [
  'src/pages/DocumentLibrary',
  'src/pages/DocumentSet',
  'src/components/DocumentLibrary',
  'src/components/DocumentSet',
  'src/components/ProjectDetail/DocumentLibrariesSection',
];

function collectScssFiles(dir: string): string[] {
  const entries = fs.readdirSync(dir, { withFileTypes: true });
  const files: string[] = [];
  for (const entry of entries) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      files.push(...collectScssFiles(full));
    } else if (entry.name.endsWith('.module.scss')) {
      files.push(full);
    }
  }
  return files;
}

describe('Document asset pages tokens, localization, and accessibility', () => {
  it('uses Carbon theme tokens without literal hex, rgb, hsl, or px spacing values in SCSS modules', () => {
    const scssFiles = SCSS_ROOTS.flatMap((rel) => collectScssFiles(path.resolve(process.cwd(), rel)));
    expect(scssFiles.length).toBeGreaterThanOrEqual(10);

    const forbidden = /#[0-9a-fA-F]{3,8}|\brgb\(|\bhsl\(|(?:^|[\s;])(?:padding|margin|gap|font-size|outline(?:-offset)?|border-radius|width|height|top|left|right|bottom):[^;]*\d+px/m;
    for (const file of scssFiles) {
      const content = fs.readFileSync(file, 'utf8');
      expect(content, `Non-token CSS value in ${path.basename(file)}`).not.toMatch(forbidden);
      expect(content, `Missing Carbon theme import in ${path.basename(file)}`).toContain("@use '@carbon/react/scss/theme'");
    }
  });

  it('defines visible focus treatments using the Carbon focus token on interactive links', () => {
    const linkModules = [
      'src/components/DocumentLibrary/LibraryOverview/LibraryOverview.module.scss',
      'src/components/DocumentLibrary/EvidenceDisclosure/EvidenceDisclosure.module.scss',
      'src/components/ProjectDetail/DocumentLibrariesSection/DocumentLibrariesSection.module.scss',
    ];
    for (const rel of linkModules) {
      const content = fs.readFileSync(path.resolve(process.cwd(), rel), 'utf8');
      expect(content, rel).toContain(':focus-visible');
      expect(content, rel).toContain('$focus');
    }
  });

  it('supports arrow-key tab navigation, live announcements, semantic tables, and unique heading IDs across turns', async () => {
    const user = userEvent.setup();
    let call = 0;

    server.use(
      http.get('/api/document-libraries/lib-1', () => HttpResponse.json(libraryFixture())),
      http.get('/api/document-libraries/lib-1/document-sets', () =>
        HttpResponse.json({ document_sets: [libraryMemberFixture()] })
      ),
      http.post('/api/retrieval/agent/search', () => {
        call += 1;
        return HttpResponse.json({ query_id: `q-${call}`, status: 'pending' }, { status: 202 });
      }),
      http.get('/api/retrieval/agent/search/result/:queryId', ({ params }) => {
        if (params.queryId === 'q-1') {
          return HttpResponse.json(agentMixedPartialFixture({
            additional_info: {
              ...agentMixedPartialFixture().additional_info,
              graph_evidence: agentGraphOnlyFixture().additional_info.graph_evidence,
            },
          }));
        }
        return HttpResponse.json(agentMixedPartialFixture({
          additional_info: {
            ...agentMixedPartialFixture().additional_info,
            graph_evidence: agentGraphOnlyFixture().additional_info.graph_evidence,
          },
        }));
      })
    );

    renderWithProviders(
      <Routes>
        <Route path="/document-libraries/:library_id" element={<DocumentLibrary />} />
      </Routes>,
      { initialEntries: ['/document-libraries/lib-1?project_id=proj-1'] }
    );

    expect(await screen.findByRole('heading', { name: 'Support Library' })).toBeInTheDocument();

    const overviewTab = screen.getByRole('tab', { name: 'Overview' });
    const chatTab = screen.getByRole('tab', { name: 'Chat' });
    await user.click(overviewTab);
    await user.keyboard('{ArrowRight}');
    expect(chatTab).toHaveAttribute('aria-selected', 'true');

    // Submit two turns with both vector and graph evidence to verify unique heading IDs.
    const composer = screen.getByRole('textbox', { name: /Ask a question/i });
    const sendButton = screen.getByRole('button', { name: 'Send' });

    await user.type(composer, 'First question');
    await user.click(sendButton);
    await screen.findAllByText('Two clauses mention termination; the path search was cut short.');

    await user.type(composer, 'Second question');
    await user.click(sendButton);
    expect(await screen.findAllByText('Two clauses mention termination; the path search was cut short.')).toHaveLength(2);

    const liveRegion = screen.getByText('Answer ready.');
    expect(liveRegion).toHaveAttribute('aria-live', 'polite');
    expect(liveRegion).toHaveAttribute('aria-atomic', 'true');

    const sourceToggles = screen.getAllByRole('button', { name: /Sources/i });
    await user.click(sourceToggles[0]!);
    await user.click(sourceToggles[1]!);

    const vectorRegions = screen.getAllByRole('region', { name: 'Vector results' });
    expect(vectorRegions).toHaveLength(2);
    const ids = vectorRegions.map((el) => el.getAttribute('aria-labelledby'));
    expect(new Set(ids).size).toBe(2);

    const table = within(vectorRegions[0]!).getByRole('table');
    const colHeaders = within(table).getAllByRole('columnheader');
    expect(colHeaders.map((th) => th.textContent)).toEqual(['Document ID', 'Score', 'Excerpt']);
    for (const th of colHeaders) {
      expect(th).toHaveAttribute('scope', 'col');
    }

    // ArrowLeft returns cleanly to Overview.
    await user.click(chatTab);
    await user.keyboard('{ArrowLeft}');
    expect(overviewTab).toHaveAttribute('aria-selected', 'true');
  });

  it('renders cleanly under dark and white Carbon theme classes', async () => {
    server.use(
      http.get('/api/document-libraries/lib-1', () => HttpResponse.json(libraryFixture())),
      http.get('/api/document-libraries/lib-1/document-sets', () =>
        HttpResponse.json({ document_sets: [libraryMemberFixture()] })
      )
    );

    localStorage.setItem('docpipe-theme', 'g100');
    const { unmount } = renderWithProviders(
      <Routes>
        <Route path="/document-libraries/:library_id" element={<DocumentLibrary />} />
      </Routes>,
      { initialEntries: ['/document-libraries/lib-1?project_id=proj-1'] }
    );
    expect(await screen.findByRole('heading', { name: 'Support Library' })).toBeInTheDocument();
    unmount();

    localStorage.setItem('docpipe-theme', 'white');
    renderWithProviders(
      <Routes>
        <Route path="/document-libraries/:library_id" element={<DocumentLibrary />} />
      </Routes>,
      { initialEntries: ['/document-libraries/lib-1?project_id=proj-1'] }
    );
    expect(await screen.findByRole('heading', { name: 'Support Library' })).toBeInTheDocument();
    localStorage.removeItem('docpipe-theme');
  });
});
