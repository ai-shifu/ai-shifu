import ts from 'typescript';
import {
  createForwarding,
  createTraceStack,
  type Bindings,
  type ValueNode,
} from './forwarded-values.mts';
import { markupLabels } from './markup.mts';

const labelAttributes = new Set([
  'alt',
  'title',
  'placeholder',
  'aria-label',
  'aria-description',
  'aria-placeholder',
  'aria-roledescription',
  'aria-valuetext',
]);

type Location = { file: string; line: number; column: number };
export type Finding = {
  kind: 'literal' | 'unresolved';
  wording: string;
  role: string;
  usage: Location;
  origin: Location;
};

function location(node: ts.Node, offset = node.getStart()): Location {
  const file = node.getSourceFile();
  const { line, character } = file.getLineAndCharacterOfPosition(offset);
  return { file: file.fileName, line: line + 1, column: character + 1 };
}

function importSource(node: ts.Node | undefined): string | undefined {
  while (node && !ts.isImportDeclaration(node)) node = node.parent;
  if (
    node &&
    ts.isImportDeclaration(node) &&
    ts.isStringLiteral(node.moduleSpecifier)
  ) {
    return node.moduleSpecifier.text;
  }
}

function returnedExpressions(body: ts.ConciseBody): ts.Expression[] {
  if (!ts.isBlock(body)) return [body];
  const values: ts.Expression[] = [];
  function visit(node: ts.Node) {
    if (ts.isFunctionLike(node)) return;
    if (ts.isReturnStatement(node) && node.expression)
      values.push(node.expression);
    else ts.forEachChild(node, visit);
  }
  visit(body);
  return values;
}

export function scan(
  files: string[],
  options: ts.CompilerOptions,
  packages: ReadonlySet<string> = new Set(),
): Finding[] {
  // Only application declarations participate in tracing. Dependency contents
  // may be absent in CI and must not change a finding on a developer machine.
  const settings = {
    ...options,
    noLib: true,
    noEmit: true,
    types: [],
    allowJs: true,
  };
  const host = ts.createCompilerHost(settings, true);
  const fileExists = host.fileExists;
  host.fileExists = file =>
    !file.includes('/node_modules/') && fileExists(file);
  const program = ts.createProgram(files, settings, host);
  const checker = program.getTypeChecker();
  const findings: Finding[] = [];
  const seen = new Set<string>();

  function comesFromLibrary(node: ts.Node): boolean {
    // Follow the import binding, including named subpath exports. A local
    // component with the same name as a package component stays local.
    while (
      ts.isPropertyAccessExpression(node) ||
      ts.isElementAccessExpression(node)
    ) {
      node = node.expression;
    }
    if (!ts.isIdentifier(node)) return false;
    const decl = checker.getSymbolAtLocation(node)?.declarations?.[0];
    if (
      !decl ||
      !(
        ts.isImportSpecifier(decl) ||
        ts.isImportClause(decl) ||
        ts.isNamespaceImport(decl)
      )
    )
      return false;
    const source = importSource(decl);
    if (!source) return false;
    const parts = source.split('/');
    const packageName = parts
      .slice(0, source.startsWith('@') ? 2 : 1)
      .join('/');
    return packages.has(packageName);
  }

  function declaration(name: ts.Node) {
    let symbol = ts.isShorthandPropertyAssignment(name.parent)
      ? checker.getShorthandAssignmentValueSymbol(name.parent)
      : checker.getSymbolAtLocation(name);
    if (symbol && symbol.flags & ts.SymbolFlags.Alias)
      symbol = checker.getAliasedSymbol(symbol);
    return symbol?.valueDeclaration;
  }

  function isPickerHook(node: ts.Expression): boolean {
    const hook = checker.getSymbolAtLocation(node)?.declarations?.[0];
    return (
      !!hook &&
      ts.isImportSpecifier(hook) &&
      (hook.propertyName ?? hook.name).text === 'useTranslation' &&
      importSource(hook) === 'react-i18next'
    );
  }

  const forwarding = createForwarding(
    checker,
    declaration,
    isPickerHook,
    returnedExpressions,
  );

  function memoizedExpressions(
    node: ts.CallExpression,
  ): ts.Expression[] | undefined {
    const hook = checker.getSymbolAtLocation(node.expression)
      ?.declarations?.[0];
    const callback = node.arguments[0];
    if (
      hook &&
      ts.isImportSpecifier(hook) &&
      (hook.propertyName ?? hook.name).text === 'useMemo' &&
      importSource(hook) === 'react' &&
      callback &&
      (ts.isArrowFunction(callback) || ts.isFunctionExpression(callback))
    ) {
      return returnedExpressions(callback.body);
    }
  }

  function inspect(
    root: ts.Expression | ts.JsxText,
    role: string,
    asMarkup = false,
    useNode: ts.Node = root,
  ) {
    const active = createTraceStack();
    const usage = location(useNode);
    let output = { role, markup: asMarkup };

    function record(
      node: ts.Node,
      wording: string,
      kind: Finding['kind'],
      offset?: number,
    ) {
      const text = wording.trim().replace(/\s+/g, ' ');
      if (kind === 'literal' && !/\p{L}/u.test(text)) return;
      const finding = {
        kind,
        wording: text,
        role: output.role,
        usage,
        origin: location(node, offset),
      };
      const key = JSON.stringify(finding);
      if (!seen.has(key)) {
        seen.add(key);
        findings.push(finding);
      }
    }
    function trace(node: ts.Expression | ts.JsxText, bindings: Bindings): void {
      if (!active.enter(node, bindings)) {
        record(node, 'recursive value', 'unresolved');
        return;
      }
      try {
        if (
          output.markup &&
          (ts.isStringLiteralLike(node) || ts.isTemplateExpression(node))
        ) {
          const previousOutput = output;
          try {
            for (const label of markupLabels(node, labelAttributes)) {
              output = {
                role: label.role,
                markup: label.role === 'HTML visible text',
              };
              if ('expression' in label) trace(label.expression, bindings);
              else record(label.origin, label.wording, 'literal', label.offset);
            }
          } finally {
            output = previousOutput;
          }
        } else if (ts.isStringLiteralLike(node) || ts.isJsxText(node)) {
          record(node, node.text, 'literal');
        } else if (
          (ts.isArrowFunction(node) || ts.isFunctionExpression(node)) &&
          role.startsWith('labels.')
        ) {
          for (const result of returnedExpressions(node.body))
            trace(result, bindings);
        } else if (ts.isConditionalExpression(node)) {
          trace(node.whenTrue, bindings);
          trace(node.whenFalse, bindings);
        } else if (
          ts.isParenthesizedExpression(node) ||
          ts.isAsExpression(node) ||
          ts.isSatisfiesExpression(node) ||
          ts.isNonNullExpression(node)
        ) {
          trace(node.expression, bindings);
        } else if (ts.isBinaryExpression(node)) {
          const op = node.operatorToken.kind;
          if (
            [
              ts.SyntaxKind.BarBarToken,
              ts.SyntaxKind.QuestionQuestionToken,
              ts.SyntaxKind.PlusToken,
            ].includes(op)
          ) {
            trace(node.left, bindings);
            trace(node.right, bindings);
          } else if (op === ts.SyntaxKind.AmpersandAmpersandToken)
            trace(node.right, bindings);
        } else if (ts.isTemplateExpression(node)) {
          record(node.head, node.head.text, 'literal');
          for (const span of node.templateSpans) {
            trace(span.expression, bindings);
            record(span.literal, span.literal.text, 'literal');
          }
        } else if (
          ts.isIdentifier(node) ||
          ts.isPropertyAccessExpression(node) ||
          ts.isElementAccessExpression(node)
        ) {
          if (comesFromLibrary(node)) return;
          for (const result of forwarding.resolve({ node, bindings })) {
            if (result.kind === 'unknown') {
              if (!comesFromLibrary(result.node))
                record(
                  result.node,
                  result.operation ?? result.node.getText(),
                  'unresolved',
                );
            } else if (result.kind === 'value') {
              if (
                ts.isFunctionDeclaration(result.node) ||
                ts.isMethodDeclaration(result.node)
              )
                record(node, node.getText(), 'unresolved');
              else trace(result.node, result.bindings);
            }
          }
        } else if (ts.isCallExpression(node)) {
          if (output.markup) {
            const memoized = memoizedExpressions(node);
            if (memoized) {
              for (const value of memoized) trace(value, bindings);
              return;
            }
          }
          // Arguments may supply the displayed words. Keep opaque calls with
          // inputs unresolved rather than trusting the package name.
          if (!node.arguments.length && comesFromLibrary(node.expression))
            return;
          for (const result of forwarding.resolve({
            node: node.expression,
            bindings,
          })) {
            if (result.kind === 'picker') continue;
            if (
              result.kind === 'value' &&
              forwarding.isCallable(result.node) &&
              result.node.body
            ) {
              for (const value of forwarding.bindCall(
                result.node,
                node.arguments,
                bindings,
                result.bindings,
              ))
                trace(value.node, value.bindings);
            } else if (result.kind !== 'missing') {
              const unknown = result.kind === 'unknown' && result.operation;
              if (unknown) record(result.node, unknown, 'unresolved');
              else record(node, node.expression.getText() + '()', 'unresolved');
            }
          }
        } else if (
          !ts.isJsxElement(node) &&
          !ts.isJsxSelfClosingElement(node) &&
          !ts.isJsxFragment(node) &&
          !ts.isNumericLiteral(node) &&
          ![
            ts.SyntaxKind.NullKeyword,
            ts.SyntaxKind.TrueKeyword,
            ts.SyntaxKind.FalseKeyword,
          ].includes(node.kind)
        ) {
          record(node, ts.SyntaxKind[node.kind], 'unresolved');
        }
      } finally {
        active.leave(node, bindings);
      }
    }
    trace(root, new Map());
  }

  function libraryLabelProp(name: string): boolean {
    return (
      name === 'label' ||
      name === 'children' ||
      name.endsWith('Label') ||
      labelAttributes.has(name)
    );
  }

  // Inspect only values in the library control's label map; the object keys
  // select which control to override. A callback supplies the displayed value.
  function inspectLibraryProp(name: string, value: ts.Expression) {
    if (name !== 'labels' && !libraryLabelProp(name)) return;
    if (name !== 'labels') {
      inspect(value, name);
      return;
    }
    inspectObject(
      value,
      (key, item) => inspect(item, 'labels.' + key),
      () => inspect(value, name),
    );
  }

  function inspectObject(
    value: ts.Expression,
    property: (name: string, item: ts.Expression) => void,
    unknown: () => void,
    visited = new Set<ts.Node>(),
  ): void {
    if (visited.has(value)) return unknown();
    visited.add(value);
    if (ts.isObjectLiteralExpression(value)) {
      for (const member of value.properties) {
        if (ts.isSpreadAssignment(member))
          inspectObject(member.expression, property, unknown, visited);
        else if (ts.isPropertyAssignment(member))
          property(
            member.name.getText().replace(/^['"]|['"]$/g, ''),
            member.initializer,
          );
        else if (ts.isShorthandPropertyAssignment(member))
          property(member.name.text, member.name);
        else if (ts.isMethodDeclaration(member) && member.body) {
          for (const result of returnedExpressions(member.body))
            property(member.name.getText(), result);
        } else unknown();
      }
    } else if (
      ts.isAsExpression(value) ||
      ts.isSatisfiesExpression(value) ||
      ts.isParenthesizedExpression(value)
    ) {
      inspectObject(value.expression, property, unknown, visited);
    } else {
      const decl = declaration(value);
      if (decl && ts.isVariableDeclaration(decl) && decl.initializer)
        inspectObject(decl.initializer, property, unknown, visited);
      else unknown();
    }
    visited.delete(value);
  }

  const forwardedCandidates: { node: ValueNode; role: string }[] = [];

  function inspectChild(node: ValueNode, parent: ts.Node) {
    if (
      ts.isJsxElement(parent) &&
      forwarding.localComponents.has(parent.openingElement)
    )
      forwardedCandidates.push({ node, role: 'visible text' });
    else inspect(node, 'visible text');
  }

  function inspectLessonButtonMarkup(
    callee: ts.Expression,
    props: ts.Expression,
  ) {
    // The learner projection inserts this argument into MarkdownFlow content.
    // Resolve the actual export so that unrelated markup strings stay outside
    // the scan, even if their variable or function names match.
    const projection = declaration(callee);
    if (
      !projection ||
      !(
        ts.isFunctionDeclaration(projection) ||
        ts.isVariableDeclaration(projection)
      ) ||
      !projection.name ||
      projection.name.getText() !== 'projectReadModeItems' ||
      !projection
        .getSourceFile()
        .fileName.endsWith(
          '/src/app/c/[[...id]]/components/chat/chat-ui-mode-projection.ts',
        )
    )
      return;
    inspectObject(
      props,
      (name, value) => {
        if (name === 'askButtonMarkup')
          inspect(
            value,
            'lesson button HTML',
            true,
            ts.isObjectLiteralExpression(props) ? value : props,
          );
      },
      () => inspect(props, 'lesson button HTML', true),
    );
  }

  function visit(node: ts.Node): void {
    if (ts.isJsxText(node)) inspectChild(node, node.parent);
    else if (
      ts.isJsxExpression(node) &&
      !ts.isJsxAttribute(node.parent) &&
      node.expression
    )
      inspectChild(node.expression, node.parent);
    else if (ts.isJsxAttribute(node) && node.initializer) {
      const name = node.name.getText();
      const init = node.initializer;
      const value = ts.isJsxExpression(init) ? init.expression : init;
      const tag = node.parent.parent.tagName;
      if (
        value &&
        name === 'dangerouslySetInnerHTML' &&
        ts.isIdentifier(tag) &&
        /^[a-z]/.test(tag.text)
      ) {
        inspectObject(
          value,
          (key, item) => {
            if (key === '__html')
              inspect(
                item,
                'rendered HTML',
                true,
                ts.isObjectLiteralExpression(value) ? item : node,
              );
          },
          () => inspect(value, 'rendered HTML', true, node),
        );
      } else if (value && labelAttributes.has(name)) {
        if (forwarding.localComponents.has(node.parent.parent))
          forwardedCandidates.push({ node: value, role: name });
        else inspect(value, name);
      } else if (value && comesFromLibrary(node.parent.parent.tagName))
        inspectLibraryProp(name, value);
    } else if (
      ts.isJsxSpreadAttribute(node) &&
      comesFromLibrary(node.parent.parent.tagName)
    ) {
      inspectObject(node.expression, inspectLibraryProp, () =>
        inspect(node.expression, 'library control props'),
      );
    } else if (ts.isCallExpression(node) && node.arguments[0]) {
      const name = node.expression.getText();
      const first = node.arguments[0];
      inspectLessonButtonMarkup(node.expression, first);
      if (name === 'confirm' || name === 'window.confirm')
        inspect(first, 'confirmation');
      if (name === 'toast' && ts.isObjectLiteralExpression(first)) {
        for (const prop of first.properties) {
          if (
            ts.isPropertyAssignment(prop) &&
            ['title', 'description'].includes(prop.name.getText())
          ) {
            inspect(prop.initializer, 'toast ' + prop.name.getText());
          }
        }
      }
    }
    ts.forEachChild(node, visit);
  }
  const sources = files.map(file => {
    const source = program.getSourceFile(file);
    if (!source) throw new Error('Could not read ' + file);
    for (const diagnostic of program.getSyntacticDiagnostics(source)) {
      throw new Error(
        file +
          ': ' +
          ts.flattenDiagnosticMessageText(diagnostic.messageText, '\n'),
      );
    }
    return source;
  });
  for (const source of sources) forwarding.index(source);
  for (const source of sources) visit(source);
  for (const candidate of forwardedCandidates) {
    if (!forwarding.forwardedInputs.has(candidate.node))
      inspect(candidate.node, candidate.role);
  }
  return findings;
}
