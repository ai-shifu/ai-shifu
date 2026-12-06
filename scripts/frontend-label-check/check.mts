import ts from 'typescript';
import { collectionItem, jsxMapCollection } from './collection-values.mts';
import {
  createForwarding,
  createTraceStack,
  propertyName,
  type Bindings,
  type BoundValue,
  type ValueNode,
} from './forwarded-values.mts';
import {
  decodeJsxEntities,
  hasVisibleContents,
  markupLabels,
} from './markup.mts';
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

  function applicationFunction(node: ts.Node | undefined, file: string) {
    if (
      node &&
      ts.isFunctionDeclaration(node) &&
      (sourceRoot
        ? node.getSourceFile().fileName === sourceRoot + '/' + file
        : node.getSourceFile().fileName.endsWith('/src/' + file))
    )
      return node.name?.text;
  }

  function isAlertHook(node: ts.Expression): boolean {
    return (
      applicationFunction(
        declaration(node),
        'components/ui/AlertProvider.tsx',
      ) === 'useAlert'
    );
  }

  const forwarding = createForwarding(
    checker,
    declaration,
    isPickerHook,
    isAlertHook,
    comesFromLibrary,
    returnedExpressions,
    createSourceBoundary(program, sourceRoot, declaration),
    target =>
      !target.getSourceFile().fileName.endsWith('/src/hooks/use-toast.tsx'),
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
          const jsxSource =
            ts.isJsxText(node) || ts.isJsxAttribute(node.parent);
          const wording = jsxSource ? decodeJsxEntities(node.text) : node.text;
          record(node, wording, 'literal');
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
            if (result.kind === 'picker') {
              function everyBranch(
                input: BoundValue,
                accept: (value: BoundValue) => boolean,
                acceptPicker = false,
              ): boolean {
                const pending = new Set<ValueNode>();
                function visit(value: BoundValue): boolean {
                  if (pending.has(value.node)) return false;
                  pending.add(value.node);
                  try {
                    const outcomes = [...forwarding.resolve(value)].map(
                      result => {
                        if (result.kind === 'boundary') return acceptPicker;
                        if (
                          result.kind !== 'value' ||
                          forwarding.isCallable(result.node)
                        )
                          return false;
                        const { node, bindings } = result;
                        if (ts.isConditionalExpression(node))
                          return [node.whenTrue, node.whenFalse]
                            .map(branch => visit({ node: branch, bindings }))
                            .every(Boolean);
                        return accept({ node, bindings });
                      },
                    );
                    return outcomes.length > 0 && outcomes.every(Boolean);
                  } finally {
                    pending.delete(value.node);
                  }
                }
                return visit(input);
              }

              function inspectLanguage(
                options: ts.Expression,
                scope: Bindings,
              ): boolean {
                function inspectOptions(option: BoundValue): boolean {
                  function inspectProperty(property: string): boolean {
                    const outcomes = [
                      ...forwarding.resolve(option, false, [property]),
                    ].map(language => {
                      if (language.kind === 'boundary') return true;
                      if (
                        language.kind === 'value' &&
                        !forwarding.isCallable(language.node)
                      )
                        return everyBranch(
                          { node: language.node, bindings: language.bindings },
                          ({ node, bindings }) => {
                            if (
                              property === 'lngs' &&
                              ts.isArrayLiteralExpression(node)
                            ) {
                              for (const element of node.elements)
                                inspect(
                                  element,
                                  'translation language',
                                  bindings,
                                  use,
                                );
                              return node.elements.length > 0;
                            }
                            inspect(
                              node,
                              'translation language',
                              bindings,
                              use,
                            );
                            return (
                              ts.isStringLiteralLike(node) && node.text !== ''
                            );
                          },
                          true,
                        );
                      if (
                        language.kind === 'unknown' &&
                        ts.isObjectLiteralExpression(option.node)
                      )
                        record(
                          language.node,
                          language.operation ?? language.node.getText(),
                          'unresolved',
                        );
                      return false;
                    });
                    return outcomes.length > 0 && outcomes.every(Boolean);
                  }
                  return inspectProperty('lngs') || inspectProperty('lng');
                }
                const reference = { node: options, bindings: scope };
                // Keep writes reached through the reference. When the options
                // alternate between lng and lngs, also inspect each object.
                return (
                  inspectOptions(reference) ||
                  everyBranch(reference, inspectOptions)
                );
              }
              let callSetsLanguage = false;
              for (const options of node.arguments.slice(1, 3)) {
                if (
                  ts.isStringLiteralLike(options) ||
                  ts.isTemplateExpression(options)
                )
                  continue;
                if (inspectLanguage(options, bindings)) callSetsLanguage = true;
              }
              // A fixed hook language still applies on any branch that
              // supplies no effective per-call override.
              const hookOptions = result.hook.arguments[1];
              if (!callSetsLanguage && hookOptions)
                inspectLanguage(hookOptions, result.bindings);
              continue;
            }
            if (result.kind === 'provider' && !node.arguments.length) continue;
            if (
              result.kind === 'value' &&
              forwarding.isCallable(result.node) &&
              result.node.body
            ) {
              if (!active.enter(node, result.node)) {
                record(node, 'recursive value', 'unresolved');
                continue;
              }
              try {
                for (const value of forwarding.bindCall(
                  result.node,
                  node.arguments,
                  bindings,
                  result.bindings,
                ))
                  trace(value.node, value.bindings);
              } finally {
                active.leave(node, result.node);
              }
            } else if (
              result.kind !== 'missing' &&
              result.kind !== 'undefined'
            ) {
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
            ts.SyntaxKind.VoidExpression,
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

  function hasProperty(value: BoundValue, name: string): boolean {
    let found = false;
    for (const result of forwarding.resolve(value, false, [name])) {
      if (result.kind === 'missing' || result.kind === 'unknown') return false;
      found = true;
    }
    return found;
  }

  function jsxAttributeOverrides(
    attr: ts.JsxAttributeLike,
    name: string,
  ): boolean {
    return ts.isJsxSpreadAttribute(attr)
      ? hasProperty({ node: attr.expression, bindings: empty }, name)
      : attr.name.getText() === name;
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

    function visit(
      value: BoundValue,
      property: (name: string, item: BoundValue) => void,
    ): void {
      const { node, bindings } = value;
      const scope = ts.isCallExpression(node) ? empty : bindings;
      if (!active.enter(node, scope)) {
        unknown(node, 'recursive object');
        return;
      }
      try {
        for (const result of forwarding.resolve(value, true)) {
          if (result.kind === 'unknown') {
            unknown(result.node, result.operation);
          } else if (result.kind === 'component-props') {
            const attributes = result.caller.attributes.properties;
            for (const [index, attr] of attributes.entries()) {
              const emit = (name: string, item: BoundValue) => {
                if (
                  !attributes
                    .slice(index + 1)
                    .some(later => jsxAttributeOverrides(later, name))
                )
                  property(name, item);
              };
              if (ts.isJsxSpreadAttribute(attr)) {
                visit({ node: attr.expression, bindings: empty }, emit);
              } else if (attr.initializer) {
                const init = attr.initializer;
                const input = ts.isJsxExpression(init) ? init.expression : init;
                if (input) {
                  if (labelAttributes.has(attr.name.getText()))
                    forwarding.forwardedInputs.add(input);
                  emit(attr.name.getText(), { node: input, bindings: empty });
                }
              }
            }
          } else if (result.kind === 'value') {
            const object = result.node;
            const scope = result.bindings;
            if (ts.isObjectLiteralExpression(object)) {
              const properties = object.properties;
              for (const [index, member] of properties.entries()) {
                const emit = (name: string, item: BoundValue) => {
                  const overridden = properties
                    .slice(index + 1)
                    .some(later =>
                      ts.isSpreadAssignment(later)
                        ? hasProperty(
                            { node: later.expression, bindings: scope },
                            name,
                          )
                        : propertyName(later.name) === name,
                    );
                  if (!overridden) property(name, item);
                };
                if (ts.isSpreadAssignment(member)) {
                  visit({ node: member.expression, bindings: scope }, emit);
                  continue;
                }
                const name = propertyName(member.name);
                if (name === undefined) unknown(member);
                else if (ts.isPropertyAssignment(member)) {
                  emit(name, { node: member.initializer, bindings: scope });
                } else if (ts.isShorthandPropertyAssignment(member)) {
                  emit(name, { node: member.name, bindings: scope });
                } else if (ts.isMethodDeclaration(member) && member.body) {
                  for (const node of returnedExpressions(member.body))
                    emit(name, { node, bindings: scope });
                } else unknown(member);
              }
            } else if (ts.isConditionalExpression(object)) {
              visit({ node: object.whenTrue, bindings: scope }, property);
              visit({ node: object.whenFalse, bindings: scope }, property);
            } else if (
              !ts.isJsxText(object) &&
              object.kind !== ts.SyntaxKind.NullKeyword
            ) {
              unknown(object);
            }
          }
        }
      } finally {
        active.leave(node, scope);
      }
    }
    visit(root, property);
  }

  const forwardedCandidates: { node: ValueNode; role: string }[] = [];

  function inspectChild(node: ValueNode, parent: ts.Node) {
    for (let ancestor = parent; ancestor; ancestor = ancestor.parent) {
      if (
        ts.isJsxElement(ancestor) &&
        !hasVisibleContents(ancestor.openingElement.tagName.getText())
      )
        return;
    }
    if (
      ts.isJsxElement(parent) &&
      forwarding.localComponents.has(parent.openingElement)
    )
      forwardedCandidates.push({ node, role: 'visible text' });
    else inspect(node, 'visible text');
  }

  function inspectLessonButtonMarkup(
    projection: ts.Declaration | undefined,
    props: ts.Expression,
  ) {
    // The learner projection inserts this argument into MarkdownFlow content.
    // Confirm the actual declaration so similarly named functions are ignored.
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

  const inputButtonTypes = new Set(['submit', 'reset', 'button']);
  const inputValueProps = new Set(['value', 'defaultValue']);
  const inputButtons = new WeakMap<ts.JsxOpeningLikeElement, boolean>();

  function isButtonInput(caller: ts.JsxOpeningLikeElement): boolean {
    if (!ts.isIdentifier(caller.tagName) || caller.tagName.text !== 'input')
      return false;
    const cached = inputButtons.get(caller);
    if (cached !== undefined) return cached;
    let isButton = false;
    for (const attr of [...caller.attributes.properties].reverse()) {
      if (ts.isJsxSpreadAttribute(attr)) {
        const value = { node: attr.expression, bindings: empty };
        for (const result of forwarding.resolve(value, false, ['type'])) {
          if (result.kind === 'value' && isButtonType(result.node))
            isButton = true;
        }
        if (hasProperty(value, 'type')) break;
      } else if (attr.name.getText() === 'type') {
        const init = attr.initializer;
        const value =
          init && (ts.isJsxExpression(init) ? init.expression : init);
        if (value) {
          for (const result of forwarding.resolve({
            node: value,
            bindings: empty,
          })) {
            if (result.kind === 'value' && isButtonType(result.node))
              isButton = true;
          }
        }
        break;
      }
    }
    inputButtons.set(caller, isButton);
    return isButton;
  }

  function isButtonType(node: ts.Node): boolean {
    if (ts.isStringLiteralLike(node))
      return inputButtonTypes.has(node.text.toLowerCase());
    return (
      ts.isConditionalExpression(node) &&
      (isButtonType(node.whenTrue) || isButtonType(node.whenFalse))
    );
  }

  function inspectJsxAttribute(attr: ts.JsxAttributeLike): void {
    const caller = attr.parent.parent;
    const { tagName } = caller;
    const intrinsic = ts.isIdentifier(tagName) && /^[a-z]/.test(tagName.text);
    const library = isLibraryControl(tagName);
    const attributes = caller.attributes.properties;
    const later = attributes.slice(attributes.indexOf(attr) + 1);
    const visible = (name: string) =>
      !later.some(other => jsxAttributeOverrides(other, name));

    function inspectProp(
      name: string,
      value: BoundValue,
      use: ValueNode,
    ): void {
      if (!visible(name)) return;
      if (
        name === 'dangerouslySetInnerHTML' &&
        intrinsic &&
        hasVisibleContents(tagName.text)
      ) {
        inspectObject(
          value,
          (key, item) => {
            if (key === '__html')
              inspect(
                item.node,
                'rendered HTML',
                item.bindings,
                ts.isObjectLiteralExpression(value.node) ? item.node : attr,
                true,
              );
          },
          'rendered HTML',
          attr,
        );
      } else if (library) inspectLibraryProp(name, value, use);
      else if (
        labelAttributes.has(name) ||
        (inputValueProps.has(name) && isButtonInput(caller))
      ) {
        if (forwarding.localComponents.has(caller))
          forwardedCandidates.push({ node: value.node, role: name });
        else inspect(value.node, name, value.bindings, use);
      }
    }

    if (ts.isJsxSpreadAttribute(attr)) {
      if (library || intrinsic)
        inspectObject(
          { node: attr.expression, bindings: empty },
          (name, value) => inspectProp(name, value, attr.expression),
          library ? 'library control props' : 'native element props',
        );
      return;
    }

    const init = attr.initializer;
    const value = init && (ts.isJsxExpression(init) ? init.expression : init);
    if (!value) return;
    const name = attr.name.getText();
    inspectProp(name, { node: value, bindings: empty }, value);
  }

  const toastOptionCalls = new Set(['toast', 'toastOnce']);
  const toastDescriptionCalls = new Set([
    'showErrorToast',
    'showDefaultToast',
    'show',
    'fail',
  ]);

  function inspectNotification(
    call: ts.CallExpression,
    first: ts.Expression,
    direct: ts.Declaration | undefined,
  ): void {
    const supplied = new Set<ts.ParameterDeclaration>();
    function inspectSupplied(
      expression: ValueNode,
      role: string,
      bindings: Bindings = empty,
      use: ts.Node = expression,
    ): void {
      if (ts.isIdentifier(expression)) {
        const param = declaration(expression);
        if (
          param &&
          ts.isParameter(param) &&
          !bindings.has(param) &&
          !supplied.has(param)
        ) {
          const args = forwarding.callerArguments(param);
          if (args?.length) {
            supplied.add(param);
            for (const arg of args) inspectSupplied(arg, role, empty, use);
            return;
          }
        }
      }
      inspect(expression, role, bindings, use);
    }

    function options(
      node: ts.Expression | undefined,
      role: string,
      names: string[],
    ) {
      if (!node) return;
      inspectObject(
        { node, bindings: empty },
        (name, value) => {
          if (!names.includes(name)) return;
          const inline =
            ts.isObjectLiteralExpression(node) &&
            value.node.getSourceFile() === node.getSourceFile() &&
            value.node.pos >= node.pos &&
            value.node.end <= node.end;
          inspectSupplied(
            value.node,
            role + ' ' + name,
            value.bindings,
            inline ? value.node : node,
          );
        },
        role + ' options',
      );
    }

    const callee = call.expression;
    function inspectToast(name: string | undefined) {
      if (!name) return;
      if (toastOptionCalls.has(name))
        options(first, 'toast', ['title', 'description']);
      else if (toastDescriptionCalls.has(name)) {
        inspectSupplied(first, 'toast description');
        if (name === 'showErrorToast' || name === 'showDefaultToast')
          options(call.arguments[1], 'toast', ['title']);
      }
    }

    const toast = applicationFunction(direct, 'hooks/use-toast.tsx');
    if (toast) {
      inspectToast(toast);
      return;
    }
    const member = ts.isPropertyAccessExpression(callee)
      ? callee.name.text
      : direct && ts.isBindingElement(direct)
        ? propertyName(
            direct.propertyName ??
              (ts.isIdentifier(direct.name) ? direct.name : undefined),
          )
        : ts.isElementAccessExpression(callee) &&
            ts.isStringLiteralLike(callee.argumentExpression)
          ? callee.argumentExpression.text
          : undefined;
    const initializer =
      direct && ts.isVariableDeclaration(direct)
        ? direct.initializer
        : undefined;
    const localAlias =
      initializer &&
      (ts.isIdentifier(initializer) ||
        ts.isPropertyAccessExpression(initializer) ||
        ts.isElementAccessExpression(initializer));
    if (
      !localAlias &&
      (!member ||
        !(
          member === 'showAlert' ||
          toastOptionCalls.has(member) ||
          toastDescriptionCalls.has(member)
        ))
    )
      return;
    for (const target of forwarding.resolve({
      node: callee,
      bindings: empty,
    })) {
      if (target.kind === 'alert')
        options(first, 'alert', [
          'title',
          'description',
          'cancelText',
          'confirmText',
        ]);
      else if (target.kind === 'value' && ts.isFunctionDeclaration(target.node))
        inspectToast(applicationFunction(target.node, 'hooks/use-toast.tsx'));
    }
  }

  // A qualified call can reach one of these declarations by its original
  // name or a module export alias. Ordinary property calls do not need a
  // semantic lookup for these two module-owned surfaces.
  const moduleCallNames = new Set(['default', 'projectReadModeItems']);
  function indexModuleCallNames(statements: ts.NodeArray<ts.Statement>) {
    for (const statement of statements) {
      const toast = applicationFunction(statement, 'hooks/use-toast.tsx');
      if (toast) moduleCallNames.add(toast);
      if (
        ts.isExportDeclaration(statement) &&
        statement.exportClause &&
        ts.isNamedExports(statement.exportClause)
      ) {
        for (const alias of statement.exportClause.elements)
          moduleCallNames.add(alias.name.text);
      } else if (ts.isImportEqualsDeclaration(statement)) {
        moduleCallNames.add(statement.name.text);
      } else if (ts.isModuleDeclaration(statement)) {
        let body = statement.body;
        while (body && ts.isModuleDeclaration(body)) body = body.body;
        if (body && ts.isModuleBlock(body))
          indexModuleCallNames(body.statements);
      }
    }
  }
  const programSources = program.getSourceFiles();
  // The compiler also resolves aliases assigned through CommonJS exports.
  // JavaScript projects keep full symbol resolution for qualified calls.
  const hasJavaScript = programSources.some(source =>
    /\.[cm]?jsx?$/.test(source.fileName),
  );
  if (!hasJavaScript) {
    for (const source of programSources)
      indexModuleCallNames(source.statements);
  }

  function directModuleCall(node: ts.Expression) {
    return !hasJavaScript &&
      ts.isPropertyAccessExpression(node) &&
      !moduleCallNames.has(node.name.text)
      ? undefined
      : declaration(node);
  }

  function visit(node: ts.Node): void {
    if (ts.isJsxText(node)) inspectChild(node, node.parent);
    else if (
      ts.isJsxExpression(node) &&
      !ts.isJsxAttribute(node.parent) &&
      node.expression
    )
      inspectChild(node.expression, node.parent);
    else if (ts.isJsxSpreadAttribute(node)) inspectJsxAttribute(node);
    else if (ts.isJsxAttribute(node)) {
      const name = node.name.getText();
      if (
        name === 'dangerouslySetInnerHTML' ||
        name === 'labels' ||
        libraryLabelProp(name) ||
        inputValueProps.has(name)
      )
        inspectJsxAttribute(node);
    } else if (ts.isCallExpression(node) && node.arguments[0]) {
      const name = node.expression.getText();
      const first = node.arguments[0];
      const direct = directModuleCall(node.expression);
      inspectLessonButtonMarkup(direct, first);
      if (name === 'confirm' || name === 'window.confirm')
        inspect(first, 'confirmation');
      inspectNotification(node, first, direct);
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
