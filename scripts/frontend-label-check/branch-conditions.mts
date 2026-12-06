import ts from 'typescript';

export type Scalar = string | number;

export function scalarLiteral(node: ts.Node): Scalar | undefined {
  if (ts.isStringLiteralLike(node)) return node.text;
  if (ts.isNumericLiteral(node)) return Number(node.text);
}

export function earlyReturnTest(
  body: ts.ConciseBody | undefined,
  value: ts.Node,
): { test: ts.Expression; when: boolean } | undefined {
  // Both values and conditions belong to the same invocation. Restrict the
  // proof to a guard at function entry with no intervening statements.
  if (!body || !ts.isBlock(body) || body.statements.length !== 2) return;
  const [guard, tail] = body.statements;
  if (
    !ts.isIfStatement(guard) ||
    guard.elseStatement ||
    !ts.isReturnStatement(tail)
  )
    return;
  const branch = guard.thenStatement;
  if (
    !ts.isReturnStatement(branch) &&
    !(
      ts.isBlock(branch) &&
      branch.statements.length === 1 &&
      ts.isReturnStatement(branch.statements[0])
    )
  )
    return;
  for (let cursor = value; cursor && cursor !== body; cursor = cursor.parent) {
    if (cursor === tail) return { test: guard.expression, when: false };
    if (cursor === branch) return { test: guard.expression, when: true };
    if (ts.isFunctionLike(cursor)) return;
  }
}

export function evaluateTest(
  test: ts.Expression,
  scalar: (node: ts.Expression) => Scalar | undefined,
): boolean | undefined {
  if (ts.isParenthesizedExpression(test))
    return evaluateTest(test.expression, scalar);
  if (!ts.isBinaryExpression(test)) return;
  switch (test.operatorToken.kind) {
    case ts.SyntaxKind.BarBarToken: {
      const left = evaluateTest(test.left, scalar);
      if (left === undefined || left) return left;
      return evaluateTest(test.right, scalar);
    }
    case ts.SyntaxKind.AmpersandAmpersandToken: {
      const left = evaluateTest(test.left, scalar);
      if (left === undefined || !left) return left;
      return evaluateTest(test.right, scalar);
    }
    case ts.SyntaxKind.EqualsEqualsEqualsToken:
    case ts.SyntaxKind.ExclamationEqualsEqualsToken: {
      const left = scalar(test.left);
      const right = scalar(test.right);
      if (left === undefined || right === undefined) return;
      return test.operatorToken.kind === ts.SyntaxKind.EqualsEqualsEqualsToken
        ? left === right
        : left !== right;
    }
  }
}

function unwrap(node: ts.Expression): ts.Expression {
  while (
    ts.isParenthesizedExpression(node) ||
    ts.isAsExpression(node) ||
    ts.isSatisfiesExpression(node)
  )
    node = node.expression;
  return node;
}

export function createMembershipTest(
  declaration: (node: ts.Node) => ts.Declaration | undefined,
) {
  const constants = new Map<ts.VariableDeclaration, Scalar[] | undefined>();

  function constantArray(receiver: ts.Expression): Scalar[] | undefined {
    const decl = declaration(unwrap(receiver));
    if (
      !decl ||
      !ts.isVariableDeclaration(decl) ||
      !decl.initializer ||
      !ts.isIdentifier(decl.name) ||
      !(ts.getCombinedNodeFlags(decl) & ts.NodeFlags.Const)
    )
      return;
    if (constants.has(decl)) return constants.get(decl);
    const initializer = unwrap(decl.initializer);
    if (!ts.isArrayLiteralExpression(initializer)) return;

    const statement = decl.parent.parent;
    if (
      ts.canHaveModifiers(statement) &&
      ts
        .getModifiers(statement)
        ?.some(modifier => modifier.kind === ts.SyntaxKind.ExportKeyword)
    )
      return;
    const name = decl.name;
    // A const binding can still refer to an array mutated elsewhere. Only
    // prove membership when each use is a direct read via includes().
    function onlyMembershipReads(node: ts.Node): boolean {
      if (
        ts.isIdentifier(node) &&
        node !== name &&
        node.text === name.text &&
        declaration(node) === decl
      ) {
        let receiver: ts.Node = node;
        while (
          ts.isParenthesizedExpression(receiver.parent) ||
          ts.isAsExpression(receiver.parent) ||
          ts.isSatisfiesExpression(receiver.parent)
        )
          receiver = receiver.parent;
        const method = receiver.parent;
        return (
          ts.isPropertyAccessExpression(method) &&
          method.expression === receiver &&
          method.name.text === 'includes' &&
          ts.isCallExpression(method.parent) &&
          method.parent.expression === method
        );
      }
      return (
        ts.forEachChild(node, child =>
          onlyMembershipReads(child) ? undefined : true,
        ) !== true
      );
    }
    const values = initializer.elements.map(scalarLiteral);
    const result =
      values.every(value => value !== undefined) &&
      onlyMembershipReads(decl.getSourceFile())
        ? values
        : undefined;
    constants.set(decl, result);
    return result;
  }

  return (
    guard: ts.Expression,
    scalar: (node: ts.Expression) => Scalar | undefined,
  ): boolean | undefined => {
    if (!ts.isCallExpression(guard) || guard.arguments.length !== 1) return;
    const predicate = declaration(guard.expression);
    if (
      !predicate ||
      !ts.isFunctionDeclaration(predicate) ||
      predicate.parameters.length !== 1 ||
      predicate.body?.statements.length !== 1
    )
      return;
    const [statement] = predicate.body.statements;
    if (!ts.isReturnStatement(statement) || !statement.expression) return;
    const call = unwrap(statement.expression);
    if (
      !ts.isCallExpression(call) ||
      call.arguments.length !== 1 ||
      !ts.isPropertyAccessExpression(call.expression) ||
      call.expression.name.text !== 'includes' ||
      declaration(call.arguments[0]) !== predicate.parameters[0]
    )
      return;
    const candidate = scalar(guard.arguments[0]);
    if (candidate !== undefined)
      return constantArray(call.expression.expression)?.includes(candidate);
  };
}
