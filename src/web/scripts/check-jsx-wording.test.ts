// Run the standalone command from a small frontend project, just as CI does.
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import {
  mkdirSync,
  mkdtempSync,
  rmSync,
  symlinkSync,
  writeFileSync,
} from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { afterEach, beforeEach, test } from 'node:test';
import { fileURLToPath } from 'node:url';

const command = fileURLToPath(
  new URL('./check-jsx-wording.mts', import.meta.url),
);
let project: string;

beforeEach(() => {
  project = mkdtempSync(join(tmpdir(), 'jsx-wording-'));
  mkdirSync(join(project, 'src'));
});
afterEach(() => rmSync(project, { recursive: true, force: true }));

function write(path: string, source: string) {
  const file = join(project, path);
  mkdirSync(dirname(file), { recursive: true });
  writeFileSync(file, source);
}

function scan() {
  const result = spawnSync(process.execPath, [command], {
    cwd: project,
    encoding: 'utf8',
  });
  assert.ifError(result.error);
  return {
    status: result.status,
    lines: result.stderr.trim().split('\n').filter(Boolean),
  };
}

test('reports direct child wording at its source location', () => {
  write('src/Page.tsx', 'export default <button>Save</button>');
  assert.deepEqual(scan(), {
    status: 1,
    lines: ['src/Page.tsx:1:24 JSX text "Save"'],
  });
});
test('finds fixed words in direct attributes and expressions, leaving runtime values untraced', () => {
  write(
    'src/Labels.jsx',
    [
      'const label = "Assigned";',
      'export default <>',
      '<Icon aria-label="Image" />',
      '<span className="sr-only">More pages</span>',
      '<b>{"X"}</b>',
      "<Icon aria-label={'حفظ'} />",
      '<b>{`戻る`}</b>',
      '<button aria-label={`Page ${n} of ${total}`} />',
      '<b>{`${n} left`}</b>',
      '<Panel {...{ "aria-label": "Spread" }} title="Help" children="Other" />',
      '<b>{t("key")}{helper("Help")}{label}{ok ? "Fallback" : label}</b>',
      '<b>{`${label} (${n})`}</b>',
      '<b>× 123 …</b>',
      '</>',
    ].join('\n'),
  );
  assert.deepEqual(scan(), {
    status: 1,
    lines: [
      'src/Labels.jsx:3:19 aria-label "Image"',
      'src/Labels.jsx:4:27 JSX text "More pages"',
      'src/Labels.jsx:5:6 JSX text "X"',
      'src/Labels.jsx:6:20 aria-label "حفظ"',
      'src/Labels.jsx:7:6 JSX text "戻る"',
      'src/Labels.jsx:8:22 aria-label "Page"',
      'src/Labels.jsx:8:32 aria-label "of"',
      'src/Labels.jsx:9:11 JSX text "left"',
    ],
  });
});

test('uses JSX character references in markup and JavaScript escapes in braces', () => {
  write(
    'src/Entities.tsx',
    [
      'export default <>',
      '<b aria-label="&times;">&nbsp;&#215;&#xD7;&amp;</b>',
      '<b aria-label="&#x4FDD;">&#65;</b>',
      '<b>{"&times;"}</b>',
      '<b aria-label={"\\u0058"} />',
      '</>',
    ].join('\n'),
  );
  assert.deepEqual(scan(), {
    status: 1,
    lines: [
      'src/Entities.tsx:3:16 aria-label "保"',
      'src/Entities.tsx:3:26 JSX text "A"',
      'src/Entities.tsx:4:6 JSX text "&times;"',
      'src/Entities.tsx:5:17 aria-label "X"',
    ],
  });
});

test('skips native code entirely and checks only the attributes on native style and script', () => {
  write(
    'src/Examples.tsx',
    [
      'export default <>',
      '<code aria-label="Example"><b aria-label="Inner">command</b></code>',
      '<code aria-label="Example" />',
      '<style aria-label="CSS">{".example {}"}</style>',
      '<script aria-label="JS">program</script>',
      '<Code>Custom</Code>',
      '<span>Sibling</span>',
      '</>',
    ].join('\n'),
  );
  assert.deepEqual(scan(), {
    status: 1,
    lines: [
      'src/Examples.tsx:4:20 aria-label "CSS"',
      'src/Examples.tsx:5:21 aria-label "JS"',
      'src/Examples.tsx:6:7 JSX text "Custom"',
      'src/Examples.tsx:7:7 JSX text "Sibling"',
    ],
  });
});

test('scans both product extensions recursively, excluding test suffixes and directories', () => {
  for (const path of [
    'src/Button.test.tsx',
    'src/mock.spec.jsx',
    'src/Button.test-support.tsx',
    'src/ui/__tests__/Fixture.jsx',
    'e2e/Test.tsx',
    'src/util.ts',
  ]) {
    write(path, '<p>Fixture</p>');
  }
  write('src/View.tsx', '<p>{t("page.title")}</p>');
  assert.deepEqual(scan(), { status: 0, lines: [] });
  write('src/ui/Button.jsx', '<p>Go</p>');
  write('src/View.tsx', '<p>Run</p>');
  const { status, lines } = scan();
  assert.equal(status, 1);
  assert.deepEqual(lines.sort(), [
    'src/View.tsx:1:4 JSX text "Run"',
    'src/ui/Button.jsx:1:4 JSX text "Go"',
  ]);
});

test('continues after a parse or read failure and rejects incomplete scans', () => {
  write('src/A.tsx', '<button>');
  symlinkSync('missing-target', join(project, 'src/B.jsx'));
  write('src/C.tsx', '<b>Save</b>');
  const { status, lines } = scan();
  assert.equal(status, 1);
  assert.ok(
    lines.some(line => /src\/A\.tsx.*(closing tag|expected)/i.test(line)),
    lines.join('\n'),
  );
  assert.ok(
    lines.some(line => /src\/B\.jsx.*ENOENT/.test(line)),
    lines.join('\n'),
  );
  assert.ok(lines.includes('src/C.tsx:1:4 JSX text "Save"'), lines.join('\n'));
});

test('fails on syntax that is valid only in TypeScript when scanning JSX', () => {
  write(
    'src/Invalid.jsx',
    'const label: string = ""; export default <b>{label}</b>',
  );
  const { status, lines } = scan();
  assert.equal(status, 1);
  assert.ok(
    lines.some(line => /src\/Invalid\.jsx.*Type annotations/.test(line)),
    lines.join('\n'),
  );
});
test('keeps parenthesized literals and templates direct', () => {
  write('src/Save.tsx', '<b aria-label={("Close")}>{((`Save ${n}`))}</b>');
  assert.deepEqual(scan(), {
    status: 1,
    lines: [
      'src/Save.tsx:1:18 aria-label "Close"',
      'src/Save.tsx:1:31 JSX text "Save"',
    ],
  });
});

test('reports visible text inside TypeScript wrappers', () => {
  write(
    'src/Button.tsx',
    [
      'export default <>',
      '<button>{"Save" satisfies string}</button>',
      '<button>{("Continue")!}</button>',
      '</>',
    ].join('\n'),
  );
  assert.deepEqual(scan(), {
    status: 1,
    lines: [
      'src/Button.tsx:2:11 JSX text "Save"',
      'src/Button.tsx:3:12 JSX text "Continue"',
    ],
  });
});

test('reports an aria-label inside a TypeScript assertion', () => {
  write(
    'src/Button.tsx',
    [
      'export default <>',
      '<button aria-label={"Close" as const} />',
      '<button aria-label={t("close") as string} />',
      '</>',
    ].join('\n'),
  );
  assert.deepEqual(scan(), {
    status: 1,
    lines: ['src/Button.tsx:2:22 aria-label "Close"'],
  });
});

test('reports the rendered wording across JSX line breaks', () => {
  write('src/Save.jsx', '<b aria-label="Save\n  changes">\n  Sign\n  in\n</b>');
  assert.deepEqual(scan(), {
    status: 1,
    lines: [
      'src/Save.jsx:1:16 aria-label "Save changes"',
      'src/Save.jsx:3:3 JSX text "Sign in"',
    ],
  });
});
