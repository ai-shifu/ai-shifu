import assert from 'node:assert/strict';
import {
  mkdirSync,
  mkdtempSync,
  readFileSync,
  rmSync,
  writeFileSync,
} from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import ts from 'typescript';

const webRoot = path.resolve(__dirname, '../..');
const catalog = 'en-US/common/errors.json';

function compilerPaths() {
  const config = JSON.parse(
    readFileSync(path.join(webRoot, 'tsconfig.json'), 'utf8'),
  );
  return config.compilerOptions.paths;
}

function jestPatterns() {
  const source = readFileSync(path.join(webRoot, 'jest.config.js'), 'utf8');
  const mapped = source.match(/\^@i18n\/\(\.\*\)\$':\s*\[([^\]]*)\]/);
  assert.ok(mapped, 'Jest is missing the @i18n module mapper');
  return [...mapped[1].matchAll(/'([^']+)'/g)].map(match => match[1]);
}

function writeCatalog(directory) {
  const file = path.join(directory, catalog);
  mkdirSync(path.dirname(file), { recursive: true });
  writeFileSync(file, '{}\n');
  return file;
}

function resolveTypeScript(projectDir) {
  const parsed = ts.parseJsonConfigFileContent(
    {
      compilerOptions: {
        module: 'esnext',
        moduleResolution: 'bundler',
        resolveJsonModule: true,
        paths: compilerPaths(),
      },
    },
    ts.sys,
    projectDir,
  );
  const importer = path.join(projectDir, 'src/catalog.ts');
  return ts.resolveModuleName(
    '@i18n/' + catalog,
    importer,
    parsed.options,
    ts.createCompilerHost(parsed.options),
  ).resolvedModule?.resolvedFileName;
}

function resolveJest(projectDir) {
  for (const pattern of jestPatterns()) {
    const candidate = pattern
      .replaceAll('<rootDir>', projectDir)
      .replace('$1', catalog);
    try {
      readFileSync(candidate);
      return candidate;
    } catch {
      // Try the next alias, matching Jest's mapper order.
    }
  }
}

test('resolves the shared catalog in the repository and both Docker layouts', () => {
  const root = mkdtempSync(path.join(tmpdir(), 'i18n-alias-'));
  try {
    const app = path.join(root, 'app');
    const mounted = writeCatalog(path.join(app, 'src/i18n'));
    const productionApp = path.join(root, 'production/app');
    const productionCatalog = writeCatalog(path.join(productionApp, 'i18n'));
    const web = path.join(root, 'repo/web');
    const shared = writeCatalog(path.join(root, 'repo/i18n'));
    writeCatalog(path.join(web, 'src/i18n'));

    const sameFile = (actual, expected) =>
      assert.equal(actual && path.resolve(actual), path.resolve(expected));
    sameFile(resolveTypeScript(app), mounted);
    sameFile(resolveJest(app), mounted);
    sameFile(resolveTypeScript(productionApp), productionCatalog);
    sameFile(resolveJest(productionApp), productionCatalog);
    sameFile(resolveTypeScript(web), shared);
    sameFile(resolveJest(web), shared);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});
