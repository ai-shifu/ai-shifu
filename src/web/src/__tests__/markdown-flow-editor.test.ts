import { execFileSync } from 'node:child_process';
import path from 'node:path';

describe('installed MarkdownFlow editor integration', () => {
  it.each(['esm', 'cjs'])(
    'loads the %s editor with course authoring props and editable questions',
    format => {
      const appRoot = path.resolve(__dirname, '../..');
      // A native process exercises package exports without Jest's editor or i18n mocks.
      const output = execFileSync(
        process.execPath,
        [
          '-e',
          String.raw`
          const assert = require('node:assert/strict');
          const { createRequire } = require('node:module');
          const React = require('react');
          const { JSDOM } = createRequire(require.resolve('jest-environment-jsdom'))('jsdom');
          const dom = new JSDOM('<!doctype html><html><body></body></html>', {
            pretendToBeVisual: true,
          });
          for (const key of [
            'document', 'window', 'Window', 'navigator', 'Node', 'Element', 'HTMLElement',
            'MutationObserver', 'getComputedStyle',
          ]) {
            Object.defineProperty(globalThis, key, {
              configurable: true,
              writable: true,
              value: key === 'window' ? dom.window : dom.window[key],
            });
          }
          globalThis.requestAnimationFrame = dom.window.requestAnimationFrame.bind(dom.window);
          globalThis.cancelAnimationFrame = dom.window.cancelAnimationFrame.bind(dom.window);
          // JSDOM omits Range geometry used when CodeMirror measures edited selections.
          const emptyRect = dom.window.document.createElement('span').getBoundingClientRect();
          dom.window.Range.prototype.getClientRects ??= () => [];
          dom.window.Range.prototype.getBoundingClientRect ??= () => emptyRect;

          (async () => {
            const { act, cleanup, render, waitFor } = require('@testing-library/react');
            try {
              const { MarkdownFlowEditor } = process.argv[1] === 'esm'
                ? await import('markdown-flow-ui/editor')
                : require('markdown-flow-ui/editor');
              const updates = [];
              let editorApi;
              const props = {
                content: '# Course\n\n?[{{ What is your name? }}...Name]\n\n?[%{{ Which path? }}A|B]',
                editMode: 'quickEdit',
                locale: 'en-US',
                lang: '',
                disabled: false,
                uploadProps: { action: '/api/shifu/upfile' },
                onChange: value => updates.push(value),
                onReady: api => { editorApi = api; },
              };
              const { container, getByRole, rerender } = render(
                React.createElement(MarkdownFlowEditor, props),
              );
              const editorText = () => container.querySelector('.cm-content')?.textContent;
              assert.ok(container.querySelector('.cm-editor'));
              assert.ok(editorText()?.includes('?[{{ What is your name? }}...Name]'));
              assert.ok(editorText()?.includes('?[%{{ Which path? }}A|B]'));
              assert.equal(getByRole('button', { name: 'Insert image' }).disabled, false);
              assert.equal(getByRole('button', { name: 'Insert video' }).disabled, false);

              rerender(React.createElement(MarkdownFlowEditor, {
                ...props,
                content: 'Greet the learner by name.\n\n?[%{{ Ready? }}Yes|No]',
              }));
              assert.ok(editorText()?.includes('Greet the learner by name.'));
              assert.ok(editorText()?.includes('?[%{{ Ready? }}Yes|No]'));
              await waitFor(() => assert.equal(
                editorApi?.getContent(),
                'Greet the learner by name.\n\n?[%{{ Ready? }}Yes|No]',
              ));
              updates.length = 0;
              await act(async () => {
                editorApi.insertTextAtCursor('?[{{ What is your goal? }}...Goal]');
              });
              await waitFor(() => {
                assert.ok(updates.length > 0);
                assert.equal(updates.at(-1), editorApi.getContent());
                assert.ok(updates.at(-1).includes('?[{{ What is your goal? }}...Goal]'));
              });
              assert.ok(editorText()?.includes('?[{{ What is your goal? }}...Goal]'));
              console.log('Installed editor preserves course authoring integration');
            } finally {
              cleanup();
              dom.window.close();
            }
          })().catch(error => { console.error(error); process.exitCode = 1; });
        `,
          format,
        ],
        { cwd: appRoot, encoding: 'utf8', timeout: 20_000 },
      );
      expect(output).toContain(
        'Installed editor preserves course authoring integration',
      );
    },
    25_000,
  );
});
