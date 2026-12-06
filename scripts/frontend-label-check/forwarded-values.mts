import ts from 'typescript';
import {
  createMembershipTest,
  earlyReturnTest,
  evaluateTest,
  scalarLiteral,
  type Scalar,
} from './branch-conditions.mts';
import {
  collectionItem,
  createCollectionIndex,
  filteredCollection,
} from './collection-values.mts';

export type ValueNode = ts.Expression | ts.JsxText;
export type Bindings = ReadonlyMap<
  ts.ParameterDeclaration,
  BoundValue | undefined
>;
export type BoundValue = { node: ValueNode; bindings: Bindings };
const arrayIndex = /^(0|[1-9]\d*)$/;

type Callable =
  | ts.FunctionDeclaration
  | ts.ArrowFunction
  | ts.FunctionExpression
  | ts.MethodDeclaration;
type Writable =
  | ts.VariableDeclaration
  | ts.ParameterDeclaration
  | ts.BindingElement;
type Resolution =
  | { kind: 'value'; node: ValueNode | Callable; bindings: Bindings }
  | { kind: 'picker'; hook: ts.CallExpression; bindings: Bindings }
  | { kind: 'alert' }
  | { kind: 'provider' }
  | { kind: 'component-props'; caller: ts.JsxOpeningLikeElement }
  | { kind: 'boundary' }
  | { kind: 'missing' }
  | { kind: 'undefined' }
  | { kind: 'unknown'; node: ts.Node; operation?: string };

// References can recur through different invocations. A call site with
// the same resolved target on the active path is a recursive call.
export function createTraceStack() {
  type Context = Bindings | Callable;
  const active = new Map<ValueNode, Set<Context>>();
  return {
    enter(node: ValueNode, context: Context) {
      const current = active.get(node);
      if (current?.has(context)) return false;
      if (current) current.add(context);
      else active.set(node, new Set([context]));
      return true;
    },
    leave(node: ValueNode, context: Context) {
      const current = active.get(node);
      current?.delete(context);
      if (!current?.size) active.delete(node);
    },
  };
}

function isCallable(node: ts.Node): node is Callable {
  return (
    ts.isFunctionDeclaration(node) ||
    ts.isArrowFunction(node) ||
    ts.isFunctionExpression(node) ||
    ts.isMethodDeclaration(node)
  );
}

export function propertyName(node?: ts.Node): string | undefined {
  if (!node) return;
  if (ts.isComputedPropertyName(node)) {
    const key = node.expression;
    if (ts.isStringLiteralLike(key) || ts.isNumericLiteral(key))
      return key.text;
    return;
  }
  if (
    ts.isIdentifier(node) ||
    ts.isStringLiteralLike(node) ||
    ts.isNumericLiteral(node)
  )
    return node.text;
}

function containingStatement(node: ts.Node): ts.Statement | undefined {
  for (let current = node; current.parent; current = current.parent) {
    if (ts.isFunctionLike(current) || ts.isClassLike(current)) return;
    if (ts.isSourceFile(current.parent) || ts.isBlock(current.parent))
      return ts.isStatement(current) ? current : undefined;
  }
}

function isLaterWrite(
  write: ts.BinaryExpression,
  reference: ts.Node,
  declaration: Writable,
): boolean {
  if (
    write.pos < reference.end ||
    write.getSourceFile() !== reference.getSourceFile()
  )
    return false;
  const earlier = containingStatement(reference);
  const later = containingStatement(write);
  if (
    !earlier ||
    !later ||
    earlier.parent !== later.parent ||
    later.pos < earlier.end
  )
    return false;
  const scope = earlier.parent;
  // Source statements execute once. In a function, limit the proof to
  // local variables declared in the same function body.
  return (
    ts.isSourceFile(scope) ||
    (ts.isBlock(scope) &&
      ts.isFunctionLike(scope.parent) &&
      ts.isVariableDeclaration(declaration) &&
      containingStatement(declaration)?.parent === scope)
  );
}

export function createForwarding(
  checker: ts.TypeChecker,
  declaration: (node: ts.Node) => ts.Declaration | undefined,
  isPickerHook: (node: ts.Expression) => boolean,
  isAlertHook: (node: ts.Expression) => boolean,
  comesFromLibrary: (node: ts.Node) => boolean,
  returnedExpressions: (body: ts.ConciseBody) => ts.Expression[],
  sourceBoundary: (
    node: ts.CallExpression,
    path: readonly string[],
  ) => 'known' | 'unknown' | undefined,
  trackCallers: (target: Callable) => boolean,
) {
  const collection = createCollectionIndex(checker, declaration);
  const membershipTest = createMembershipTest(declaration);
  const returns = new Map<ts.ConciseBody, ts.Expression[]>();
  const componentParameters = new Map<
    ts.ParameterDeclaration,
    ts.JsxOpeningLikeElement[]
  >();
  const assignments = new Map<
    Writable,
    { path: (string | undefined)[]; write: ts.BinaryExpression }[]
  >();
  const localComponents = new Set<ts.JsxOpeningLikeElement>();
  const forwardedInputs = new Set<ValueNode>();
  const functionCalls = new Map<Callable, ts.CallExpression[]>();
  const empty: Bindings = new Map();

  function unwrapExpression(node: ts.Expression): ts.Expression {
    while (
      ts.isParenthesizedExpression(node) ||
      ts.isAsExpression(node) ||
      ts.isSatisfiesExpression(node) ||
      ts.isNonNullExpression(node) ||
      ts.isAwaitExpression(node)
    )
      node = node.expression;
    return node;
  }

  function callableTarget(expression: ts.Expression): Callable | undefined {
    const node = unwrapExpression(expression);
    if (isCallable(node)) return node;
    if (
      !ts.isIdentifier(node) &&
      !ts.isPropertyAccessExpression(node) &&
      !ts.isElementAccessExpression(node)
    )
      return;
    const decl = declaration(node);
    if (!decl) return;
    if (isCallable(decl)) return decl;
    if (
      (ts.isVariableDeclaration(decl) || ts.isPropertyAssignment(decl)) &&
      decl.initializer
    ) {
      const init = unwrapExpression(decl.initializer);
      if (isCallable(init)) return init;
    }
  }

  function* expandArguments(
    args: readonly ts.Expression[],
  ): Generator<ts.Expression> {
    for (const arg of args) {
      if (ts.isSpreadElement(arg)) {
        const tuple = unwrapExpression(arg.expression);
        if (ts.isArrayLiteralExpression(tuple)) {
          yield* expandArguments(tuple.elements);
          continue;
        }
      }
      yield arg;
    }
  }

  function callArguments(args: readonly ts.Expression[]) {
    if (!args.some(ts.isSpreadElement)) return args;
    const expanded: ts.Expression[] = [];
    for (const arg of expandArguments(args)) {
      expanded.push(arg);
      if (ts.isSpreadElement(arg)) break;
    }
    return expanded;
  }

  function argumentAt(args: readonly ts.Expression[], index: number) {
    const last = args.at(-1);
    // The first opaque spread may supply any position that follows it.
    return args[index] ?? (last && ts.isSpreadElement(last) ? last : undefined);
  }

  function callerArguments(
    param: ts.ParameterDeclaration,
  ): ts.Expression[] | undefined {
    if (param.dotDotDotToken) return;
    const owner = param.parent;
    if (!isCallable(owner)) return;
    const calls = functionCalls.get(owner);
    if (!calls?.length) return;
    const index = owner.parameters.indexOf(param);
    if (index < 0) return;
    const args: ts.Expression[] = [];
    for (const call of calls) {
      const arg = argumentAt(callArguments(call.arguments), index);
      if (arg && !ts.isOmittedExpression(arg)) {
        const value = unwrapExpression(arg);
        if (!ts.isIdentifier(value) || value.text !== 'undefined') {
          args.push(arg);
          continue;
        }
      }
      if (param.initializer) args.push(param.initializer);
    }
    return args.length ? args : undefined;
  }

  function index(source: ts.SourceFile) {
    const collectionCalls: ts.CallExpression[] = [];
    function visit(node: ts.Node) {
      if (ts.isCallExpression(node)) {
        collectionCalls.push(node);
        const target = callableTarget(node.expression);
        // Toast helpers already report their own arguments at the call site.
        if (target?.parameters.length && trackCallers(target)) {
          const calls = functionCalls.get(target) ?? [];
          calls.push(node);
          functionCalls.set(target, calls);
        }
      }
      if (ts.isVariableDeclaration(node)) collection.index(node);
      if (
        ts.isBinaryExpression(node) &&
        node.operatorToken.kind >= ts.SyntaxKind.FirstAssignment &&
        node.operatorToken.kind <= ts.SyntaxKind.LastAssignment
      ) {
        const path: (string | undefined)[] = [];
        let receiver = node.left;
        while (
          ts.isPropertyAccessExpression(receiver) ||
          ts.isElementAccessExpression(receiver)
        ) {
          const access = receiver;
          if (ts.isPropertyAccessExpression(access))
            path.unshift(access.name.text);
          else {
            const key = access.argumentExpression;
            path.unshift(
              ts.isStringLiteralLike(key) || ts.isNumericLiteral(key)
                ? key.text
                : undefined,
            );
          }
          receiver = access.expression;
        }
        const target = ts.isIdentifier(receiver) && declaration(receiver);
        if (
          target &&
          (ts.isVariableDeclaration(target) ||
            ts.isParameter(target) ||
            ts.isBindingElement(target))
        ) {
          const writes = assignments.get(target) ?? [];
          writes.push({ path, write: node });
          assignments.set(target, writes);
        }
      }
      if (ts.isJsxOpeningElement(node) || ts.isJsxSelfClosingElement(node)) {
        if (
          !ts.isJsxNamespacedName(node.tagName) &&
          !(ts.isIdentifier(node.tagName) && /^[a-z]/.test(node.tagName.text))
        ) {
          for (const result of resolve({
            node: node.tagName,
            bindings: empty,
          })) {
            if (result.kind !== 'value' || !isCallable(result.node)) continue;
            const first = result.node.parameters[0];
            if (!first || !result.node.body) continue;
            const callers = componentParameters.get(first) ?? [];
            callers.push(node);
            componentParameters.set(first, callers);
            localComponents.add(node);
          }
        }
      }
      ts.forEachChild(node, visit);
    }
    visit(source);
    for (const call of collectionCalls) collection.index(call);
  }

  function bindCall(
    target: Callable,
    args: readonly ts.Expression[],
    caller: Bindings,
    closure: Bindings,
  ): BoundValue[] {
    if (!target.body) return [];
    const bindings = new Map(closure);
    const supplied = callArguments(args);
    for (const [index, param] of target.parameters.entries()) {
      const argument = argumentAt(supplied, index);
      bindings.set(
        param,
        argument && !ts.isOmittedExpression(argument)
          ? { node: argument, bindings: caller }
          : undefined,
      );
    }
    const results =
      returns.get(target.body) ?? returnedExpressions(target.body);
    returns.set(target.body, results);
    function suppliedLiteral(
      node: ts.Expression,
      scope: Bindings = bindings,
    ): Scalar | undefined {
      const binding = ts.isIdentifier(node) && declaration(node);
      if (binding && ts.isParameter(binding) && !assignments.has(binding)) {
        const supplied = scope.get(binding);
        if (supplied && !ts.isJsxText(supplied.node))
          return suppliedLiteral(supplied.node, supplied.bindings);
      }
      return scalarLiteral(node);
    }
    return results
      .filter(node => {
        const guard = earlyReturnTest(target.body, node);
        if (!guard) return true;
        const selected =
          evaluateTest(guard.test, suppliedLiteral) ??
          membershipTest(guard.test, suppliedLiteral);
        return selected === undefined || selected === guard.when;
      })
      .map(node => ({ node, bindings }));
  }

  // Retain the scope in which each value was supplied. A helper can forward
  // the same parameter through several calls before the lookup is invoked.
  function* resolve(
    value: BoundValue,
    includeProps = false,
    initialPath: readonly string[] = [],
  ): Generator<Resolution> {
    const active = createTraceStack();

    function* read(
      { node, bindings }: BoundValue,
      path: readonly string[],
      reference: ts.Node = node,
    ): Generator<Resolution> {
      if (!active.enter(node, bindings)) {
        yield { kind: 'unknown', node, operation: 'recursive value' };
        return;
      }
      try {
        yield* follow(node, bindings, path, reference);
      } finally {
        active.leave(node, bindings);
      }
    }

    function* withDefault(
      values: Iterable<Resolution>,
      fallback: ts.Expression | undefined,
      bindings: Bindings,
      path: readonly string[],
    ): Generator<Resolution> {
      for (const result of values) {
        if (
          (result.kind === 'missing' || result.kind === 'undefined') &&
          fallback
        )
          yield* read({ node: fallback, bindings }, path);
        else yield result;
      }
    }

    const defaultBranches = new Set<ts.ConditionalExpression>();

    function* readDefaultedArgument(
      value: BoundValue,
      fallback: ts.Expression,
      scope: Bindings,
      path: readonly string[],
      reference: ts.Node,
    ): Generator<Resolution> {
      // Apply the parameter default to a missing argument. A missing
      // property on an object that was supplied does not use the default.
      for (const argument of [...read(value, [], reference)]) {
        if (argument.kind === 'missing' || argument.kind === 'undefined') {
          yield* read({ node: fallback, bindings: scope }, path, reference);
        } else if (argument.kind === 'value' && !isCallable(argument.node)) {
          const { node, bindings } = argument;
          if (ts.isConditionalExpression(node)) {
            if (defaultBranches.has(node)) {
              yield { kind: 'unknown', node, operation: 'recursive value' };
              continue;
            }
            defaultBranches.add(node);
            try {
              for (const branch of [node.whenTrue, node.whenFalse])
                yield* readDefaultedArgument(
                  { node: branch, bindings },
                  fallback,
                  scope,
                  path,
                  reference,
                );
            } finally {
              defaultBranches.delete(node);
            }
          } else if (path.length)
            yield* read({ node, bindings }, path, reference);
          else yield argument;
        } else yield argument;
      }
    }

    function* readWrites(
      decl: Writable,
      bindings: Bindings,
      path: readonly string[],
      reference: ts.Node,
    ): Generator<Resolution> {
      const writes = assignments.get(decl);
      if (writes) {
        for (const { path: changed, write } of writes) {
          const affectsRead = changed.every(
            (key, index) =>
              key === undefined ||
              index >= path.length ||
              path[index] === collectionItem ||
              key === path[index],
          );
          if (!affectsRead || isLaterWrite(write, reference, decl)) continue;
          if (changed.length > path.length || changed.includes(undefined))
            yield {
              kind: 'unknown',
              node: write,
              operation: 'property assignment',
            };
          else if (write.operatorToken.kind === ts.SyntaxKind.EqualsToken)
            yield* read(
              { node: write.right, bindings },
              path.slice(changed.length),
              reference,
            );
          else
            yield {
              kind: 'unknown',
              node: write,
              operation: 'compound assignment',
            };
        }
      }
    }

    function* readDeclaration(
      decl: ts.Declaration,
      bindings: Bindings,
      path: readonly string[],
      reference: ts.Node,
    ): Generator<Resolution> {
      if (ts.isBindingElement(decl) && !decl.dotDotDotToken) {
        yield* readWrites(decl, bindings, path, reference);
        const key = ts.isArrayBindingPattern(decl.parent)
          ? String(decl.parent.elements.indexOf(decl))
          : propertyName(decl.propertyName ?? decl.name);
        const owner = decl.parent.parent;
        if (key !== undefined) {
          yield* withDefault(
            readDeclaration(owner, bindings, [key, ...path], reference),
            decl.initializer,
            bindings,
            path,
          );
          return;
        }
      } else if (ts.isParameter(decl)) {
        yield* readWrites(decl, bindings, path, reference);
        const bound = bindings.get(decl);
        if (bindings.has(decl)) {
          if (bound && decl.initializer)
            yield* readDefaultedArgument(
              bound,
              decl.initializer,
              bindings,
              path,
              reference,
            );
          else if (bound) yield* read(bound, path, reference);
          else if (decl.initializer)
            yield* read({ node: decl.initializer, bindings }, path, reference);
          else yield { kind: 'missing' };
          return;
        }
        const callers = componentParameters.get(decl);
        if (callers && !decl.dotDotDotToken) {
          if (path.length) {
            for (const caller of callers)
              yield* withDefault(
                readProps(caller, path, reference),
                decl.initializer,
                bindings,
                path,
              );
            return;
          }
          if (includeProps) {
            for (const caller of callers)
              yield { kind: 'component-props', caller };
            return;
          }
        }
        if (decl.initializer) {
          yield* read({ node: decl.initializer, bindings }, path, reference);
          return;
        }
        const receiver = collection.callbackCollection(decl);
        if (receiver) {
          const guard =
            !path.length &&
            declaration(reference) === decl &&
            isCallable(decl.parent)
              ? earlyReturnTest(decl.parent.body, reference)
              : undefined;
          let found = false;
          for (const result of read(
            { node: receiver, bindings },
            [collectionItem, ...path],
            reference,
          )) {
            if (result.kind === 'missing' || result.kind === 'undefined')
              continue;
            found = true;
            if (guard && result.kind === 'value') {
              const literal = scalarLiteral(result.node);
              if (literal !== undefined) {
                const selected = evaluateTest(guard.test, node =>
                  declaration(node) === decl ? literal : scalarLiteral(node),
                );
                if (selected !== undefined && selected !== guard.when) continue;
              }
            }
            yield result;
          }
          if (found) return;
        }
      } else if (
        ts.isVariableDeclaration(decl) ||
        ts.isPropertyAssignment(decl)
      ) {
        if (decl.initializer)
          yield* read(
            { node: decl.initializer, bindings },
            path,
            path.length ? reference : decl.initializer,
          );
        const writes = ts.isVariableDeclaration(decl) && assignments.has(decl);
        if (ts.isVariableDeclaration(decl))
          yield* readWrites(decl, bindings, path, reference);
        const appends = collection.appends.get(decl);
        if (appends && path[0] === collectionItem)
          for (const appended of appends)
            yield* read({ node: appended, bindings }, path.slice(1), reference);
        else if (
          appends &&
          decl.initializer &&
          ts.isArrayLiteralExpression(decl.initializer) &&
          arrayIndex.test(path[0] ?? '') &&
          Number(path[0]) >= decl.initializer.elements.length
        )
          yield {
            kind: 'unknown',
            node: reference,
            operation: 'array index after append',
          };
        if (decl.initializer || writes) return;
      } else if (isCallable(decl) && !path.length) {
        yield { kind: 'value', node: decl, bindings };
        return;
      }
      yield { kind: 'unknown', node: reference };
    }

    function* readSpread(
      value: BoundValue,
      path: readonly string[],
      reference: ts.Node,
    ): Generator<Resolution, boolean> {
      let overrides = true;
      for (const result of read(value, path, reference)) {
        if (result.kind === 'missing' || result.kind === 'unknown')
          overrides = false;
        if (result.kind !== 'missing') yield result;
      }
      return overrides;
    }

    function* readProps(
      caller: ts.JsxOpeningLikeElement,
      path: readonly string[],
      reference: ts.Node,
    ): Generator<Resolution> {
      const [key, ...rest] = path;
      if (key === 'children' && ts.isJsxElement(caller.parent)) {
        const children: ValueNode[] = [];
        for (const child of caller.parent.children) {
          if (ts.isJsxExpression(child)) {
            if (child.expression) children.push(child.expression);
          } else if (!ts.isJsxText(child) || child.text.trim())
            children.push(child);
        }
        if (children.length) {
          for (const node of children) {
            forwardedInputs.add(node);
            yield* read({ node, bindings: empty }, rest, reference);
          }
          return;
        }
      }
      for (const attr of [...caller.attributes.properties].reverse()) {
        if (ts.isJsxSpreadAttribute(attr)) {
          const overrides = yield* readSpread(
            { node: attr.expression, bindings: empty },
            path,
            reference,
          );
          if (overrides) return;
        } else if (attr.name.getText() === key) {
          const init = attr.initializer;
          if (init) {
            const node = ts.isJsxExpression(init) ? init.expression : init;
            if (node) {
              forwardedInputs.add(node);
              yield* read({ node, bindings: empty }, rest, reference);
              return;
            }
          }
          if (init) yield { kind: 'missing' };
          else yield { kind: 'unknown', node: attr };
          return;
        }
      }
      yield { kind: 'missing' };
    }

    function* follow(
      node: ValueNode,
      bindings: Bindings,
      path: readonly string[],
      reference: ts.Node,
    ): Generator<Resolution> {
      if (
        ts.isParenthesizedExpression(node) ||
        ts.isAsExpression(node) ||
        ts.isSatisfiesExpression(node) ||
        ts.isNonNullExpression(node) ||
        ts.isAwaitExpression(node)
      ) {
        yield* read({ node: node.expression, bindings }, path, reference);
        return;
      }

      if (comesFromLibrary(node)) {
        yield { kind: 'provider' };
        // A provider object can supply wording without guaranteeing that it
        // defines a property used by an application fallback.
        if (path.length) yield { kind: 'missing' };
        return;
      }

      if (
        ts.isVoidExpression(node) ||
        (ts.isIdentifier(node) && node.text === 'undefined')
      ) {
        yield { kind: path.length ? 'missing' : 'undefined' };
        return;
      }

      if (ts.isIdentifier(node)) {
        const decl = declaration(node);
        if (decl) {
          yield* readDeclaration(decl, bindings, path, reference);
          return;
        }
      } else if (
        ts.isPropertyAccessExpression(node) ||
        ts.isElementAccessExpression(node)
      ) {
        const key = ts.isPropertyAccessExpression(node)
          ? node.name.text
          : ts.isStringLiteralLike(node.argumentExpression) ||
              ts.isNumericLiteral(node.argumentExpression)
            ? node.argumentExpression.text
            : undefined;
        if (key !== undefined) {
          yield* read(
            { node: node.expression, bindings },
            [key, ...path],
            reference,
          );
          return;
        }
      } else if (!path.length) {
        yield { kind: 'value', node, bindings };
        return;
      } else if (ts.isConditionalExpression(node)) {
        yield* read({ node: node.whenTrue, bindings }, path, reference);
        yield* read({ node: node.whenFalse, bindings }, path, reference);
        return;
      } else if (
        path.includes(collectionItem) &&
        ts.isBinaryExpression(node) &&
        [
          ts.SyntaxKind.BarBarToken,
          ts.SyntaxKind.QuestionQuestionToken,
        ].includes(node.operatorToken.kind)
      ) {
        yield* read({ node: node.left, bindings }, path, reference);
        yield* read({ node: node.right, bindings }, path, reference);
        return;
      } else if (ts.isArrayLiteralExpression(node)) {
        const [index, ...rest] = path;
        if (index === collectionItem) {
          for (const element of node.elements)
            yield* read({ node: element, bindings }, rest, reference);
          if (!node.elements.length) yield { kind: 'missing' };
        } else if (arrayIndex.test(index)) {
          const offset = Number(index);
          if (node.elements.slice(0, offset + 1).some(ts.isSpreadElement))
            yield { kind: 'unknown', node: reference };
          else {
            const element = node.elements[offset];
            if (element && !ts.isOmittedExpression(element))
              yield* read({ node: element, bindings }, rest, reference);
            else yield { kind: 'missing' };
          }
        } else yield { kind: 'unknown', node: reference };
        return;
      } else if (ts.isObjectLiteralExpression(node)) {
        const [key, ...rest] = path;
        if (key === collectionItem) {
          yield { kind: 'unknown', node: reference };
          return;
        }
        for (const member of [...node.properties].reverse()) {
          if (ts.isSpreadAssignment(member)) {
            const overrides = yield* readSpread(
              { node: member.expression, bindings },
              path,
              reference,
            );
            if (overrides) return;
          } else if (propertyName(member.name) === key) {
            if (ts.isShorthandPropertyAssignment(member)) {
              const decl =
                checker.getShorthandAssignmentValueSymbol(
                  member,
                )?.valueDeclaration;
              if (decl) yield* readDeclaration(decl, bindings, rest, reference);
              else yield { kind: 'unknown', node: member.name };
            } else yield* readDeclaration(member, bindings, rest, reference);
            return;
          } else if (
            ts.isComputedPropertyName(member.name) &&
            propertyName(member.name) === undefined
          )
            yield {
              kind: 'unknown',
              node: member.name,
              operation: 'computed property',
            };
        }
        yield { kind: 'missing' };
        return;
      } else if (ts.isCallExpression(node)) {
        const boundary = sourceBoundary(node, path);
        if (boundary) {
          yield boundary === 'known'
            ? { kind: 'boundary' }
            : {
                kind: 'unknown',
                node,
                operation: node.expression.getText() + '().' + path.join('.'),
              };
          return;
        }
        if (path.includes(collectionItem)) {
          const filtered = filteredCollection(node);
          if (filtered && path[0] === collectionItem) {
            yield* read({ node: filtered, bindings }, path, reference);
            return;
          }
          if (path[0] === '0') {
            const values = collection.stateValues(node);
            if (values) {
              for (const value of values)
                yield* read(
                  { node: value, bindings },
                  path.slice(1),
                  reference,
                );
              return;
            }
          }
          const factory = node.arguments[0];
          if (
            factory &&
            ts.isArrowFunction(factory) &&
            collection.reactHook(node, 'useMemo')
          ) {
            for (const value of returnedExpressions(factory.body))
              yield* read({ node: value, bindings }, path, reference);
            return;
          }
        }
        if (
          path.length === 1 &&
          ['t', '0'].includes(path[0]) &&
          isPickerHook(node.expression)
        ) {
          yield { kind: 'picker', hook: node, bindings };
          return;
        }
        if (
          path.length === 2 &&
          ['i18n', '1'].includes(path[0]) &&
          ['language', 'resolvedLanguage'].includes(path[1]) &&
          isPickerHook(node.expression)
        ) {
          yield { kind: 'boundary' };
          return;
        }
        if (
          path.length === 1 &&
          path[0] === 'showAlert' &&
          isAlertHook(node.expression)
        ) {
          yield { kind: 'alert' };
          return;
        }
        for (const callee of read({ node: node.expression, bindings }, [])) {
          if (
            callee.kind === 'value' &&
            isCallable(callee.node) &&
            callee.node.body
          ) {
            if (!active.enter(node, callee.node)) {
              yield { kind: 'unknown', node, operation: 'recursive value' };
              continue;
            }
            try {
              for (const result of bindCall(
                callee.node,
                node.arguments,
                bindings,
                callee.bindings,
              ))
                yield* read(result, path, reference);
            } finally {
              active.leave(node, callee.node);
            }
          } else {
            yield {
              kind: 'unknown',
              node,
              operation: node.expression.getText() + '()',
            };
          }
        }
        return;
      }
      yield { kind: 'unknown', node: reference };
    }

    yield* read(value, initialPath);
  }

  return {
    bindCall,
    callerArguments,
    index,
    isCallable,
    resolve,
    localComponents,
    forwardedInputs,
  };
}
