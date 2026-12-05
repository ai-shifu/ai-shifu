import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { parseArgs } from 'node:util';
import ts from 'typescript';
import { compare, snapshot } from './comparison.mjs';
import { scanProject } from './project.mjs';
import { baselineFile } from './revision.mjs';
import manifest from './package.json' with { type: 'json' };

function main() {
  const { values } = parseArgs({
    options: {
      root: { type: 'string' },
      base: { type: 'string' },
      head: { type: 'string' },
      staged: { type: 'boolean' },
      enforce: { type: 'boolean' },
      snapshot: { type: 'string' },
    },
  });
  const root = values.root
    ? path.resolve(values.root)
    : fileURLToPath(new URL('../../src/web/', import.meta.url));
  if (ts.version !== manifest.dependencies.typescript)
    throw new Error(
      'Compiler version mismatch. Run npm ci in scripts/frontend-label-check.',
    );
  const comparing = values.base !== undefined;
  const explicitHead = values.head !== undefined;
  if (values.snapshot !== undefined) {
    if (comparing || explicitHead || values.staged || values.enforce)
      throw new Error('Use --snapshot separately from comparison options.');
    console.log(JSON.stringify(snapshot(root, values.snapshot), null, 2));
    return;
  }
  if ((explicitHead || values.staged || values.enforce) && !comparing)
    throw new Error('Use --base with --head, --staged or --enforce.');
  if (explicitHead && values.staged)
    throw new Error('Use either --head or --staged.');

  const result = comparing ? compare(root, values) : scanProject(root);
  const at = loc =>
    (comparing ? loc.file : path.relative(root, loc.file)) +
    ':' +
    loc.line +
    ':' +
    loc.column;
  for (const finding of result.findings) {
    console.log(
      at(finding.usage),
      finding.role,
      finding.kind,
      JSON.stringify(finding.wording),
      'from',
      at(finding.origin),
    );
  }
  const literals = result.findings.filter(f => f.kind === 'literal').length;
  console.error(
    'TypeScript',
    ts.version,
    '|',
    result.files,
    'files |',
    literals,
    'literal findings |',
    result.findings.length - literals,
    'unresolved sources',
  );
  if (result.baselineChanged)
    console.error(
      baselineFile + ': preserve the label baseline from the target revision.',
    );
  if (values.enforce && (literals || result.baselineChanged))
    process.exitCode = 1;
}

try {
  main();
} catch (error) {
  console.error('Frontend label check incomplete: ' + error.message);
  process.exitCode = 1;
}
