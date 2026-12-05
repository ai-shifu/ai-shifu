import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

const gate = fileURLToPath(new URL('./gate.sh', import.meta.url));
const helper = 'src/web/src/wording.ts';

function fixture(t) {
  const root = mkdtempSync(path.join(tmpdir(), 'label-gate-'));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  function run(command, ...args) {
    const result = spawnSync(command, args, {
      cwd: root,
      encoding: 'utf8',
      timeout: 15_000,
    });
    assert.ifError(result.error);
    return result;
  }
  function git(...args) {
    const result = run('git', ...args);
    assert.equal(result.status, 0, result.stderr);
    return result.stdout.trim();
  }
  function write(file, text) {
    const target = path.join(root, file);
    mkdirSync(path.dirname(target), { recursive: true });
    writeFileSync(target, text);
  }
  function commit() {
    git('add', '--all');
    git('commit', '-qm', 'Fixture change');
    return git('rev-parse', 'HEAD');
  }
  git('init', '-q');
  git('config', 'user.name', 'Label Test');
  git('config', 'user.email', 'label@example.test');
  git('config', 'commit.gpgsign', 'false');
  write('src/web/package.json', '{"dependencies":{"react-i18next":"*"}}');
  write('src/web/tsconfig.json', '{"compilerOptions":{"jsx":"preserve"}}');
  write(
    'src/web/src/Page.tsx',
    "import {useTranslation} from 'react-i18next';\n" +
      "import {label} from './wording';\n" +
      'export function Page() {\n' +
      '  const {t} = useTranslation();\n' +
      '  return <button>{label(t)}</button>;\n' +
      '}\n',
  );
  return {
    runGate: (...args) => run('bash', gate, ...args),
    runGitHook: (...args) =>
      run('env', 'GIT_DIR=' + path.join(root, '.git'), 'bash', gate, ...args),
    git,
    write,
    commit,
  };
}

test('the staged gate sees a helper-only bypass while the working tree has the fix', t => {
  const { runGitHook, git, write, commit } = fixture(t);
  const localized = "export const label = (t) => t('save');\n";
  write(helper, localized);
  commit();
  write(helper, "export const label = (t) => 'Save';\n");
  git('add', helper);
  write(helper, localized);
  const result = runGitHook('--staged');
  assert.equal(result.status, 1, result.stderr);
  assert.match(
    result.stdout,
    /src\/Page\.tsx:5:\d+ visible text literal "Save" from src\/wording\.ts:1:\d+/,
  );
});

test('a stale contributor branch is checked through its verified merge preview', t => {
  const { runGate, git, write, commit } = fixture(t);
  write(helper, "export const label = (t) => 'Save';\n");
  const common = commit();
  git('checkout', '-qb', 'target');
  write(helper, "export const label = (t) => t('save');\n");
  const base = commit();
  git('checkout', '-qb', 'contributor', common);
  write('README.md', 'Notes about labels.\n');
  const head = commit();
  git('checkout', '-q', 'target');
  git('merge', '--no-ff', '-qm', 'Merge preview', head);
  const merge = git('rev-parse', 'HEAD');

  const accepted = runGate('--pull-request', base, merge, head);
  assert.equal(accepted.status, 0, accepted.stderr);
  assert.equal(accepted.stdout, '');
  const wrongParent = runGate('--pull-request', base, merge, common);
  assert.equal(wrongParent.status, 1, wrongParent.stderr);
  assert.match(wrongParent.stderr, /merge preview does not match/);
});
