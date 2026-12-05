import { readdirSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { parseArgs } from 'node:util';
import ts from 'typescript';
import { scan } from './check.mts';
import manifest from './package.json' with { type: 'json' };

const { values } = parseArgs({ options: { root: { type: 'string' } } });
const root = values.root
  ? path.resolve(values.root)
  : fileURLToPath(new URL('../../src/web/', import.meta.url));
const configFile = path.join(root, 'tsconfig.json');
const config = ts.readConfigFile(configFile, ts.sys.readFile);
if (config.error)
  throw new Error(
    ts.flattenDiagnosticMessageText(config.error.messageText, '\n'),
  );
const options = ts.convertCompilerOptionsFromJson(
  config.config.compilerOptions,
  root,
);
if (options.errors.length)
  throw new Error(
    ts.flattenDiagnosticMessageText(options.errors[0].messageText, '\n'),
  );

function sources(directory) {
  const result = [];
  for (const entry of readdirSync(directory, { withFileTypes: true })) {
    const file = path.join(directory, entry.name);
    if (
      entry.isDirectory() &&
      !['node_modules', '__tests__'].includes(entry.name)
    )
      result.push(...sources(file));
    if (
      entry.isFile() &&
      /\.[jt]sx?$/.test(file) &&
      !/\.(?:test|spec|test-support|d)\.[jt]sx?$/.test(file)
    )
      result.push(file);
  }
  return result;
}

const files = sources(path.join(root, 'src')).sort();
if (ts.version !== manifest.dependencies.typescript)
  throw new Error(
    'Compiler version mismatch. Run npm ci in scripts/frontend-label-check.',
  );
const frontend = JSON.parse(
  readFileSync(path.join(root, 'package.json'), 'utf8'),
);
const findings = scan(
  files,
  options.options,
  new Set(Object.keys(frontend.dependencies)),
  path.join(root, 'src'),
);
for (const finding of findings) {
  const at = loc =>
    path.relative(root, loc.file) + ':' + loc.line + ':' + loc.column;
  console.log(
    at(finding.usage),
    finding.role,
    finding.kind,
    JSON.stringify(finding.wording),
    'from',
    at(finding.origin),
  );
}
console.error(
  'TypeScript',
  ts.version,
  '|',
  files.length,
  'files |',
  findings.filter(f => f.kind === 'literal').length,
  'literal findings |',
  findings.filter(f => f.kind === 'unresolved').length,
  'unresolved sources',
);
// Report-only during migration. A read or syntax error still exits nonzero.
