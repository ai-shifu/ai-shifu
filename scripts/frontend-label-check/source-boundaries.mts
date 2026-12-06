import ts from 'typescript';
import { collectionItem } from './collection-values.mts';

export function createSourceBoundary(
  program: ts.Program,
  sourceRoot: string | undefined,
  declaration: (node: ts.Node) => ts.Declaration | undefined,
) {
  const checker = program.getTypeChecker();
  const source = (file: string) =>
    sourceRoot ? program.getSourceFile(sourceRoot + file) : undefined;
  const defaultExport = (file: ts.SourceFile | undefined) =>
    file?.statements.find(ts.isExportAssignment)?.expression;

  function importedModule(node: ts.Expression): ts.Declaration | undefined {
    const binding = checker.getSymbolAtLocation(node)?.declarations?.[0];
    if (!binding || !ts.isImportClause(binding) || !binding.name) return;
    return checker.getSymbolAtLocation(binding.parent.moduleSpecifier)
      ?.valueDeclaration;
  }

  function indexBinding(node: ts.Expression) {
    while (ts.isAsExpression(node) || ts.isParenthesizedExpression(node))
      node = node.expression;
    return ts.isIdentifier(node) ? declaration(node) : undefined;
  }

  const client = source('/api/index.ts');
  const registry = source('/api/endpoint-definitions.ts');
  const clientExport = defaultExport(client);
  const clientValue = clientExport && declaration(clientExport);
  const generator = source('/lib/api.ts');
  const registersRoutes =
    !!registry &&
    !!clientValue &&
    !!generator &&
    client?.statements.some(stmt => {
      if (
        !ts.isForInStatement(stmt) ||
        importedModule(stmt.expression) !== registry
      )
        return false;
      if (!ts.isVariableDeclarationList(stmt.initializer)) return false;
      const [loopKey] = stmt.initializer.declarations;
      if (!loopKey || !ts.isIdentifier(loopKey.name)) return false;
      const body = ts.isBlock(stmt.statement)
        ? stmt.statement.statements
        : [stmt.statement];
      return body.some(statement => {
        if (!ts.isExpressionStatement(statement)) return false;
        const entry = statement.expression;
        if (
          !ts.isBinaryExpression(entry) ||
          entry.operatorToken.kind !== ts.SyntaxKind.EqualsToken ||
          !ts.isElementAccessExpression(entry.left) ||
          declaration(entry.left.expression) !== clientValue ||
          indexBinding(entry.left.argumentExpression) !== loopKey ||
          !ts.isCallExpression(entry.right) ||
          declaration(entry.right.expression)?.getSourceFile() !== generator
        )
          return false;
        const [route] = entry.right.arguments;
        return (
          !!route &&
          ts.isElementAccessExpression(route) &&
          importedModule(route.expression) === registry &&
          indexBinding(route.argumentExpression) === loopKey
        );
      });
    });

  const exportedRoutes = defaultExport(registry);
  const routesDeclaration = exportedRoutes && declaration(exportedRoutes);
  const routes =
    routesDeclaration && ts.isVariableDeclaration(routesDeclaration)
      ? routesDeclaration.initializer
      : exportedRoutes;
  const endpoints = new Map<string, string>();
  if (routes && ts.isObjectLiteralExpression(routes)) {
    for (const field of routes.properties) {
      if (
        ts.isPropertyAssignment(field) &&
        ts.isIdentifier(field.name) &&
        ts.isStringLiteralLike(field.initializer)
      )
        endpoints.set(field.name.text, field.initializer.text);
    }
  }

  return (
    call: ts.CallExpression,
    path: readonly string[],
  ): 'known' | 'unknown' | undefined => {
    const method = call.expression;
    if (
      !registersRoutes ||
      !ts.isPropertyAccessExpression(method) ||
      importedModule(method.expression) !== client
    )
      return;
    const route = endpoints.get(method.name.text);
    if (!route) return;

    // The authenticated requeue route returns enqueue_credit_notification's
    // message only on enqueue_failed, via _('server.common.unexpectedError').
    // request.ts sends Accept-Language and route/user.py sets that locale
    // before invoking the route. The status field is a separate machine code.
    if (
      route ===
      'POST /shifu/admin/operations/credit-notifications/{notification_bid}/requeue'
    )
      return path.length === 1 && path[0] === 'message' ? 'known' : 'unknown';

    // route/order.py -> get_shifu_published_list or get_shifu_draft_list
    // -> ShifuDto.name from the persisted author title. bid is its opaque ID.
    return route === 'GET /order/admin/orders/shifus' &&
      path[0] === 'items' &&
      (path[1] === collectionItem || /^\d+$/.test(path[1])) &&
      (path.length === 2 ||
        (path.length === 3 && (path[2] === 'name' || path[2] === 'bid')))
      ? 'known'
      : 'unknown';
  };
}
