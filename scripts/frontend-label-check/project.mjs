import { readdirSync, readFileSync } from 'node:fs';
import path from 'node:path';
import ts from 'typescript';
import { scan } from './check.mts';

export function isSource(file) {
  return (
    /\.[jt]sx?$/.test(file) &&
    !/\.(?:test|spec|test-support|d)\.[jt]sx?$/.test(file) &&
    !file.split('/').some(part => ['node_modules', '__tests__'].includes(part))
  );
}

function sources(directory) {
  const result = [];
  for (const entry of readdirSync(directory, { withFileTypes: true })) {
    const file = path.join(directory, entry.name);
    if (
      entry.isDirectory() &&
      !['node_modules', '__tests__'].includes(entry.name)
    )
      result.push(...sources(file));
    if (entry.isFile() && isSource(file)) result.push(file);
  }
  return result;
}

function compilerMessage(diagnostic) {
  return ts.flattenDiagnosticMessageText(diagnostic.messageText, '\n');
}

export function scanProject(root, revision, context) {
  const configFile = path.join(root, 'tsconfig.json');
  const readFile = revision?.host.readFile ?? ts.sys.readFile;
  const config = ts.readConfigFile(configFile, readFile);
  if (config.error)
    throw new Error(configFile + ': ' + compilerMessage(config.error));
  const options = ts.convertCompilerOptionsFromJson(
    config.config.compilerOptions,
    root,
  );
  if (options.errors.length)
    throw new Error(configFile + ': ' + compilerMessage(options.errors[0]));
  const files = (revision?.files ?? sources(path.join(root, 'src'))).sort();
  const packageFile = path.join(root, 'package.json');
  let frontend;
  try {
    const contents = revision
      ? readFile(packageFile)
      : readFileSync(packageFile, 'utf8');
    if (contents === undefined) throw new Error('missing package manifest');
    frontend = JSON.parse(contents);
  } catch (error) {
    throw new Error(packageFile + ': ' + error.message);
  }
  const findings = scan(
    files,
    options.options,
    new Set(Object.keys(frontend.dependencies ?? {})),
    path.join(root, 'src'),
    { ...context, host: revision?.host },
  );
  return { files: files.length, findings };
}
