import ts from 'typescript';

export const collectionItem = '[]';

function callback(call: ts.CallExpression) {
  const first = call.arguments[0];
  if (first && (ts.isArrowFunction(first) || ts.isFunctionExpression(first)))
    return first;
}

function method(call: ts.CallExpression, name: string) {
  return ts.isPropertyAccessExpression(call.expression) &&
    call.expression.name.text === name
    ? call.expression.expression
    : undefined;
}

export function createCollectionIndex(
  checker: ts.TypeChecker,
  declaration: (node: ts.Node) => ts.Declaration | undefined,
) {
  const appends = new Map<ts.Declaration, ts.Expression[]>();
  const updates = new Map<ts.BindingElement, ts.Expression[]>();
  const setterNames = new Set<string>();

  function reactHook(call: ts.CallExpression, name: string): boolean {
    const imported = checker.getSymbolAtLocation(call.expression)
      ?.declarations?.[0];
    return (
      !!imported &&
      ts.isImportSpecifier(imported) &&
      (imported.propertyName ?? imported.name).text === name &&
      ts.isStringLiteral(imported.parent.parent.parent.moduleSpecifier) &&
      imported.parent.parent.parent.moduleSpecifier.text === 'react'
    );
  }

  // Record possible values for local array construction and direct React
  // setters so a later read sees both the initializer and supplied values.
  function index(node: ts.Node) {
    if (ts.isVariableDeclaration(node) && ts.isArrayBindingPattern(node.name)) {
      const setter = node.name.elements[1];
      if (
        setter &&
        ts.isBindingElement(setter) &&
        ts.isIdentifier(setter.name) &&
        node.initializer &&
        ts.isCallExpression(node.initializer) &&
        reactHook(node.initializer, 'useState')
      ) {
        updates.set(setter, []);
        setterNames.add(setter.name.text);
      }
      return;
    }
    if (!ts.isCallExpression(node)) return;
    const receiver = method(node, 'push');
    if (receiver && ts.isIdentifier(receiver)) {
      const binding = declaration(receiver);
      if (
        binding &&
        ts.isVariableDeclaration(binding) &&
        binding.initializer &&
        ts.isArrayLiteralExpression(binding.initializer)
      ) {
        const items = appends.get(binding);
        if (items) items.push(...node.arguments);
        else appends.set(binding, [...node.arguments]);
      }
    } else if (
      ts.isIdentifier(node.expression) &&
      setterNames.has(node.expression.text) &&
      node.arguments[0]
    ) {
      const binding = declaration(node.expression);
      if (binding && ts.isBindingElement(binding))
        updates.get(binding)?.push(node.arguments[0]);
    }
  }

  function callbackCollection(
    param: ts.ParameterDeclaration,
  ): ts.Expression | undefined {
    const fn = param.parent;
    const call = fn.parent;
    if (
      fn.parameters[0] === param &&
      ts.isCallExpression(call) &&
      callback(call) === fn
    )
      return method(call, 'map') ?? method(call, 'forEach');
  }

  function stateValues(call: ts.CallExpression): ts.Expression[] | undefined {
    const owner = call.parent;
    if (
      !ts.isVariableDeclaration(owner) ||
      !ts.isArrayBindingPattern(owner.name)
    )
      return;
    const setter = owner.name.elements[1];
    const writes =
      setter && ts.isBindingElement(setter) ? updates.get(setter) : undefined;
    if (writes) return [...call.arguments.slice(0, 1), ...writes];
  }

  return { index, appends, callbackCollection, reactHook, stateValues };
}

export function jsxMapCollection(
  call: ts.CallExpression,
  returnedExpressions: (node: ts.ConciseBody) => ts.Expression[],
) {
  const receiver = method(call, 'map');
  const fn = callback(call);
  if (!receiver || !fn) return;
  const results = returnedExpressions(fn.body);
  if (
    results.length &&
    results.every(result => {
      while (ts.isParenthesizedExpression(result)) result = result.expression;
      return (
        ts.isJsxElement(result) ||
        ts.isJsxSelfClosingElement(result) ||
        ts.isJsxFragment(result)
      );
    })
  )
    return receiver;
}

export function filteredCollection(call: ts.CallExpression) {
  if (callback(call)) return method(call, 'filter');
}
