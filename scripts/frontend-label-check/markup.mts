import { defaultTreeAdapter, parseFragment } from 'parse5';
import type { DefaultTreeAdapterTypes } from 'parse5';
import ts from 'typescript';

type Chunk = ts.StringLiteral | ts.TemplateLiteralLikeNode;
type MarkupLabel =
  | { role: string; expression: ts.Expression }
  | { role: string; wording: string; origin: Chunk; offset: number };

const invisibleContents = new Set(['script', 'style', 'template']);

export function hasVisibleContents(tag: string): boolean {
  return !invisibleContents.has(tag);
}

export function decodeJsxEntities(text: string): string {
  return text.replace(/&(?:#\d+|#x[\da-f]+|[a-z][a-z\d]*);/gi, entity => {
    // Attribute parsing rejects a partial entity name, such as &copycat;.
    const html = '<span data-entity="' + entity + '"></span>';
    const [element] = parseFragment(html).childNodes;
    return element && defaultTreeAdapter.isElementNode(element)
      ? element.attrs[0].value
      : entity;
  });
}

// Parse actual HTML syntax and keep template interpolations opaque until their
// position tells us whether they supply wording, a URL, or other markup data.
export function markupLabels(
  node: Chunk | ts.TemplateExpression,
  labelAttributes: ReadonlySet<string>,
): MarkupLabel[] {
  const chunks: { node: Chunk; start: number }[] = [];
  const expressions = new Map<string, ts.Expression>();
  const labels: MarkupLabel[] = [];
  let html = '';
  let prefix = '__ai_shifu_interpolation_';
  const source = node.getText();
  while (source.includes(prefix)) prefix += '_';
  const interpolation = new RegExp('(' + prefix + '\\d+__)', 'g');

  function append(chunk: Chunk) {
    chunks.push({ node: chunk, start: html.length });
    html += chunk.text;
  }

  if (ts.isTemplateExpression(node)) {
    append(node.head);
    for (const [index, span] of node.templateSpans.entries()) {
      const marker = prefix + index + '__';
      expressions.set(marker, span.expression);
      html += marker;
      append(span.literal);
    }
  } else append(node);

  function extract(role: string, decoded: string, start: number, end: number) {
    const parts = decoded.split(interpolation);
    const originalParts = html.slice(start, end).split(interpolation);
    let cursor = start;
    for (const [index, part] of parts.entries()) {
      const raw = originalParts[index] ?? '';
      const expression = expressions.get(part);
      if (expression) labels.push({ role, expression });
      else if (part.trim()) {
        const offset = cursor + raw.length - raw.trimStart().length;
        const chunk = chunks.find(
          chunk =>
            offset >= chunk.start &&
            offset < chunk.start + chunk.node.text.length,
        );
        if (chunk) {
          const text = chunk.node.getText();
          const ending =
            chunk.node.kind === ts.SyntaxKind.TemplateHead ||
            chunk.node.kind === ts.SyntaxKind.TemplateMiddle
              ? 2
              : 1;
          const origin = chunk.node.getStart();
          // Escapes can change the length of a cooked JS string. For those
          // chunks, report the literal token rather than a shifted column.
          const position =
            text.slice(1, -ending) === chunk.node.text
              ? origin + 1 + offset - chunk.start
              : origin;
          labels.push({
            role,
            wording: part,
            origin: chunk.node,
            offset: position,
          });
        }
      }
      cursor += raw.length;
    }
  }

  function visit(child: DefaultTreeAdapterTypes.ChildNode) {
    if (defaultTreeAdapter.isTextNode(child) && child.sourceCodeLocation) {
      const { startOffset, endOffset } = child.sourceCodeLocation;
      extract('HTML visible text', child.value, startOffset, endOffset);
    }
    if (!defaultTreeAdapter.isElementNode(child)) return;
    for (const { name, value } of child.attrs) {
      const location = child.sourceCodeLocation?.attrs?.[name];
      if (!location || !labelAttributes.has(name)) continue;
      const tagAttribute = html.slice(location.startOffset, location.endOffset);
      const valuePrefix = /^[^\s=]+\s*=\s*(['"]?)/.exec(tagAttribute);
      if (!valuePrefix) continue;
      extract(
        'HTML ' + name,
        value,
        location.startOffset + valuePrefix[0].length,
        location.endOffset - valuePrefix[1].length,
      );
    }
    if (hasVisibleContents(child.tagName)) child.childNodes.forEach(visit);
  }

  parseFragment(html, { sourceCodeLocationInfo: true }).childNodes.forEach(
    visit,
  );
  return labels;
}
