// Run with Node from any checkout. The web bundle only imports the generated table.
import { readFileSync, writeFileSync } from 'node:fs';

const root = new URL('../', import.meta.url);
const readJSON = path => JSON.parse(readFileSync(new URL(path, root), 'utf8'));
const output = new URL('src/web/src/lib/toast-durations.generated.json', root);
const tables = {};
for (const locale of Object.keys(readJSON('src/i18n/locales.json').locales)) {
  const segmenter = new Intl.Segmenter(locale, { granularity: 'grapheme' });
  const length = text => [...segmenter.segment(text.trim().replace(/\s+/g, ' '))].length;
  const catalog = name => readJSON(`src/i18n/${locale}/modules/backend/${name}.json`).__flat__;
  const short = length(catalog('user').checkCodeError);
  const long = length(catalog('learn').agentInputBudgetExceeded);
  if (long <= short) throw new Error(`Invalid toast timing anchors for ${locale}`);
  const durations = Array.from({ length: long - short + 1 }, (_, index) => {
    const t = index / (long - short);
    return Math.round(4000 + 8000 * t * t * (3 - 2 * t));
  });
  tables[locale] = { short, durations };
}
const rows = Object.entries(tables).map(([locale, table]) =>
  '  ' + JSON.stringify(locale) + ': ' + JSON.stringify(table)
);
const generated = '{\n' + rows.join(',\n') + '\n}\n';
if (process.argv.includes('--check')) {
  if (readFileSync(output, 'utf8') !== generated) {
    throw new Error('Refresh the toast timing table with node scripts/generate_toast_durations.mjs');
  }
} else {
  writeFileSync(output, generated);
}
