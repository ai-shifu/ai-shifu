import i18n from 'i18next';
import tables from './toast-durations.generated.json';
import { isValidElement, type ReactNode } from 'react';

function visibleText(node: ReactNode): string {
  if (typeof node === 'string' || typeof node === 'number') return String(node);
  if (Array.isArray(node)) return node.map(visibleText).join('');
  if (isValidElement<{ children?: ReactNode }>(node)) {
    return visibleText(node.props.children);
  }
  return '';
}

const segmenter =
  typeof Intl.Segmenter === 'function'
    ? new Intl.Segmenter(undefined, { granularity: 'grapheme' })
    : undefined;

function textLength(text: string, ceiling = Infinity): number {
  let length = 0;
  for (const _ of segmenter ? segmenter.segment(text) : text) {
    if (++length >= ceiling) break;
  }
  return length;
}

export function getToastReadingDuration(...content: ReactNode[]): number {
  const locale = i18n.resolvedLanguage || i18n.language || 'en-US';
  const table = Object.prototype.hasOwnProperty.call(tables, locale)
    ? tables[locale as keyof typeof tables]
    : tables['en-US'];
  const text = content
    .map(visibleText)
    .filter(Boolean)
    .join(' ')
    .trim()
    .replace(/\s+/g, ' ');
  const last = table.durations.length - 1;
  const length = /^[\u0020-\u007e]*$/.test(text)
    ? text.length
    : textLength(text, table.short + last);
  return table.durations[Math.max(0, Math.min(last, length - table.short))];
}
