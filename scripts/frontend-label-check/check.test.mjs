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
    for (const [name, content] of Object.entries(files)) {
      mkdirSync(path.dirname(path.join(root, name)), { recursive: true });
      writeFileSync(path.join(root, name), content);
    }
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
    'src/hooks/use-toast.tsx': 'export function toast(options) {}',
    'src/view.tsx': `
    import { toast } from './hooks/use-toast';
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

test('button inputs and native spread labels report their reachable wording', () => {
  const findings = fixture({
    'Page.tsx': [
      "import { useTranslation } from 'react-i18next';",
      'const { t } = useTranslation();',
      'const props = { "aria-label": "Open lesson", className: "wide" };',
      'const button = { type: "button", value: "Return to lesson" };',
      'export const view = <>',
      '  <button {...props} />',
      '  <button {...props} aria-label={t("open")} />',
      '  <button aria-label="Hidden fallback" {...{ ...props, "aria-label": t("open") }} />',
      '  <input type="submit" value="Save lesson" />',
      '  <input type="reset" defaultValue="Reset lesson" />',
      '  <input {...button} />',
      '  <input type="text" value="Course data" />',
      '</>;',
    ].join('\n'),
  });
  assert.deepEqual(
    findings.map(f => [f.role, f.wording, f.usage.line, f.origin.line]),
    [
      ['aria-label', 'Open lesson', 6, 3],
      ['value', 'Save lesson', 9, 9],
      ['defaultValue', 'Reset lesson', 10, 10],
      ['value', 'Return to lesson', 11, 4],
    ],
  );
});

test('picker wording may follow the active language but may not force a single language', () => {
  const findings = fixture({
    'Page.tsx': [
      "import { useTranslation } from 'react-i18next';",
      'const { t, i18n } = useTranslation();',
      'const fixed = { lng: "en-US" };',
      'export const view = <>',
      '  <button>{t("close", { lng: i18n.language })}</button>',
      '  <button>{t("close", { ...fixed, lng: i18n.resolvedLanguage })}</button>',
      '  <button>{t("close", { ...fixed })}</button>',
      '</>;',
    ].join('\n'),
  });
  assert.deepEqual(
    findings.map(f => [f.role, f.wording, f.usage.line, f.origin.line]),
    [['translation language', 'en-US', 7, 3]],
  );
});

test('a hook language override is fixed wording unless a lookup overrides it', () => {
  const findings = fixture({
    'Page.tsx': [
      "import { useTranslation } from 'react-i18next';",
      'const { i18n } = useTranslation();',
      "const { t: fixedT } = useTranslation('common', { lng: 'en-US' });",
      "const { t: activeT } = useTranslation('common', { lng: i18n.language });",
      'export const view = <>',
      '  <button>{fixedT("close")}</button>',
      '  <button>{activeT("close")}</button>',
      '  <button>{fixedT("close", { lng: i18n.resolvedLanguage })}</button>',
      '</>;',
    ].join('\n'),
  });
  assert.deepEqual(
    findings.map(f => [f.role, f.wording, f.usage.line, f.origin.line]),
    [['translation language', 'en-US', 6, 3]],
  );
});

test('the active picker accepts backup wording while a direct caption is checked', () => {
  const findings = fixture({
    'Page.tsx': [
      "import { useTranslation } from 'react-i18next';",
      'const { t } = useTranslation();',
      "const caption = 'Retry download';",
      'export const view = <>',
      '  <button>{t("retry", "Retry download")}</button>',
      '  <button>{t("retry", caption)}</button>',
      '  <button>{t("retry", { defaultValue: caption })}</button>',
      '  <button>{t("retry", { defaultValue: "Retry download" })}</button>',
      '  <button>{caption}</button>',
      '</>;',
    ].join('\n'),
  });
  assert.deepEqual(
    findings.map(f => [f.kind, f.wording, f.usage.line]),
    [['literal', 'Retry download', 9]],
  );
});

test('a toast wrapper reports the caller message rather than its parameter', () => {
  const findings = fixture({
    'src/hooks/use-toast.tsx': [
      'export function showErrorToast(description, options = {}) {}',
      'export function toast(options) {}',
    ].join('\n'),
    'src/Page.tsx': [
      "import { useTranslation } from 'react-i18next';",
      "import { showErrorToast, toast } from './hooks/use-toast';",
      'const showInputError = message =>',
      "  showErrorToast(message, { 'data-failure-category': 'input' });",
      'const showStatus = message => toast({ description: message });',
      'const { t } = useTranslation();',
      "showInputError('Enter a coupon name');",
      "showStatus('Lesson saved');",
      "showInputError(t('validation.required'));",
    ].join('\n'),
  });
  assert.deepEqual(
    findings.map(f => [f.kind, f.role, f.wording]),
    [
      ['literal', 'toast description', 'Enter a coupon name'],
      ['literal', 'toast description', 'Lesson saved'],
    ],
  );
});

test('CSS supplied to a style element passes while nested button text is checked', () => {
  const findings = fixture({
    'Page.tsx': [
      'export const view = <>',
      '  <style children=".panel { display: grid }" />',
      '  <button>Save</button>',
      '</>;',
    ].join('\n'),
  });
  assert.deepEqual(
    findings.map(f => [f.kind, f.wording]),
    [['literal', 'Save']],
  );
});

test('a value reassigned on an alternate path retains the authored wording source', () => {
  const findings = fixture({
    'Page.tsx': [
      "import { useTranslation } from 'react-i18next';",
      'export function Page({ offline }) {',
      '  const { t } = useTranslation();',
      '  let label = t("close");',
      '  if (offline) label = "Manual close";',
      '  return <button>{label}</button>;',
      '}',
    ].join('\n'),
  });
  assert.deepEqual(
    findings.map(f => [f.role, f.wording, f.usage.line, f.origin.line]),
    [['visible text', 'Manual close', 6, 5]],
  );
});

test('application notifications trace titles and descriptions through imported helpers and option spreads', () => {
  const findings = fixture({
    'src/hooks/use-toast.tsx': [
      'export function showErrorToast(description, options = {}) {}',
      'export function toast(options) {}',
      'export function useToast() { return { toast }; }',
    ].join('\n'),
    'src/components/ui/AlertProvider.tsx': 'export function useAlert() {}',
    'src/Page.tsx': [
      "import { useTranslation } from 'react-i18next';",
      "import { showErrorToast as notify, useToast } from './hooks/use-toast';",
      "import { useAlert as useDialog } from './components/ui/AlertProvider';",
      'const { t } = useTranslation();',
      'const alert = useDialog();',
      'const { toast } = useToast();',
      'const title = "Close this page";',
      'const common = { title, description: t("dialog.details"), id: "leave" };',
      'alert.showAlert({ ...common, confirmText: "Leave lesson" });',
      'notify("The lesson could not be saved", { ...common, description: "Overridden description" });',
      'toast({ title: t("save"), description: "Keep studying" });',
      'const unrelated = { showAlert: options => {}, toast: options => {} };',
      'unrelated.showAlert({ title: "Metadata title" });',
      'unrelated.toast({ title: "Metadata description" });',
    ].join('\n'),
  });
  assert.deepEqual(
    findings.map(f => [f.role, f.wording, f.usage.line, f.origin.line]),
    [
      ['alert title', 'Close this page', 9, 7],
      ['alert confirmText', 'Leave lesson', 9, 9],
      ['toast description', 'The lesson could not be saved', 10, 10],
      ['toast title', 'Close this page', 10, 7],
      ['toast description', 'Keep studying', 11, 11],
    ],
  );
});

test('a namespace member reached through a renamed module export traces its notification text', () => {
  const findings = fixture({
    'src/hooks/use-toast.tsx': 'export function showErrorToast(description) {}',
    'src/notification-api.ts':
      "export { showErrorToast as reportFailure } from './hooks/use-toast';",
    'src/notifications.ts': "export * from './notification-api';",
    'src/Page.tsx': [
      "import * as notifications from './notifications';",
      'notifications.reportFailure("Save failed");',
      'const unrelated = { reportFailure: description => {} };',
      'unrelated.reportFailure("Developer status");',
    ].join('\n'),
  });
  assert.deepEqual(
    findings.map(f => [f.role, f.wording, f.usage.line, f.origin.line]),
    [['toast description', 'Save failed', 2, 2]],
  );
});

test('a namespace member assigned by a CommonJS exporter traces its notification text', () => {
  const findings = fixture({
    'src/hooks/use-toast.tsx': 'export function showErrorToast(description) {}',
    'src/notification-api.js': [
      "const { showErrorToast } = require('./hooks/use-toast');",
      'exports.reportFailure = showErrorToast;',
    ].join('\n'),
    'src/Page.tsx': [
      "import * as notifications from './notification-api';",
      'notifications.reportFailure("Save failed");',
    ].join('\n'),
  });
  assert.deepEqual(
    findings.map(f => [f.role, f.wording, f.usage.line, f.origin.line]),
    [['toast description', 'Save failed', 2, 2]],
  );
});

test('helpers use reachable returns and the positions supplied by tuple spreads', () => {
  const findings = fixture({
    'Page.tsx': [
      "import { useTranslation } from 'react-i18next';",
      'const { t } = useTranslation();',
      'function caption(prefix, mode) {',
      "  if (mode === 'localized') return t('save');",
      "  return 'Save draft';",
      '}',
      'function reversed(mode) {',
      "  if (mode === 'raw') return 'Save changes';",
      "  return t('save');",
      '}',
      'declare const mode: string;',
      'declare const opaque: [string, string];',
      'const view = <>',
      "  <button>{reversed('localized')}</button>",
      "  <button>{caption(...['first', 'raw'] as const, 'localized')}</button>",
      "  <button>{caption(...opaque, 'localized')}</button>",
      '  <button>{reversed(mode)}</button>',
      '</>;',
    ].join('\n'),
  });
  assert.deepEqual(
    findings
      .filter(f => f.kind === 'literal')
      .map(f => [f.wording, f.usage.line]),
    [
      ['Save draft', 15],
      ['Save draft', 16],
      ['Save changes', 17],
    ],
  );
});

test('a forwarded fixed hook stays in force on branches that inherit it', () => {
  const findings = fixture({
    'Page.tsx': [
      "import { useTranslation } from 'react-i18next';",
      "function useFixed(lng) { return useTranslation('common', { lng }); }",
      'const { i18n } = useTranslation();',
      "const { t } = useFixed('en-US');",
      'declare const inherit: boolean;',
      'const view = <>',
      "  <button>{t('close', inherit ? {} : { lng: i18n.language })}</button>",
      "  <button>{t('close', { lng: '' })}</button>",
      "  <button>{t('close', { lng: i18n.language })}</button>",
      "  <button>{t('close', { lng: inherit ? '' : i18n.language })}</button>",
      "  <button>{t('close', { lng: inherit ? i18n.language : i18n.language })}</button>",
      "  <button>{t('close', inherit ? { lng: i18n.language } : { lngs: [i18n.language] })}</button>",
      "  <button>{t('close', { lngs: [i18n.language], lng: 'en-US' })}</button>",
      '</>;',
    ].join('\n'),
  });
  assert.deepEqual(
    findings
      .filter(f => f.kind === 'literal')
      .map(f => [f.role, f.wording, f.usage.line, f.origin.line]),
    [7, 8, 10].map(line => ['translation language', 'en-US', line, 4]),
  );
});

test('native prop spreads check the effective rendered HTML', () => {
  const findings = fixture({
    'Page.tsx': [
      "import { useTranslation } from 'react-i18next';",
      'const { t } = useTranslation();',
      "const markup = { dangerouslySetInnerHTML: { __html: '<b>Save lesson</b>' } };",
      "const translated = { dangerouslySetInnerHTML: { __html: t('save') } };",
      'const view = <>',
      '  <div {...markup} />',
      "  <div {...markup} dangerouslySetInnerHTML={{ __html: t('save') }} />",
      '  <div dangerouslySetInnerHTML={markup.dangerouslySetInnerHTML} {...translated}/>',
      '</>;',
    ].join('\n'),
  });
  assert.deepEqual(
    findings.filter(f => f.kind === 'literal').map(f => [f.role, f.wording]),
    [['HTML visible text', 'Save lesson']],
  );
});

test('notification aliases and omitted wrapper arguments still expose displayed wording', () => {
  const findings = fixture({
    'src/hooks/use-toast.tsx': [
      'export function showErrorToast(description) {}',
      'export function toast(options) {}',
    ].join('\n'),
    'src/Page.tsx': [
      "import { useTranslation } from 'react-i18next';",
      "import { showErrorToast, toast } from './hooks/use-toast';",
      'const notify = showErrorToast;',
      'const log = console.log;',
      "const show = (message = 'Saved draft') => toast({ description: message });",
      'const { t } = useTranslation();',
      "show(t('saved'));",
      'show();',
      'show(undefined);',
      "notify('Save failed');",
      "log('Internal message');",
    ].join('\n'),
  });
  assert.deepEqual(
    findings.filter(f => f.kind === 'literal').map(f => [f.role, f.wording]),
    [
      ['toast description', 'Saved draft'],
      ['toast description', 'Save failed'],
    ],
  );
});

test('state captions include setter writes from callbacks above the declaration', () => {
  const findings = fixture({
    'Page.tsx': [
      "import { useState } from 'react';",
      'function View() {',
      "  const onClick = () => setItems(['Save lesson']);",
      '  const [items, setItems] = useState([]);',
      '  return <div onClick={onClick}>{items.map(item => <button>{item}</button>)}</div>;',
      '}',
    ].join('\n'),
  });
  assert.deepEqual(
    findings.filter(f => f.kind === 'literal').map(f => f.wording),
    ['Save lesson'],
  );
});

test('forwarding follows distinct functions at the same call site and literal array indices', () => {
  const findings = fixture({
    'Page.tsx': [
      "import { useTranslation } from 'react-i18next';",
      'const { t } = useTranslation();',
      'const invoke = (fn, value) => fn(value);',
      'const identity = value => value;',
      'const wrapper = value => invoke(identity, value);',
      "const labels = [t('open'), 'Save draft'];",
      'const view = <>',
      "  <button>{invoke(wrapper, 'Save lesson')}</button>",
      '  <button>{labels[0]}</button>',
      '  <button>{labels[1]}</button>',
      '</>;',
    ].join('\n'),
  });
  assert.deepEqual(
    findings.map(f => [f.kind, f.wording]),
    [
      ['literal', 'Save lesson'],
      ['literal', 'Save draft'],
    ],
  );
});

test('array and object reads account for writes that can reach the caption', () => {
  const findings = fixture({
    'Page.tsx': [
      "import { useTranslation } from 'react-i18next';",
      'const { t } = useTranslation();',
      "const labels = [t('open'), t('close')];",
      "labels[0] = 'Save draft';",
      "labels[1] = 'Other caption';",
      "const copy = { menu: { label: t('save') } };",
      "copy.menu.label = 'Save changes';",
      'const appended: string[] = [];',
      "appended.push('A possible caption');",
      'declare const key: string;',
      "copy[key] = { label: t('delete') };",
      'const view = <>',
      '  <button>{labels[0]}</button>',
      '  <button>{copy.menu.label}</button>',
      '  <button>{appended[0]}</button>',
      '</>;',
    ].join('\n'),
  });
  assert.deepEqual(
    findings.map(f => [f.kind, f.wording]),
    [
      ['literal', 'Save draft'],
      ['literal', 'Save changes'],
      ['unresolved', 'property assignment'],
      ['unresolved', 'array index after append'],
    ],
  );
});

test('literal computed property names are found and unknown keys stay diagnostic', () => {
  const findings = fixture({
    'Page.tsx': [
      'declare const key: string;',
      "const labels = { ['close']: 'Close', [key]: 'Maybe' };",
      'const view = <button>{labels.close}</button>;',
    ].join('\n'),
  });
  assert.deepEqual(
    findings.map(f => [f.kind, f.wording]),
    [
      ['unresolved', 'computed property'],
      ['literal', 'Close'],
    ],
  );
});

test('JSX text is classified by its rendered entities without changing JavaScript strings', () => {
  const findings = fixture({
    'Page.tsx': [
      'const view = <>',
      '  <span>&times;&nbsp;</span>',
      '  <button aria-label="&times;" />',
      '  <span>&copycat;</span>',
      '  <button>&#83;ave</button>',
      "  <span>{'&times;'}</span>",
      '</>;',
    ].join('\n'),
  });
  assert.deepEqual(
    findings.map(f => [f.kind, f.wording]),
    [
      ['literal', '&copycat;'],
      ['literal', 'Save'],
      ['literal', '&times;'],
    ],
  );
});

test('helper parameter writes can change the caption supplied by the caller', () => {
  const findings = fixture({
    'Page.tsx': [
      "import { useTranslation } from 'react-i18next';",
      'const { t } = useTranslation();',
      "function caption(label) { label = 'Save draft'; return label; }",
      "function detail(copy) { copy.label = 'Save changes'; return copy.label; }",
      "const view = <><button>{caption(t('save'))}</button>",
      "  <button>{detail({ label: t('save') })}</button></>;",
    ].join('\n'),
  });
  assert.deepEqual(
    findings.map(f => [f.kind, f.wording]),
    [
      ['literal', 'Save draft'],
      ['literal', 'Save changes'],
    ],
  );
});

test('undefined values override earlier spread properties and still trigger destructuring defaults', () => {
  const findings = fixture({
    'Page.tsx': [
      "const overrides = { label: undefined, 'aria-label': void 0 };",
      "const copy = { label: 'Old caption', ...overrides };",
      "const kept = { label: 'Still visible', ...undefined };",
      "function caption({ label = 'Default caption' }) { return label; }",
      'const view = <>',
      "  <button aria-label='Old name' {...overrides}>{copy.label}</button>",
      '  <button>{caption(overrides)}</button>',
      '  <button>{kept.label}</button>',
      '</>;',
    ].join('\n'),
  });
  assert.deepEqual(
    findings.map(f => [f.kind, f.role, f.wording]),
    [
      ['literal', 'visible text', 'Default caption'],
      ['literal', 'visible text', 'Still visible'],
    ],
  );
});

test('non-visible JSX contents are skipped while accessible attributes and other labels are checked', () => {
  const findings = fixture({
    'Page.tsx': [
      'const view = <>',
      "  <style>{'.panel { display: grid }'}</style>",
      "  <script>{'window.loaded = true;'}</script>",
      '  <template><b>Template text</b></template>',
      "  <style dangerouslySetInnerHTML={{ __html: '.panel { display: block }' }} />",
      "  <div aria-label='Theme controls'><button>Save</button></div>",
      '</>;',
    ].join('\n'),
  });
  assert.deepEqual(
    findings.map(f => [f.kind, f.role, f.wording]),
    [
      ['literal', 'aria-label', 'Theme controls'],
      ['literal', 'visible text', 'Save'],
    ],
  );
});

test('assignments to destructured local bindings remain visible to wording checks', () => {
  const findings = fixture({
    'Page.tsx': [
      "import { useTranslation } from 'react-i18next';",
      'const { t } = useTranslation();',
      "let { label } = { label: t('save') };",
      "let [secondary] = [t('close')];",
      "label = 'Save draft';",
      "secondary = 'Close lesson';",
      'const view = <><button>{label}</button><button>{secondary}</button></>;',
    ].join('\n'),
  });
  assert.deepEqual(
    findings.map(f => [f.kind, f.wording]),
    [
      ['literal', 'Save draft'],
      ['literal', 'Close lesson'],
    ],
  );
});

test('a parameter default applies to the argument and not to a missing property', () => {
  const findings = fixture({
    'Page.tsx': [
      "import { useTranslation } from 'react-i18next';",
      'const { t } = useTranslation();',
      "function caption(copy: { label?: string } = { label: 'Default caption' }) { return copy.label; }",
      'declare const omit: boolean;',
      'const view = <>',
      '  <button>{caption({})}</button>',
      '  <button>{caption({ label: undefined })}</button>',
      '  <button>{caption()}</button>',
      "  <button>{caption(omit ? undefined : { label: t('save') })}</button>",
      '</>;',
    ].join('\n'),
  });
  assert.deepEqual(
    findings.map(f => [f.kind, f.wording, f.usage.line]),
    [
      ['literal', 'Default caption', 8],
      ['literal', 'Default caption', 9],
    ],
  );
});

test('language checks include writes to options and each conditional language list', () => {
  const findings = fixture({
    'Page.tsx': [
      "import { useTranslation } from 'react-i18next';",
      'const { t, i18n } = useTranslation();',
      'declare const flag: boolean;',
      'const opts = { lng: i18n.language };',
      "opts.lng = 'en-US';",
      'const view = <>',
      "  <button>{t('close', opts)}</button>",
      "  <button>{t('close', { lngs: flag ? ['fr-FR'] : [i18n.language] })}</button>",
      "  <button>{t('close', { lngs: flag ? [i18n.language] : [i18n.language] })}</button>",
      '</>;',
    ].join('\n'),
  });
  assert.deepEqual(
    findings.map(f => [f.kind, f.wording, f.usage.line]),
    [
      ['literal', 'en-US', 7],
      ['literal', 'fr-FR', 8],
    ],
  );
});

test('JSX spreads check wording supplied under a literal computed key', () => {
  const findings = fixture({
    'Page.tsx':
      "const view = <button aria-label='Open' {...{ ['aria-label']: 'Save draft' }} />;",
  });
  assert.deepEqual(
    findings.map(f => [f.kind, f.role, f.wording]),
    [['literal', 'aria-label', 'Save draft']],
  );
});

test('later straight-line writes do not affect captions that were already read', () => {
  const findings = fixture({
    'Page.tsx': [
      "import { useTranslation } from 'react-i18next';",
      'const { t } = useTranslation();',
      "const first = { label: t('open') };",
      'const early = <button>{first.label}</button>;',
      "first.label = 'Internal text';",
      'const later = <button>{first.label}</button>;',
      "const reused = { label: t('close') };",
      'function readLater() { return <button>{reused.label}</button>; }',
      "reused.label = 'Delayed caption';",
      'function render() {',
      "  const local = { label: t('save') };",
      '  const captured = <button>{local.label}</button>;',
      "  local.label = 'Another internal label';",
      '  return captured;',
      '}',
    ].join('\n'),
  });
  assert.deepEqual(
    findings.map(f => [f.kind, f.wording, f.usage.line]),
    [
      ['literal', 'Internal text', 6],
      ['literal', 'Delayed caption', 8],
    ],
  );
});
