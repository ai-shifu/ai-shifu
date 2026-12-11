import { readFileSync, readdirSync } from 'node:fs';
import { posix } from 'node:path';
import ts from 'typescript';
import { characterEntitiesHtml4 } from 'character-entities-html4';

const jsxEntities = new Map(
  Object.entries({ ...characterEntitiesHtml4, apos: "'" }),
);

function decodeMarkup(text: string): string {
  return text.replace(
    /&(?:#(\d+)|#x([a-fA-F0-9]+)|([a-zA-Z][a-zA-Z0-9]*));/g,
    (reference, decimal, hex, name) => {
      if (name) return jsxEntities.get(name) ?? reference;
      const code = decimal ? Number(decimal) : parseInt(hex, 16);
      return code <= 0x10ffff ? String.fromCodePoint(code) : reference;
    },
  );
}

function scanFile(path: string) {
  const source = ts.createSourceFile(
    path,
    readFileSync(path, 'utf8'),
    ts.ScriptTarget.Latest,
    true,
  );
  // Ask for syntax diagnostics in this file's language, without following imports.
  const options = {
    allowJs: true,
    noResolve: true,
    noLib: true,
    types: [],
    jsx: ts.JsxEmit.Preserve,
  };
  const host = ts.createCompilerHost(options);
  host.getSourceFile = file => (file === path ? source : undefined);
  const program = ts.createProgram([path], options, host);
  const diagnostics = program.getSyntacticDiagnostics(source);
  if (diagnostics.length) {
    for (const diagnostic of diagnostics) {
      const { line, character } = source.getLineAndCharacterOfPosition(
        diagnostic.start ?? 0,
      );
      fail(
        path + ':' + (line + 1) + ':' + (character + 1),
        ts.flattenDiagnosticMessageText(diagnostic.messageText, ' '),
      );
    }
    return;
  }
  function report(
    kind: 'JSX text' | 'aria-label',
    text: string,
    offset: number,
  ) {
    if (!/\p{L}/u.test(text)) return;
    const { line, character } = source.getLineAndCharacterOfPosition(
      offset + (source.text.slice(offset).match(/^\s*/)?.[0].length ?? 0),
    );
    console.error(
      `${path}:${line + 1}:${character + 1} ${kind} ${JSON.stringify(text.trim())}`,
    );
    process.exitCode = 1;
  }

  function inspectValue(node: ts.Node, kind: 'JSX text' | 'aria-label') {
    if (ts.isJsxText(node)) {
      const text = decodeMarkup(node.text).replace(
        /[ \t]*[\r\n][ \t\r\n]*/g,
        ' ',
      );
      report(kind, text, node.getFullStart());
    } else if (ts.isStringLiteralLike(node)) {
      const text = ts.isJsxAttribute(node.parent)
        ? decodeMarkup(node.text.replace(/[\t\r\n][ \t\r\n]*/g, ' '))
        : node.text;
      report(kind, text, node.getStart(source) + 1);
    } else if (
      (ts.isJsxExpression(node) ||
        ts.isParenthesizedExpression(node) ||
        ts.isAsExpression(node) ||
        ts.isSatisfiesExpression(node) ||
        ts.isNonNullExpression(node)) &&
      node.expression
    ) {
      inspectValue(node.expression, kind);
    } else if (ts.isTemplateExpression(node)) {
      for (const piece of [
        node.head,
        ...node.templateSpans.map(span => span.literal),
      ]) {
        report(kind, piece.text, piece.getStart(source) + 1);
      }
    }
  }

  function visit(node: ts.Node) {
    if (ts.isJsxElement(node) || ts.isJsxSelfClosingElement(node)) {
      const opening = ts.isJsxElement(node) ? node.openingElement : node;
      const tag = opening.tagName.getText(source);
      if (tag === 'code') return;
      if (tag === 'style' || tag === 'script') {
        visit(opening.attributes);
        return;
      }
    }
    if (
      ts.isJsxAttribute(node) &&
      node.name.getText(source) === 'aria-label' &&
      node.initializer
    ) {
      inspectValue(node.initializer, 'aria-label');
    } else if (
      ts.isJsxText(node) ||
      (ts.isJsxExpression(node) &&
        (ts.isJsxElement(node.parent) || ts.isJsxFragment(node.parent)))
    ) {
      inspectValue(node, 'JSX text');
    }
    ts.forEachChild(node, visit);
  }
  visit(source);
}

function scanDirectory(directory: string) {
  let entries;
  try {
    entries = readdirSync(directory, { withFileTypes: true });
  } catch (error) {
    fail(directory, error);
    return;
  }
  for (const entry of entries) {
    const path = posix.join(directory, entry.name);
    if (entry.isDirectory()) {
      if (entry.name !== '__tests__') scanDirectory(path);
    } else if (
      /\.[jt]sx$/.test(entry.name) &&
      !/\.(test|spec|test-support)\.[jt]sx$/.test(entry.name)
    ) {
      try {
        scanFile(path);
      } catch (error) {
        fail(path, error);
      }
    }
  }
}
function fail(path: string, reason: unknown) {
  console.error(
    `${path}: ${reason instanceof Error ? reason.message : reason}`,
  );
  process.exitCode = 1;
}

scanDirectory('src');
