import { execFileSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import i18n from 'i18next';
import locales from '../../../i18n/locales.json';
import { getToastReadingDuration } from './toast-duration';

const root = path.resolve(__dirname, '../../../..');
const originalLocale = i18n.resolvedLanguage;

afterEach(() => {
  i18n.resolvedLanguage = originalLocale;
});

it('ships the timing table generated from the current catalogs', () => {
  execFileSync(
    process.execPath,
    ['scripts/generate_toast_durations.mjs', '--check'],
    { cwd: root },
  );
});

it.each(Object.keys(locales.locales))(
  'uses the translated anchors for %s',
  locale => {
    i18n.resolvedLanguage = locale;
    const catalog = (name: string) =>
      JSON.parse(
        readFileSync(
          path.join(
            root,
            'src/i18n',
            locale,
            'modules/backend',
            name + '.json',
          ),
          'utf8',
        ),
      ).__flat__;
    const short = catalog('user').checkCodeError;
    const long = catalog('learn').agentInputBudgetExceeded;
    expect(getToastReadingDuration(short)).toBe(4000);
    expect(getToastReadingDuration(long)).toBe(12000);
    expect(getToastReadingDuration(long + long)).toBe(12000);
  },
);

it('includes formatted content and the action label when looking up an intermediate duration', () => {
  i18n.resolvedLanguage = 'en-US';
  expect(
    getToastReadingDuration(
      'x'.repeat(26),
      <strong>{'x'.repeat(25)}</strong>,
      <a>{'x'.repeat(25)}</a>,
    ),
  ).toBe(7943);
  expect(getToastReadingDuration('e\u0301'.repeat(78))).toBe(7943);
});
