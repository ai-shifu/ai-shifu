import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import {
  chmodSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  rmSync,
  writeFileSync,
} from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

const entry = fileURLToPath(new URL('./cli.mjs', import.meta.url));
const web = 'src/web';
const page = web + '/src/Page.tsx';
const baseline = 'scripts/frontend-label-check/baseline.json';

function project(t) {
  const root = mkdtempSync(path.join(tmpdir(), 'label-baseline-'));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  function write(file, content) {
    const absolute = path.join(root, file);
    mkdirSync(path.dirname(absolute), { recursive: true });
    writeFileSync(absolute, content);
  }
  function git(...args) {
    const result = spawnSync('git', args, { cwd: root, encoding: 'utf8' });
    assert.ifError(result.error);
    assert.equal(result.status, 0, result.stderr);
    return result.stdout.trim();
  }
  function run(...args) {
    const result = spawnSync(
      process.execPath,
      [entry, '--root', path.join(root, web), ...args],
      { cwd: root, encoding: 'utf8', timeout: 10_000 },
    );
    assert.ifError(result.error);
    return result;
  }
  function commit() {
    git('add', '--all');
    git(
      '-c',
      'user.name=Label Test',
      '-c',
      'user.email=label@example.test',
      'commit',
      '--no-gpg-sign',
      '-qm',
      'Fixture change',
    );
    return git('rev-parse', 'HEAD');
  }
  function snapshot() {
    const result = run('--snapshot', commit());
    assert.equal(result.status, 0, result.stderr);
    write(baseline, result.stdout);
    return commit();
  }
  git('init', '-q');
  write(web + '/package.json', JSON.stringify({ dependencies: {} }));
  write(
    web + '/tsconfig.json',
    JSON.stringify({ compilerOptions: { jsx: 'preserve', module: 'esnext' } }),
  );
  return { write, run, commit, snapshot, git, root };
}

test('a trusted historical label survives an unrelated edit beside the control', t => {
  const { write, run, commit, snapshot } = project(t);
  const control =
    'export const Page = () => <button id="save">Save</button>;\n';
  write(page, control);
  const base = snapshot();
  write(page, 'const attempts = 3;\n' + control);
  const proposed = commit();
  const result = run('--base', base, '--head', proposed, '--enforce');
  assert.equal(result.status, 0, result.stderr);
  assert.equal(result.stdout, '');
});

test('moving the same named control to another file keeps its exemption', t => {
  const { write, run, commit, snapshot, git } = project(t);
  write(
    page,
    'export const SaveButton = () => <button id="save">Save</button>;\n',
  );
  const base = snapshot();
  git('mv', page, web + '/src/SaveButton.tsx');
  const proposed = commit();
  const result = run('--base', base, '--head', proposed, '--enforce');
  assert.equal(result.status, 0, result.stderr);
  assert.equal(result.stdout, '');
});

test('the same wording at a replacement control is new even when the count stays constant', t => {
  const { write, run, commit, snapshot } = project(t);
  write(page, 'export const Page = () => <button id="save">Save</button>;\n');
  const base = snapshot();
  write(
    page,
    'export const Page = () => <button id="publish">Save</button>;\n',
  );
  const proposed = commit();
  const result = run('--base', base, '--head', proposed, '--enforce');
  assert.equal(result.status, 1, result.stderr);
  assert.match(
    result.stdout,
    /^src\/Page\.tsx:1:48 visible text literal "Save" from src\/Page\.tsx:1:48$/m,
  );
});

test('an identical second control cannot reuse the first exemption', t => {
  const { write, run, commit, snapshot } = project(t);
  write(page, 'export const Page = () => <>\n  <button>Save</button>\n</>;\n');
  const base = snapshot();
  write(
    page,
    'export const Page = () => <>\n  <button>Save</button>\n  <button>Save</button>\n</>;\n',
  );
  const result = run('--base', base, '--head', commit(), '--enforce');
  assert.equal(result.status, 1, result.stderr);
  assert.equal(
    result.stdout,
    'src/Page.tsx:3:11 visible text literal "Save" from src/Page.tsx:3:11\n',
  );
});

test('fixing a label retires its exemption and the proposed baseline cannot revive it', t => {
  const { write, run, commit, snapshot, git } = project(t);
  const original =
    'export const Page = () => <button id="save">Save</button>;\n';
  const translated = [
    "import {useTranslation} from 'react-i18next';",
    "export function Page() { const {t} = useTranslation(); return <button id='save'>{t('save')}</button>; }",
  ].join('\n');
  write(
    web + '/package.json',
    JSON.stringify({ dependencies: { 'react-i18next': '*' } }),
  );
  write(page, original);
  const base = snapshot();
  const historical = git('show', base + ':' + baseline);
  write(page, translated);
  const fixed = commit();
  const retire = run('--base', base, '--head', fixed, '--enforce');
  assert.equal(retire.status, 0, retire.stderr);
  assert.equal(retire.stdout, '');
  assert.equal(git('show', fixed + ':' + baseline), historical);

  write(page, original);
  write(
    baseline,
    JSON.stringify({ ...JSON.parse(historical), sourceCommit: fixed }),
  );
  const replay = run('--base', fixed, '--head', commit(), '--enforce');
  assert.equal(replay.status, 1, replay.stderr);
  assert.match(replay.stdout, /visible text literal "Save"/);
  assert.match(replay.stderr, /baseline\.json: preserve the label baseline/);
});

test('a PR cannot merge new exemptions into a target with an empty baseline', t => {
  const { write, run, commit } = project(t);
  write(page, 'export const Page = () => <button/>;\n');
  const baselineSource = commit();
  const trusted = run('--snapshot', baselineSource);
  assert.equal(trusted.status, 0, trusted.stderr);
  assert.deepEqual(JSON.parse(trusted.stdout).exemptions, []);
  write(baseline, trusted.stdout);
  const base = commit();

  write(page, 'export const Page = () => <button>Save</button>;\n');
  const futureSnapshot = run('--snapshot', commit());
  assert.equal(futureSnapshot.status, 0, futureSnapshot.stderr);
  write(page, 'export const Page = () => <button/>;\n');
  write(baseline, futureSnapshot.stdout);
  const attempt = run('--base', base, '--head', commit(), '--enforce');
  assert.equal(attempt.status, 1, attempt.stderr);
  assert.equal(attempt.stdout, '');
  assert.match(attempt.stderr, /baseline\.json: preserve the label baseline/);
});

test('the same text in a different page is a new use when the original file remains', t => {
  const { write, run, commit, snapshot } = project(t);
  const control = 'export const Page = () => <button>Save</button>;\n';
  write(page, control);
  const base = snapshot();
  write(page, 'export const Page = () => <button/>;\n');
  write(web + '/src/Other.tsx', control);
  const result = run('--base', base, '--head', commit(), '--enforce');
  assert.equal(result.status, 1, result.stderr);
  assert.match(
    result.stdout,
    /^src\/Other\.tsx:1:35 visible text literal "Save"/m,
  );
});

test('copying the wording to a different conditional control does not spend the old exemption', t => {
  const { write, run, commit, snapshot } = project(t);
  write(
    page,
    'const Page = ({editing}) => editing ? <button>Save</button> : <button/>;\n',
  );
  const base = snapshot();
  write(
    page,
    'const Page = ({editing}) => editing ? <button/> : <button>Save</button>;\n',
  );
  const result = run('--base', base, '--head', commit(), '--enforce');
  assert.equal(result.status, 1, result.stderr);
  assert.match(result.stdout, /visible text literal "Save"/);
});

test('an expected working source disappearing fails, while a staged deletion retires the use', t => {
  const { write, run, commit, snapshot, git, root } = project(t);
  write(page, 'export const Page = () => <button>Save</button>;\n');
  const base = snapshot();
  const original = readFileSync(path.join(root, baseline));
  rmSync(path.join(root, page));
  const missing = run('--base', base, '--enforce');
  assert.equal(missing.status, 1, missing.stderr);
  assert.match(missing.stderr, /check incomplete:.*src\/web\/src\/Page\.tsx/);
  assert.deepEqual(readFileSync(path.join(root, baseline)), original);

  git('add', '-u');
  const deleted = run('--base', base, '--staged', '--enforce');
  assert.equal(deleted.status, 0, deleted.stderr);
  assert.equal(deleted.stdout, '');
  const committedDeletion = run(
    '--base',
    base,
    '--head',
    commit(),
    '--enforce',
  );
  assert.equal(committedDeletion.status, 0, committedDeletion.stderr);
  assert.deepEqual(readFileSync(path.join(root, baseline)), original);
});

test('an unreadable working source fails the scan and preserves the baseline', t => {
  const { write, run, snapshot, root } = project(t);
  write(page, 'export const Page = () => <button>Save</button>;\n');
  const base = snapshot();
  const original = readFileSync(path.join(root, baseline));
  chmodSync(path.join(root, page), 0);
  const result = run('--base', base, '--enforce');
  assert.equal(result.status, 1, result.stderr);
  assert.match(result.stderr, /check incomplete:.*src\/web\/src\/Page\.tsx/);
  assert.deepEqual(readFileSync(path.join(root, baseline)), original);
});

test('a syntax failure identifies the committed source and leaves the baseline untouched', t => {
  const { write, run, commit, snapshot, root } = project(t);
  write(page, 'export const Page = () => <button>Save</button>;\n');
  const base = snapshot();
  const original = readFileSync(path.join(root, baseline));
  write(page, 'export const Page = () => <button>Save;\n');
  const malformed = commit();
  write(page, 'export const Page = () => <button/>;\n');
  const result = run('--base', base, '--head', malformed, '--enforce');
  assert.equal(result.status, 1, result.stderr);
  assert.match(result.stderr, /check incomplete:.*src\/web\/src\/Page\.tsx/);
  assert.doesNotMatch(result.stderr, /label-revision-/);
  assert.deepEqual(readFileSync(path.join(root, baseline)), original);
  const invalidSnapshot = run('--snapshot', malformed);
  assert.equal(invalidSnapshot.status, 1, invalidSnapshot.stderr);
  assert.equal(invalidSnapshot.stdout, '');
  assert.deepEqual(readFileSync(path.join(root, baseline)), original);
});

test('the launch PR can add a valid empty snapshot to a target without a baseline', t => {
  const { write, run, commit } = project(t);
  write(page, 'export const Page = () => <button/>;\n');
  const base = commit();
  const frozen = run('--snapshot', base);
  assert.equal(frozen.status, 0, frozen.stderr);
  write(baseline, frozen.stdout);
  const result = run('--base', base, '--head', commit(), '--enforce');
  assert.equal(result.status, 0, result.stderr);

  write(baseline, '{}');
  const invalid = run('--base', base, '--head', commit(), '--enforce');
  assert.equal(invalid.status, 1, invalid.stderr);
  assert.match(invalid.stderr, /baseline\.json/);
});

test('the launch PR cannot add a nonempty baseline to grant future exemptions', t => {
  const { write, run, commit } = project(t);
  write(page, 'export const Page = () => <button>Save</button>;\n');
  const base = commit();
  const frozen = run('--snapshot', base);
  assert.equal(frozen.status, 0, frozen.stderr);
  write(page, 'export const Page = () => <button/>;\n');
  write(baseline, frozen.stdout);
  const result = run('--base', base, '--head', commit(), '--enforce');
  assert.equal(result.status, 1, result.stderr);
  assert.equal(result.stdout, '');
  assert.match(result.stderr, /baseline\.json: preserve the label baseline/);
});

test('a historical exemption stays with the original file when other same-named controls exist', t => {
  const { write, run, commit } = project(t);
  const control = 'export const Page = () => <button>Save</button>;\n';
  const other = web + '/src/Other.tsx';
  write(page, control);
  const frozen = run('--snapshot', commit());
  assert.equal(frozen.status, 0, frozen.stderr);
  write(baseline, frozen.stdout);
  write(page, 'export const Page = () => <button/>;\n');
  write(other, control);
  const trusted = commit();
  write(other, 'const attempts = 3;\n' + control);
  const result = run('--base', trusted, '--head', commit(), '--enforce');
  assert.equal(result.status, 1, result.stderr);
  assert.match(
    result.stdout,
    /src\/Other\.tsx:2:35 visible text literal "Save"/,
  );
});

test('an exact file move stays exempt on later edits to the trusted renamed file', t => {
  const { write, run, commit, snapshot, git } = project(t);
  const control = 'export const Page = () => <button>Save</button>;\n';
  const moved = web + '/src/Moved.tsx';
  write(page, control);
  const base = snapshot();
  git('mv', page, moved);
  const renamed = commit();
  assert.equal(run('--base', base, '--head', renamed, '--enforce').status, 0);

  write(moved, 'const one = 1;\n' + control);
  const firstEdit = commit();
  assert.equal(
    run('--base', renamed, '--head', firstEdit, '--enforce').status,
    0,
  );

  write(moved, 'const two = 2;\n' + control);
  const result = run('--base', firstEdit, '--head', commit(), '--enforce');
  assert.equal(result.status, 0, result.stderr);
  assert.equal(result.stdout, '');
});

test('separately approved identical uses survive an unrelated line insertion', t => {
  const { write, run, commit, snapshot } = project(t);
  const controls =
    'export const Page = () => <>\n  <button>Save</button>\n  <button>Save</button>\n</>;\n';
  write(page, controls);
  const base = snapshot();
  write(page, 'const attempts = 3;\n' + controls);
  const shifted = commit();
  const result = run('--base', base, '--head', shifted, '--enforce');
  assert.equal(result.status, 0, result.stderr);
  assert.equal(result.stdout, '');
  const again = run('--base', shifted, '--head', shifted, '--enforce');
  assert.equal(again.status, 0, again.stderr);
  assert.equal(again.stdout, '');
});

test('an enforcing staged comparison finds a helper-only bypass using the index', t => {
  const { write, run, commit, git } = project(t);
  const helper = web + '/src/label.ts';
  const translated = "export function label(t) { return t('save'); }\n";
  write(
    web + '/package.json',
    JSON.stringify({ dependencies: { 'react-i18next': '*' } }),
  );
  write(
    page,
    [
      "import {useTranslation} from 'react-i18next';",
      "import {label} from './label';",
      'export function Page() { const {t} = useTranslation(); return <button>{label(t)}</button>; }',
    ].join('\n'),
  );
  write(helper, translated);
  const base = commit();
  write(helper, "export function label(t) { return 'Save'; }\n");
  git('add', helper);
  write(helper, translated);

  const staged = run('--base', base, '--staged', '--enforce');
  assert.equal(staged.status, 1, staged.stderr);
  assert.match(
    staged.stdout,
    /src\/Page\.tsx:3:\d+ visible text literal "Save" from src\/label\.ts:1:35/,
  );
  const working = run('--base', base, '--enforce');
  assert.equal(working.status, 0, working.stderr);
  assert.equal(working.stdout, '');
});

test('an unexplained operation is reported separately when introduced and leaves enforcement successful', t => {
  const { write, run, commit } = project(t);
  write(page, 'export const Page = () => <button>{oldValue()}</button>;\n');
  const base = commit();
  write(
    page,
    'export const Page = () => <><button>{oldValue()}</button><button>{newValue()}</button></>;\n',
  );
  const result = run('--base', base, '--head', commit(), '--enforce');
  assert.equal(result.status, 0, result.stderr);
  assert.match(result.stdout, /visible text unresolved "newValue\(\)"/);
  assert.doesNotMatch(result.stdout, /oldValue|literal/);
});

test('unchanged immutable Web inputs still fail validation when their source is malformed', t => {
  const { write, run, commit } = project(t);
  write(page, 'export const Page = () => <button>{broken(}</button>;\n');
  const base = commit();
  write('README.md', 'A checker-only comparison keeps the same Web tree.\n');
  const result = run('--base', base, '--head', commit(), '--enforce');
  assert.equal(result.status, 1, result.stderr);
  assert.equal(result.stdout, '');
  assert.match(result.stderr, /Frontend label check incomplete: .*Page\.tsx/);
});
