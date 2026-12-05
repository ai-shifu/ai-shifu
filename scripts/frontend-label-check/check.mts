import ts from 'typescript';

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

function location(node: ts.Node): Location {
  const file = node.getSourceFile();
  const { line, character } = file.getLineAndCharacterOfPosition(
    node.getStart(file),
  );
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
  const returns = new Map<ts.ConciseBody, ts.Expression[]>();
  type Bindings = ReadonlyMap<ts.Node, ts.Expression>;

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
    let symbol = checker.getSymbolAtLocation(name);
    if (symbol && symbol.flags & ts.SymbolFlags.Alias)
      symbol = checker.getAliasedSymbol(symbol);
    return symbol?.valueDeclaration;
  }

  function translated(callee: ts.Expression, bindings: Bindings): boolean {
    const visited = new Set<ts.Node>();
    let decl = declaration(callee);
    while (decl && !visited.has(decl)) {
      visited.add(decl);
      const argument = bindings.get(decl);
      if (argument) {
        decl = declaration(argument);
        continue;
      }
      if (
        ts.isVariableDeclaration(decl) &&
        decl.initializer &&
        ts.isIdentifier(decl.initializer)
      ) {
        decl = declaration(decl.initializer);
        continue;
      }
      if (
        !ts.isBindingElement(decl) ||
        (decl.propertyName ?? decl.name).getText() !== 't'
      )
        return false;
      const owner = decl.parent.parent;
      if (
        !ts.isVariableDeclaration(owner) ||
        !owner.initializer ||
        !ts.isCallExpression(owner.initializer)
      )
        return false;
      const hook = checker.getSymbolAtLocation(owner.initializer.expression)
        ?.declarations?.[0];
      return (
        !!hook &&
        ts.isImportSpecifier(hook) &&
        (hook.propertyName ?? hook.name).text === 'useTranslation' &&
        importSource(hook) === 'react-i18next'
      );
    }
    return false;
  }

  function inspect(root: ts.Expression | ts.JsxText, role: string) {
    const active = new Set<ts.Node>();
    const usage = location(root);
    function record(node: ts.Node, wording: string, kind: Finding['kind']) {
      const text = wording.trim().replace(/\s+/g, ' ');
      if (kind === 'literal' && !/\p{L}/u.test(text)) return;
      const finding = {
        kind,
        wording: text,
        role,
        usage,
        origin: location(node),
      };
      const key = JSON.stringify(finding);
      if (!seen.has(key)) {
        seen.add(key);
        findings.push(finding);
      }
    }
    function trace(node: ts.Expression | ts.JsxText, bindings: Bindings): void {
      if (active.has(node)) {
        record(node, 'recursive value', 'unresolved');
        return;
      }
      active.add(node);
      try {
        if (ts.isStringLiteralLike(node) || ts.isJsxText(node)) {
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
          const ref = ts.isPropertyAccessExpression(node)
            ? node.name
            : ts.isElementAccessExpression(node)
              ? node.argumentExpression
              : node;
          const decl = declaration(ref);
          const value = decl && bindings.get(decl);
          if (value) trace(value, bindings);
          else if (
            decl &&
            (ts.isVariableDeclaration(decl) || ts.isPropertyAssignment(decl)) &&
            decl.initializer
          ) {
            trace(decl.initializer, bindings);
          } else if (node.getText() !== 'undefined')
            record(node, node.getText(), 'unresolved');
        } else if (ts.isCallExpression(node)) {
          if (translated(node.expression, bindings)) return;
          // Arguments may supply the displayed words. Keep opaque calls with
          // inputs unresolved rather than trusting the package name.
          if (!node.arguments.length && comesFromLibrary(node.expression))
            return;
          const callee = ts.isPropertyAccessExpression(node.expression)
            ? node.expression.name
            : node.expression;
          let target: ts.Node | undefined = declaration(callee);
          if (target && ts.isVariableDeclaration(target))
            target = target.initializer;
          if (
            target &&
            (ts.isFunctionDeclaration(target) ||
              ts.isArrowFunction(target) ||
              ts.isFunctionExpression(target) ||
              ts.isMethodDeclaration(target)) &&
            target.body
          ) {
            const next = new Map(bindings);
            for (const [i, param] of target.parameters.entries()) {
              const value = node.arguments[i] ?? param.initializer;
              if (value) next.set(param, value);
            }
            const values =
              returns.get(target.body) ?? returnedExpressions(target.body);
            returns.set(target.body, values);
            for (const value of values) trace(value, next);
          } else record(node, node.expression.getText() + '()', 'unresolved');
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
        active.delete(node);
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

  function visit(node: ts.Node): void {
    if (ts.isJsxText(node)) inspect(node, 'visible text');
    else if (
      ts.isJsxExpression(node) &&
      !ts.isJsxAttribute(node.parent) &&
      node.expression
    )
      inspect(node.expression, 'visible text');
    else if (ts.isJsxAttribute(node) && node.initializer) {
      const name = node.name.getText();
      const init = node.initializer;
      const value = ts.isJsxExpression(init) ? init.expression : init;
      if (value && labelAttributes.has(name)) inspect(value, name);
      else if (value && comesFromLibrary(node.parent.parent.tagName))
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
  for (const file of files) {
    const source = program.getSourceFile(file);
    if (!source) throw new Error('Could not read ' + file);
    for (const diagnostic of program.getSyntacticDiagnostics(source)) {
      throw new Error(
        file +
          ': ' +
          ts.flattenDiagnosticMessageText(diagnostic.messageText, '\n'),
      );
    }
    visit(source);
  }
  return findings;
}
