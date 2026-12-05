import ts from 'typescript';
import { collectionItem, jsxMapCollection } from './collection-values.mts';
import {
  createForwarding,
  createTraceStack,
  type Bindings,
  type BoundValue,
  type ValueNode,
} from './forwarded-values.mts';
import { markupLabels } from './markup.mts';
import { createSourceBoundary } from './source-boundaries.mts';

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

function moduleSource(node: ts.Node | undefined): string | undefined {
  while (node && !ts.isImportDeclaration(node) && !ts.isExportDeclaration(node))
    node = node.parent;
  if (
    node &&
    (ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) &&
    node.moduleSpecifier &&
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

type RevisionHost = Pick<
  ts.CompilerHost,
  'readFile' | 'fileExists' | 'directoryExists' | 'getDirectories' | 'realpath'
>;

type ScanContext = {
  inspectProgram?: (program: ts.Program) => void;
  host?: RevisionHost;
};

export function scan(
  files: string[],
  options: ts.CompilerOptions,
  packages: ReadonlySet<string> = new Set(),
  sourceRoot?: string,
  context?: ScanContext,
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
  if (context?.host) Object.assign(host, context.host);
  if (sourceRoot) {
    const projectRoot = ts.sys.resolvePath(sourceRoot + '/..');
    host.getCurrentDirectory = () => projectRoot;
  }
  const fileExists = host.fileExists;
  host.fileExists = file =>
    !file.includes('/node_modules/') && fileExists(file);
  const program = ts.createProgram(files, settings, host);
  context?.inspectProgram?.(program);
  const checker = program.getTypeChecker();
  const findings: Finding[] = [];
  const seen = new Set<string>();

  const libraryOrigins = new WeakMap<ts.Node, boolean>();
  function comesFromLibrary(node: ts.Node): boolean {
    const cached = libraryOrigins.get(node);
    if (cached !== undefined) return cached;
    const result = libraryOrigin(node);
    libraryOrigins.set(node, result);
    return result;
  }

  function libraryOrigin(node: ts.Node): boolean {
    if (ts.isPropertyAccessExpression(node)) {
      if (comesFromLibrary(node.name)) return true;
      return comesFromLibrary(node.expression);
    }
    if (ts.isElementAccessExpression(node)) {
      return (
        ts.isStringLiteralLike(node.argumentExpression) &&
        comesFromLibrary(node.expression)
      );
    }
    if (!ts.isIdentifier(node)) return false;
    let symbol = checker.getSymbolAtLocation(node);
    if (!symbol || !(symbol.flags & ts.SymbolFlags.Alias)) return false;
    const visited = new Set<ts.Symbol>();
    // Follow one alias at a time so a local re-export stays visible when
    // the external dependency itself is absent.
    while (
      symbol &&
      symbol.flags & ts.SymbolFlags.Alias &&
      !visited.has(symbol)
    ) {
      visited.add(symbol);
      const source = moduleSource(symbol.declarations?.[0]);
      if (source) {
        const packageName = source
          .split('/')
          .slice(0, source.startsWith('@') ? 2 : 1)
          .join('/');
        if (packages.has(packageName)) return true;
      }
      symbol = checker.getImmediateAliasedSymbol(symbol);
    }
    return false;
  }

  const declarations = new WeakMap<ts.Node, ts.Declaration | null>();
  function declaration(name: ts.Node): ts.Declaration | undefined {
    const cached = declarations.get(name);
    if (cached !== undefined) return cached ?? undefined;
    let symbol = ts.isShorthandPropertyAssignment(name.parent)
      ? checker.getShorthandAssignmentValueSymbol(name.parent)
      : checker.getSymbolAtLocation(name);
    if (symbol && symbol.flags & ts.SymbolFlags.Alias)
      symbol = checker.getAliasedSymbol(symbol);
    const value = symbol?.valueDeclaration;
    declarations.set(name, value ?? null);
    return value;
  }

  function isPickerHook(node: ts.Expression): boolean {
    const hook = checker.getSymbolAtLocation(node)?.declarations?.[0];
    return (
      !!hook &&
      ts.isImportSpecifier(hook) &&
      (hook.propertyName ?? hook.name).text === 'useTranslation' &&
      moduleSource(hook) === 'react-i18next'
    );
  }

  const forwarding = createForwarding(
    checker,
    declaration,
    isPickerHook,
    comesFromLibrary,
    returnedExpressions,
    createSourceBoundary(program, sourceRoot, declaration),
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
      moduleSource(hook) === 'react' &&
      callback &&
      (ts.isArrowFunction(callback) || ts.isFunctionExpression(callback))
    ) {
      return returnedExpressions(callback.body);
    }
  }

  const empty: Bindings = new Map();

  function report(
    use: ts.Node,
    origin: ts.Node,
    role: string,
    wording: string,
    kind: Finding['kind'],
    offset?: number,
  ) {
    const text = wording.trim().replace(/\s+/g, ' ');
    if (kind === 'literal' && !/\p{L}/u.test(text)) return;
    const finding = {
      kind,
      wording: text,
      role,
      usage: location(use),
      origin: location(origin, offset),
    };
    const key = JSON.stringify(finding);
    if (!seen.has(key)) {
      seen.add(key);
      findings.push(finding);
    }
  }

  function displaysLinkTarget(use: ts.Node): boolean {
    const container = use.parent;
    if (!ts.isIdentifier(use) || !ts.isJsxExpression(container)) return false;
    const link = container.parent;
    if (!ts.isJsxElement(link) || link.openingElement.tagName.getText() !== 'a')
      return false;
    for (const attr of [
      ...link.openingElement.attributes.properties,
    ].reverse()) {
      if (ts.isJsxSpreadAttribute(attr)) return false;
      if (attr.name.getText() !== 'href') continue;
      const init = attr.initializer;
      const target = init && ts.isJsxExpression(init) && init.expression;
      const symbol = checker.getSymbolAtLocation(use);
      return (
        !!symbol && !!target && checker.getSymbolAtLocation(target) === symbol
      );
    }
    return false;
  }

  function displaysTemplateToken(use: ts.Node): boolean {
    const container = ts.isJsxExpression(use.parent)
      ? use.parent.parent
      : use.parent;
    if (
      !ts.isJsxElement(container) ||
      container.openingElement.tagName.getText() !== 'code'
    )
      return false;
    for (const attr of [
      ...container.openingElement.attributes.properties,
    ].reverse()) {
      if (ts.isJsxSpreadAttribute(attr)) return false;
      if (attr.name.getText() !== 'translate') continue;
      return (
        !!attr.initializer &&
        ts.isStringLiteral(attr.initializer) &&
        attr.initializer.text === 'no'
      );
    }
    return false;
  }

  function inspect(
    root: ValueNode,
    role: string,
    bindings: Bindings = empty,
    use: ts.Node = root,
    asMarkup = false,
  ) {
    const active = createTraceStack();
    let output = { role, markup: asMarkup };
    const showsLinkTarget = role === 'visible text' && displaysLinkTarget(use);
    const showsTemplateToken =
      role === 'visible text' && displaysTemplateToken(use);

    function record(
      node: ts.Node,
      wording: string,
      kind: Finding['kind'],
      offset?: number,
    ) {
      if (
        showsLinkTarget &&
        kind === 'literal' &&
        ts.isStringLiteralLike(node) &&
        /^https?:\/\//i.test(wording) &&
        URL.canParse(wording)
      )
        return;
      if (
        showsTemplateToken &&
        kind === 'literal' &&
        (ts.isStringLiteralLike(node) || ts.isJsxText(node)) &&
        /^\$\{[A-Za-z_][A-Za-z_0-9]*\}$/.test(wording.trim())
      )
        return;
      report(use, node, output.role, wording, kind, offset);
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
          ts.isNonNullExpression(node) ||
          ts.isAwaitExpression(node)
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
          for (const result of forwarding.resolve({ node, bindings })) {
            if (result.kind === 'unknown') {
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
          const collection = jsxMapCollection(node, returnedExpressions);
          if (collection) {
            // Nested JSX is checked at its own usage. Resolve the mapped
            // collection here so an opaque operation still gets reported.
            const elements = [
              ...forwarding.resolve({ node: collection, bindings }, false, [
                collectionItem,
              ]),
            ];
            if (
              elements.some(
                element =>
                  element.kind === 'boundary' ||
                  (element.kind === 'value' &&
                    ts.isObjectLiteralExpression(element.node)),
              )
            ) {
              for (const element of elements) {
                if (element.kind === 'unknown')
                  record(
                    element.node,
                    element.operation ?? element.node.getText(),
                    'unresolved',
                  );
              }
              return;
            }
          }
          if (output.markup) {
            const memoized = memoizedExpressions(node);
            if (memoized) {
              for (const value of memoized) trace(value, bindings);
              return;
            }
          }
          // Arguments may supply the displayed words. Keep opaque calls with
          // inputs unresolved rather than trusting the package name.
          for (const result of forwarding.resolve({
            node: node.expression,
            bindings,
          })) {
            if (
              result.kind === 'picker' ||
              (result.kind === 'provider' && !node.arguments.length)
            )
              continue;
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
    trace(root, bindings);
  }

  const libraryControls = new WeakMap<ts.JsxTagNameExpression, boolean>();
  function isLibraryControl(node: ts.JsxTagNameExpression): boolean {
    if (
      ts.isJsxNamespacedName(node) ||
      (ts.isIdentifier(node) && /^[a-z]/.test(node.text))
    )
      return false;
    const cached = libraryControls.get(node);
    if (cached !== undefined) return cached;
    for (const result of forwarding.resolve({ node, bindings: empty })) {
      if (result.kind === 'provider') {
        libraryControls.set(node, true);
        return true;
      }
    }
    libraryControls.set(node, false);
    return false;
  }

  function libraryLabelProp(name: string): boolean {
    return (
      name === 'label' ||
      name === 'children' ||
      name.endsWith('Label') ||
      labelAttributes.has(name)
    );
  }

  // The keys in a label map identify the controls to override. Only the
  // values, which can be callbacks, supply the displayed words.
  function inspectLibraryProp(
    name: string,
    value: BoundValue,
    use: ValueNode = value.node,
  ) {
    if (name === 'labels') {
      inspectObject(
        value,
        (key, item) => inspect(item.node, 'labels.' + key, item.bindings, use),
        'labels',
        use,
      );
    } else if (libraryLabelProp(name)) {
      inspect(value.node, name, value.bindings, use);
    }
  }

  function inspectObject(
    root: BoundValue,
    property: (name: string, item: BoundValue) => void,
    role: string,
    use: ts.Node = root.node,
  ): void {
    const active = createTraceStack();
    function unknown(node: ts.Node, operation = node.getText()) {
      report(use, node, role, operation, 'unresolved');
    }

    function visit(value: BoundValue): void {
      const { node, bindings } = value;
      if (!active.enter(node, bindings)) {
        unknown(node, 'recursive object');
        return;
      }
      try {
        for (const result of forwarding.resolve(value, true)) {
          if (result.kind === 'unknown') {
            unknown(result.node, result.operation);
          } else if (result.kind === 'component-props') {
            for (const attr of result.caller.attributes.properties) {
              if (ts.isJsxSpreadAttribute(attr)) {
                visit({ node: attr.expression, bindings: empty });
              } else if (attr.initializer) {
                const init = attr.initializer;
                const input = ts.isJsxExpression(init) ? init.expression : init;
                if (input) {
                  if (labelAttributes.has(attr.name.getText()))
                    forwarding.forwardedInputs.add(input);
                  property(attr.name.getText(), {
                    node: input,
                    bindings: empty,
                  });
                }
              }
            }
          } else if (result.kind === 'value') {
            const object = result.node;
            const scope = result.bindings;
            if (ts.isObjectLiteralExpression(object)) {
              for (const member of object.properties) {
                if (ts.isSpreadAssignment(member)) {
                  visit({ node: member.expression, bindings: scope });
                } else if (ts.isPropertyAssignment(member)) {
                  property(member.name.getText().replace(/^['"]|['"]$/g, ''), {
                    node: member.initializer,
                    bindings: scope,
                  });
                } else if (ts.isShorthandPropertyAssignment(member)) {
                  property(member.name.text, {
                    node: member.name,
                    bindings: scope,
                  });
                } else if (ts.isMethodDeclaration(member) && member.body) {
                  for (const node of returnedExpressions(member.body))
                    property(member.name.getText(), { node, bindings: scope });
                } else unknown(member);
              }
            } else if (ts.isConditionalExpression(object)) {
              visit({ node: object.whenTrue, bindings: scope });
              visit({ node: object.whenFalse, bindings: scope });
            } else if (
              !ts.isJsxText(object) &&
              object.kind !== ts.SyntaxKind.NullKeyword
            ) {
              unknown(object);
            }
          }
        }
      } finally {
        active.leave(node, bindings);
      }
    }
    visit(root);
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
      { node: props, bindings: empty },
      (name, value) => {
        if (name === 'askButtonMarkup')
          inspect(
            value.node,
            'lesson button HTML',
            value.bindings,
            ts.isObjectLiteralExpression(props) ? value.node : props,
            true,
          );
      },
      'lesson button HTML',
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
          { node: value, bindings: empty },
          (key, item) => {
            if (key === '__html')
              inspect(
                item.node,
                'rendered HTML',
                item.bindings,
                ts.isObjectLiteralExpression(value) ? item.node : node,
                true,
              );
          },
          'rendered HTML',
          node,
        );
      } else if (value && labelAttributes.has(name)) {
        if (forwarding.localComponents.has(node.parent.parent))
          forwardedCandidates.push({ node: value, role: name });
        else inspect(value, name);
      } else if (value && isLibraryControl(node.parent.parent.tagName))
        inspectLibraryProp(name, { node: value, bindings: empty });
    } else if (
      ts.isJsxSpreadAttribute(node) &&
      isLibraryControl(node.parent.parent.tagName)
    ) {
      inspectObject(
        { node: node.expression, bindings: empty },
        (name, value) => inspectLibraryProp(name, value, node.expression),
        'library control props',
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
