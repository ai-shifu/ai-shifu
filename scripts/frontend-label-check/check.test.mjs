import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';
import { scan } from './check.mts';
import manifest from './package.json' with { type: 'json' };
import lock from './package-lock.json' with { type: 'json' };

function fixture(files, packages) {
  const root = mkdtempSync(path.join(tmpdir(), 'label-check-'));
  try {
    for (const [name, content] of Object.entries(files))
      writeFileSync(path.join(root, name), content);
    return scan(
      Object.keys(files).map(name => path.join(root, name)),
      {
        jsx: ts.JsxEmit.Preserve,
        moduleResolution: ts.ModuleResolutionKind.Bundler,
        module: ts.ModuleKind.ESNext,
        target: ts.ScriptTarget.ES2022,
      },
      packages,
    );
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
}

test('the installed compiler is the exact release declared and locked', () => {
  assert.equal(manifest.dependencies.typescript, '5.8.3');
  assert.equal(lock.packages['node_modules/typescript'].version, '5.8.3');
  assert.equal(ts.version, '5.8.3');
});

test('the CLI reports a helper-only wording bypass at the helper and unchanged button', t => {
  const project = mkdtempSync(path.join(tmpdir(), 'label-check-project-'));
  t.after(() => rmSync(project, { recursive: true, force: true }));
  const web = path.join(project, 'src', 'web');
  const i18n = path.join(project, 'src', 'i18n');
  mkdirSync(path.join(web, 'src'), { recursive: true });
  writeFileSync(
    path.join(web, 'package.json'),
    JSON.stringify({ dependencies: { 'react-i18next': '*' } }),
  );
  writeFileSync(
    path.join(web, 'tsconfig.json'),
    JSON.stringify({
      compilerOptions: {
        jsx: 'preserve',
        moduleResolution: 'bundler',
        module: 'esnext',
      },
    }),
  );
  writeFileSync(
    path.join(web, 'src', 'Page.tsx'),
    [
      "import { getModeLabel } from './labels';",
      "import { useTranslation } from 'react-i18next';",
      'export function ReadingMode({ mode }) {',
      '  const { t } = useTranslation();',
      "  console.log('Checking learning mode');",
      '  return <button>{getModeLabel(mode, t)}</button>;',
      '}',
    ].join('\n'),
  );
  function writeCatalog(locale, listen) {
    const directory = path.join(i18n, locale);
    mkdirSync(directory, { recursive: true });
    writeFileSync(
      path.join(directory, 'actions.json'),
      JSON.stringify({ listen }),
    );
  }
  writeCatalog('en-US', 'Listen');
  writeCatalog('zh-CN', '聆听');

  const helper = path.join(web, 'src', 'labels.ts');
  const translated = [
    'export function getModeLabel(mode, translate) {',
    "  if (mode === 'listen') return translate('actions.listen');",
    "  return translate('actions.read');",
    '}',
  ].join('\n');
  function run() {
    const entry = fileURLToPath(new URL('./cli.mjs', import.meta.url));
    const result = spawnSync(process.execPath, [entry, '--root', web], {
      encoding: 'utf8',
      timeout: 10_000,
    });
    assert.ifError(result.error);
    assert.equal(result.status, 0, result.stderr);
    assert.match(result.stderr, /TypeScript 5\.8\.3 \| 2 files \|/);
    return result.stdout.trim();
  }

  writeFileSync(helper, translated);
  assert.equal(run(), '');
  writeCatalog('en-US', '聆听');
  assert.equal(run(), '');

  writeFileSync(
    helper,
    translated.replace("translate('actions.listen')", "'Listen'"),
  );
  assert.equal(
    run(),
    'src/Page.tsx:6:19 visible text literal "Listen" from src/labels.ts:2:33',
  );
  writeFileSync(helper, translated);
  assert.equal(run(), '');
});

test('an unchanged accessible button traces through a renamed re-export and helper argument', () => {
  const files = {
    'Page.tsx': `import { caption } from './copy';
      import { useTranslation } from 'react-i18next';
      const quotes = /["]/g;
      export function Page() {
        const {t: translate} = useTranslation();
        return <Panel action={<button aria-label={caption(translate)}>Save changes</button>}/>;
      }`,
    'copy.ts': "export {getCaption as caption} from './labels';",
    'labels.ts':
      "export function getCaption(localize) { return localize('actions.save'); }",
  };
  assert.deepEqual(
    fixture(files).map(f => f.wording),
    ['Save changes'],
  );
  const changed = fixture({
    ...files,
    'labels.ts': "export function getCaption(localize) { return 'Save'; }",
  });
  assert.deepEqual(
    changed.map(f => [f.kind, f.wording]),
    [
      ['literal', 'Save'],
      ['literal', 'Save changes'],
    ],
  );
  assert.equal(path.basename(changed[0].usage.file), 'Page.tsx');
  assert.equal(path.basename(changed[0].origin.file), 'labels.ts');
});

test('presented text includes toast and dialog fallbacks, excludes developer logs and keys', () => {
  const found = fixture({
    'view.tsx': `
    const mode = 'teacher';
    const answer = mode === 'teacher' ? 'Save' : 'Edit';
    toast({ title: answer, description: data.name || 'Unknown' });
    window.confirm('Really save?');
    console.log('Internal');
    const view = <span>{data['propertyKey']}{count} students {count}</span>;
  `,
  });
  assert.deepEqual(
    found.filter(f => f.kind === 'literal').map(f => f.wording),
    ['Save', 'Edit', 'Unknown', 'Really save?', 'students'],
  );
});

test('a local helper named t and a recursive helper earn no translation exemption', () => {
  const found = fixture({
    'view.tsx': `
    function t(key) { return "Save draft"; }
    function cycle() { return cycle(); }
    const view = <button>{t('pretend')}{cycle()}</button>;
  `,
  });
  assert.deepEqual(
    found.map(f => [f.kind, f.wording]),
    [
      ['literal', 'Save draft'],
      ['unresolved', 'recursive value'],
    ],
  );
});

test('invalid TSX and a missing source file fail the scan', () => {
  assert.throws(() => fixture({ 'bad.tsx': 'const x = <button>' }), /bad\.tsx/);
  assert.throws(
    () => scan(['/not-present/missing-label-fixture.tsx'], {}),
    /Could not read/,
  );
});

test('library defaults pass; caller-owned labels and fallbacks are traced', () => {
  const files = {
    'view.tsx': `import {labels, getLabel as label, Control} from '@vendor/ui/controls';
      import {useTranslation} from 'react-i18next';
      function View() {
        const {t} = useTranslation();
        const override = 'Scroll down';
        const settings = { submitLabel: 'Submit', placement: 'bottom' };
        return <><Control/><Control ariaLabel={t('scroll')} />
          <Control ariaLabel={override} {...settings} />
          <Control labels={{ labelNext: () => 'Next month', labelPrevious: () => t('previous') }}/>
          <Control>App caption</Control>
          <button title={labels.today}>{label() ?? 'Today'}</button></>;
      }`,
  };
  assert.deepEqual(
    fixture(files, new Set(['@vendor/ui'])).map(f => [f.kind, f.wording]),
    [
      ['literal', 'Scroll down'],
      ['literal', 'Submit'],
      ['literal', 'Next month'],
      ['literal', 'App caption'],
      ['literal', 'Today'],
    ],
  );
});

test('an opaque library call with app input remains unresolved', () => {
  const files = {
    'view.tsx': `import {format} from 'vendor-ui';
      const value = <button>{format('Save')}</button>;`,
  };
  assert.deepEqual(
    fixture(files, new Set(['vendor-ui'])).map(f => [f.kind, f.wording]),
    [['unresolved', 'format()']],
  );
});
