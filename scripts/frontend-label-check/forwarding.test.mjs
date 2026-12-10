import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

const entry = fileURLToPath(new URL('./cli.mjs', import.meta.url));

function scan(root) {
  const result = spawnSync(process.execPath, [entry, '--root', root], {
    encoding: 'utf8',
    maxBuffer: 4 * 1024 * 1024,
    timeout: 10_000,
  });
  assert.ifError(result.error);
  assert.equal(result.status, 0, result.stderr);
  return result.stdout.trim();
}

function project(t, files) {
  const root = mkdtempSync(path.join(tmpdir(), 'label-forwarding-'));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const source = path.join(root, 'src');
  mkdirSync(source);
  writeFileSync(
    path.join(root, 'package.json'),
    JSON.stringify({ dependencies: { 'react-i18next': '*' } }),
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
  const write = (file, content) =>
    writeFileSync(path.join(source, file), content);
  for (const [file, content] of Object.entries(files)) write(file, content);
  return { run: () => scan(root), write };
}

test('a billing wrapper supplies the verified lookup to an unchanged price label', t => {
  const lookup = [
    "import { useTranslation as usePicker } from 'react-i18next';",
    'export function useBillingWords() {',
    '  const { t: wording } = usePicker();',
    '  return { wording };',
    '}',
  ].join('\n');
  const fixture = project(t, {
    'Price.tsx': [
      "import { useBillingWords as useWords } from './lookup';",
      'export function Price() {',
      '  const { wording: translate } = useWords();',
      "  return <button>{translate('billing.buy')}</button>;",
      '}',
    ].join('\n'),
    'lookup.ts': lookup,
  });

  assert.equal(fixture.run(), '');
  fixture.write(
    'lookup.ts',
    lookup.replace('return { wording }', "return { wording: () => 'Buy now' }"),
  );
  assert.equal(
    fixture.run(),
    'src/Price.tsx:4:19 visible text literal "Buy now" from src/lookup.ts:4:27',
  );
});

test('a dialog traces forwarded picker functions and content back through renamed imports', t => {
  const fixture = project(t, {
    'Page.tsx': [
      "import { useTranslation } from 'react-i18next';",
      "import { Bridge as SharedDialog } from './Bridge';",
      'export function Page() {',
      "  const { t: translate } = useTranslation('promotions');",
      "  return <SharedDialog title={translate('existing.title')} picker={translate} />;",
      '}',
    ].join('\n'),
    'Bridge.tsx': [
      "import { Dialog } from './Dialog';",
      'export const Bridge = ({ title, picker }) => <Dialog title={title} picker={picker} />;',
    ].join('\n'),
    'Dialog.tsx': [
      "import { caption as wording } from './labels';",
      'export function Dialog({ title, picker }) {',
      '  return <dialog><h2>{title}</h2><button aria-label={wording(picker)} /></dialog>;',
      '}',
    ].join('\n'),
    'labels.ts':
      "export const caption = translate => translate('actions.publish');",
  });
  assert.equal(fixture.run(), '');
  fixture.write('labels.ts', "export const caption = translate => 'Publish';");
  assert.equal(
    fixture.run(),
    'src/Dialog.tsx:3:54 aria-label literal "Publish" from src/labels.ts:1:37',
  );
});

test('the CLI reports a forwarded title only at the rendered dialog heading', t => {
  const fixture = project(t, {
    'Page.tsx': [
      "import { Dialog as Confirm } from './Dialog';",
      'export const Page = () => <Confirm title="Delete promotion" />;',
    ].join('\n'),
    'Dialog.tsx':
      'export const Dialog = props => <dialog><h2>{props.title}</h2></dialog>;',
  });
  assert.equal(
    fixture.run(),
    'src/Dialog.tsx:1:45 visible text literal "Delete promotion" from src/Page.tsx:2:42',
  );
});

test('the CLI locates an unsupported operation after forwarding and does not trust a lookalike helper', t => {
  const fixture = project(t, {
    'Page.tsx': [
      "import { useTranslation } from './labels';",
      "import { Dialog } from './Dialog';",
      'const { t } = useTranslation();',
      'export const Page = () => <Dialog picker={t} title="Disable promotion" />;',
    ].join('\n'),
    'Dialog.tsx': [
      'declare const format: (title: string) => string;',
      'export function Dialog({ title, picker }) {',
      "  return <button aria-label={picker('actions.disable')}>{format(title)}</button>;",
      '}',
    ].join('\n'),
    'labels.ts':
      "export const useTranslation = () => ({ t: () => 'Disable' });",
  });
  assert.equal(
    fixture.run(),
    [
      'src/Dialog.tsx:3:30 aria-label literal "Disable" from src/labels.ts:1:49',
      'src/Dialog.tsx:3:58 visible text unresolved "format()" from src/Dialog.tsx:3:58',
      'src/Page.tsx:4:52 title literal "Disable promotion" from src/Page.tsx:4:52',
    ].join('\n'),
  );
});

test('a nested call to the same forwarding helper is still traceable', t => {
  const fixture = project(t, {
    'Page.tsx': [
      "import { useTranslation } from 'react-i18next';",
      'const { t } = useTranslation();',
      'const forward = value => value;',
      "export const Page = () => <h2>{forward(forward(t('save')))}</h2>;",
    ].join('\n'),
  });
  assert.equal(fixture.run(), '');
});

test('a link can display its own configured address while its wording still uses the picker', t => {
  const fixture = project(t, {
    'Print.tsx': [
      'declare const configured: string;',
      "const address = configured || 'https://example.test';",
      "const otherAddress = 'https://elsewhere.test';",
      'export const Print = () => <>',
      '  <a href={address}>{address}</a>',
      "  <a href={address}>{'Visit the site'}</a>",
      '  <a href={address}>{otherAddress}</a>',
      '</>;',
    ].join('\n'),
  });
  assert.equal(
    fixture.run(),
    [
      'src/Print.tsx:5:22 visible text unresolved "configured" from src/Print.tsx:2:17',
      'src/Print.tsx:6:22 visible text literal "Visit the site" from src/Print.tsx:6:22',
      'src/Print.tsx:7:22 visible text literal "https://elsewhere.test" from src/Print.tsx:3:22',
    ].join('\n'),
  );
});

test('an untranslatable code example may display a template token while ordinary copy is checked', t => {
  const fixture = project(t, {
    'Template.tsx': [
      "const token = '${expires_at}';",
      'export const Editor = () => <>',
      '  <code translate="no">{token}</code>',
      '  <code translate="no">{\'Insert expiration date\'}</code>',
      '  <span translate="no">{token}</span>',
      '</>;',
    ].join('\n'),
  });
  assert.equal(
    fixture.run(),
    [
      'src/Template.tsx:4:25 visible text literal "Insert expiration date" from src/Template.tsx:4:25',
      'src/Template.tsx:5:25 visible text literal "${expires_at}" from src/Template.tsx:1:15',
    ].join('\n'),
  );
});

test('a pagination sentinel guarded by an early return does not become the page label', t => {
  const fixture = project(t, {
    'Pages.tsx': [
      "const items = [1, 'before-pages', 5, 'After the last page'];",
      'export const Pages = () => <>{items.map(item => {',
      "  if (item === 'before-pages' || item === 'after-pages') return <span>…</span>;",
      '  return <button>{item}</button>;',
      '})}</>;',
    ].join('\n'),
  });
  assert.equal(
    fixture.run(),
    [
      'src/Pages.tsx:2:31 visible text unresolved "items.map()" from src/Pages.tsx:2:31',
      'src/Pages.tsx:4:19 visible text literal "After the last page" from src/Pages.tsx:1:38',
    ].join('\n'),
  );
});

test('a known provider reaches its picker label while an unrecognized provider can render', t => {
  const options = [
    "import { useTranslation } from 'react-i18next';",
    "const KNOWN = ['stripe', 'manual'] as const;",
    'function isKnown(value: string) {',
    '  return (KNOWN as readonly string[]).includes(value);',
    '}',
    'function label(t, provider) {',
    "  if (isKnown(provider)) return t('provider.' + provider);",
    "  return provider || t('provider.unknown');",
    '}',
    'export function Options() {',
    '  const { t } = useTranslation();',
    "  return <button>{label(t, 'stripe')} {label(t, 'Unknown provider')}</button>;",
    '}',
  ].join('\n');
  const fixture = project(t, { 'Options.tsx': options });
  assert.equal(
    fixture.run(),
    'src/Options.tsx:12:40 visible text literal "Unknown provider" from src/Options.tsx:12:49',
  );
  fixture.write(
    'Options.tsx',
    options.replace(
      "['stripe', 'manual'] as const;",
      "['stripe', 'manual']; KNOWN.splice(0, 1);",
    ),
  );
  assert.equal(
    fixture.run(),
    [
      'src/Options.tsx:12:19 visible text literal "stripe" from src/Options.tsx:12:28',
      'src/Options.tsx:12:40 visible text literal "Unknown provider" from src/Options.tsx:12:49',
    ].join('\n'),
  );
});
