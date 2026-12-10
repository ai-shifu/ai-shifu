import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

function project(t, files) {
  const root = mkdtempSync(path.join(tmpdir(), 'frontend-label-provider-'));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  mkdirSync(path.join(root, 'src'));
  writeFileSync(
    path.join(root, 'package.json'),
    JSON.stringify({
      dependencies: { 'react-i18next': '*', 'markdown-flow-ui': '*' },
    }),
  );
  writeFileSync(
    path.join(root, 'tsconfig.json'),
    JSON.stringify({
      compilerOptions: {
        jsx: 'preserve',
        moduleResolution: 'bundler',
        module: 'esnext',
      },
    }),
  );
  function write(file, contents) {
    writeFileSync(path.join(root, 'src', file), contents);
  }
  for (const [file, contents] of Object.entries(files)) write(file, contents);
  return {
    write,
    check() {
      const entry = fileURLToPath(new URL('./cli.mjs', import.meta.url));
      const result = spawnSync(process.execPath, [entry, '--root', root], {
        encoding: 'utf8',
        timeout: 10_000,
      });
      assert.ifError(result.error);
      assert.equal(result.status, 0, result.stderr);
      return result.stdout.trim().split('\n').filter(Boolean);
    },
  };
}

test('renaming and re-exporting a library control preserves wording ownership', t => {
  const app = project(t, {
    'controls.ts': [
      "export { ScrollToBottomControl as ScrollControl } from 'markdown-flow-ui/scroll';",
      "export { defaultScrollLabel, getScrollLabel } from 'markdown-flow-ui/scroll';",
    ].join('\n'),
    'Page.tsx': [
      "import { ScrollControl, defaultScrollLabel, getScrollLabel } from './controls';",
      'const label = defaultScrollLabel;',
      'export const view = (',
      '  <>',
      '    <ScrollControl />',
      '    <ScrollControl ariaLabel={label} />',
      '    <ScrollControl ariaLabel={getScrollLabel()} />',
      '    <ScrollControl ariaLabel="Scroll to latest" />',
      '    <ScrollControl ariaLabel={getScrollLabel("scroll")} />',
      '  </>',
      ');',
    ].join('\n'),
  });
  assert.deepEqual(app.check(), [
    'src/Page.tsx:8:30 ariaLabel literal "Scroll to latest" from src/Page.tsx:8:30',
    'src/Page.tsx:9:31 ariaLabel unresolved "getScrollLabel()" from src/Page.tsx:9:31',
  ]);
});

test('a local wrapper forwards application label maps and spread props to a library control', t => {
  const app = project(t, {
    'Wrapper.tsx': [
      "import { ScrollToBottomControl as Control } from 'markdown-flow-ui/scroll';",
      'export const WithProps = props => <Control {...props} />;',
      'export const WithLabels = ({ labels }) => <Control labels={labels} />;',
    ].join('\n'),
    'Page.tsx': [
      "import { WithLabels, WithProps } from './Wrapper';",
      "import { useTranslation } from 'react-i18next';",
      'function Page() {',
      '  const { t } = useTranslation();',
      '  const overrides = { ariaLabel: "Scroll to end", placement: "bottom-center" };',
      '  const labels = { scroll: () => "Jump to the end" };',
      '  return <>',
      '    <WithProps ariaLabel={t("scroll")} />',
      '    <WithProps {...overrides} />',
      '    <WithLabels labels={labels} />',
      '  </>;',
      '}',
    ].join('\n'),
  });
  assert.deepEqual(app.check(), [
    'src/Wrapper.tsx:2:48 ariaLabel literal "Scroll to end" from src/Page.tsx:5:34',
    'src/Wrapper.tsx:3:60 labels.scroll literal "Jump to the end" from src/Page.tsx:6:34',
  ]);
});

test('the lesson scroll control traces picker labels and reports application wording at its source', t => {
  const translated = [
    "import { ScrollToBottomControl } from 'markdown-flow-ui/scroll';",
    "import { useTranslation } from 'react-i18next';",
    'export function LessonConversation({ chatRef, chatBoxBottomRef, mobileStyle }) {',
    '  const { t } = useTranslation();',
    '  return <ScrollToBottomControl',
    '    viewportRef={chatRef}',
    '    endRef={chatBoxBottomRef}',
    '    pageScrollFallback={mobileStyle ? "always" : "auto"}',
    '    followNewContent={false}',
    '    ariaLabel={t("common.core.scrollToBottom")}',
    '    placement="bottom-center"',
    '  />;',
    '}',
  ].join('\n');
  const app = project(t, { 'LessonConversation.tsx': translated });

  assert.deepEqual(app.check(), []);
  app.write(
    'LessonConversation.tsx',
    translated.replace('t("common.core.scrollToBottom")', '"Scroll to bottom"'),
  );
  assert.deepEqual(app.check(), [
    'src/LessonConversation.tsx:10:16 ariaLabel literal "Scroll to bottom" from src/LessonConversation.tsx:10:16',
  ]);

  app.write(
    'LessonConversation.tsx',
    translated.replace(
      '  />;',
      '  >{t("prompt") ?? "Jump now"}</ScrollToBottomControl>;',
    ),
  );
  assert.deepEqual(app.check(), [
    'src/LessonConversation.tsx:12:5 visible text literal "Jump now" from src/LessonConversation.tsx:12:20',
  ]);
});

test('a library prop spread through a wrapper preserves a possible application fallback', t => {
  const app = project(t, {
    'Page.tsx': [
      "import { defaults, ScrollToBottomControl } from 'markdown-flow-ui/scroll';",
      'const Wrapped = ({ ariaLabel }) => <ScrollToBottomControl ariaLabel={ariaLabel} />;',
      'export const view = <Wrapped ariaLabel="App fallback" {...defaults} />;',
    ].join('\n'),
  });

  assert.deepEqual(app.check(), [
    'src/Page.tsx:2:70 ariaLabel literal "App fallback" from src/Page.tsx:3:40',
  ]);
});
