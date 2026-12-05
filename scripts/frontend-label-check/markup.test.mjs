import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

const cli = fileURLToPath(new URL('./cli.mjs', import.meta.url));

function project(t, files) {
  const root = mkdtempSync(path.join(tmpdir(), 'label-check-markup-'));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  writeFileSync(
    path.join(root, 'package.json'),
    JSON.stringify({ dependencies: { react: '*', 'react-i18next': '*' } }),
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
  function write(name, source) {
    const file = path.join(root, 'src', name);
    mkdirSync(path.dirname(file), { recursive: true });
    writeFileSync(file, source);
  }
  for (const [name, source] of Object.entries(files)) write(name, source);
  function check() {
    const result = spawnSync(process.execPath, [cli, '--root', root], {
      encoding: 'utf8',
    });
    assert.equal(result.status, 0, result.stderr);
    return result.stdout.trim().split('\n').filter(Boolean);
  }
  return { check, write };
}

test('the CLI reports a generated image description at the HTML insertion and original label', t => {
  const source = [
    "import { useTranslation } from 'react-i18next';",
    'export function Page() {',
    '  const { t } = useTranslation();',
    '  const markup = `<img src="${icon}" alt="Ask a question"><span>${t("chat.ask")}</span>`;',
    '  return <div dangerouslySetInnerHTML={{ __html: markup }} />;',
    '}',
  ];
  const { check, write } = project(t, { 'Page.tsx': source.join('\n') });

  assert.deepEqual(check(), [
    'src/Page.tsx:5:' +
      (source[4].indexOf('markup') + 1) +
      ' HTML alt literal "Ask a question" from src/Page.tsx:4:' +
      (source[3].indexOf('Ask a question') + 1),
  ]);

  source[3] = source[3].replace(
    'Ask a question',
    '${t("chat.askDescription")}',
  );
  write('Page.tsx', source.join('\n'));
  assert.deepEqual(check(), []);
});

test('the CLI traces memoized lesson markup at the projection that inserts the button', t => {
  const lesson = 'app/c/[[...id]]/components/chat/';
  const source = [
    "import { useMemo as memo } from 'react';",
    "import { useTranslation } from 'react-i18next';",
    "import { projectReadModeItems as project, projectListenModeItems } from './chat-ui-mode-projection';",
    'export function LessonConversation() {',
    '  const { t } = useTranslation();',
    '  console.log(`<img alt="Debug image">`);',
    '  const askButtonMarkup = memo(() =>',
    '    `<custom-button-after-content><img src="${icon}" ALT="Ask &amp; learn" data-note=">" /><span>${t("chat.ask")}</span></custom-button-after-content>`,',
    '    [t]);',
    '  projectListenModeItems({ askButtonMarkup });',
    '  return project({ askButtonMarkup });',
    '}',
  ];
  const { check } = project(t, {
    [lesson + 'LessonConversation.tsx']: source.join('\n'),
    [lesson + 'chat-ui-mode-projection.ts']: [
      'export function projectReadModeItems({ askButtonMarkup }) {',
      '  return syncCustomButtonAfterContent({ buttonMarkup: askButtonMarkup, shouldShowButton: true });',
      '}',
      'export function projectListenModeItems({ askButtonMarkup }) {',
      '  return syncCustomButtonAfterContent({ buttonMarkup: askButtonMarkup, shouldShowButton: false });',
      '}',
    ].join('\n'),
    'Unrelated.tsx': [
      'function projectReadModeItems({ askButtonMarkup }) {',
      '  console.log(askButtonMarkup);',
      '}',
      'projectReadModeItems({ askButtonMarkup: `<img alt="Unused image">` });',
    ].join('\n'),
  });
  const page = 'src/' + lesson + 'LessonConversation.tsx';

  assert.deepEqual(check(), [
    page +
      ':11:' +
      (source[10].indexOf('askButtonMarkup') + 1) +
      ' HTML alt literal "Ask & learn" from ' +
      page +
      ':8:' +
      (source[7].indexOf('Ask &amp; learn') + 1),
  ]);
});

test('the CLI checks rendered HTML text and ignores URLs, scripts and comments', t => {
  const source = [
    "import { useTranslation } from 'react-i18next';",
    'export function Page() {',
    '  const { t } = useTranslation();',
    '  const url = "External help URL";',
    '  const html = `<a href="${url}">${t("start")} Show details ${t("end")}</a>',
    '    <!-- Unused comment --><script>const name = "Debug information";</script>`;',
    '  return <div dangerouslySetInnerHTML={{ __html: html }} />;',
    '}',
  ];
  const { check } = project(t, { 'Page.tsx': source.join('\n') });

  assert.deepEqual(check(), [
    'src/Page.tsx:7:' +
      (source[6].indexOf('html }') + 1) +
      ' HTML visible text literal "Show details" from src/Page.tsx:5:' +
      (source[4].indexOf('Show details') + 1),
  ]);
});

test('the CLI checks nested JSX and text after regular expressions and generic arrows', t => {
  const source = [
    "import { useTranslation } from 'react-i18next';",
    'const quoted = /["\']/g;',
    'const identity = <T,>(value: T) => value;',
    'export function Page() {',
    '  const { t } = useTranslation();',
    '  const lookup = { "Internal lookup key": true };',
    '  if (identity(lookup["Internal lookup key"])) console.log(quoted);',
    '  return (',
    '    <Dialog action={<button aria-label="Confirm details">',
    '      {t("action.confirm")} {/* both " and \' are valid in this comment */}',
    "      You're set {t('action.continue')}",
    '      <img alt={"Preview image"} />',
    '    </button>}>',
    '      <span>{t("dialog.body")}</span>',
    '    </Dialog>',
    '  );',
    '}',
  ];
  const { check } = project(t, { 'Page.tsx': source.join('\n') });

  assert.deepEqual(check(), [
    'src/Page.tsx:9:40 aria-label literal "Confirm details" from src/Page.tsx:9:40',
    'src/Page.tsx:11:7 visible text literal "You\'re set" from src/Page.tsx:11:7',
    'src/Page.tsx:12:17 alt literal "Preview image" from src/Page.tsx:12:17',
  ]);
});
