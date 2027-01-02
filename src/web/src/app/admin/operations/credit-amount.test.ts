jest.unmock('i18next');

import { readFileSync } from 'node:fs';
import path from 'node:path';
import i18next from 'i18next';
import ICU from 'i18next-icu';
import locales from '../../../../../i18n/locales.json';
import { isPositiveCreditAmount } from './credit-amount';

test.each([
  ['1.250', 2, true],
  ['1.25', 1, false],
  ['1.000', 0, true],
  ['.01', 0, false],
  ['.001', 3, true],
  ['0009999999999.9999999999', 10, true],
  ['10000000000', 10, false],
  ['1.000000000000000001', 10, false],
  ['0.00', 2, false],
  ['-2', 2, false],
  ['NaN', 2, false],
  ['Infinity', 2, false],
  ['1.2.3', 2, false],
])('validates %s at precision %i', (text, precision, expected) => {
  expect(isPositiveCreditAmount(text, precision)).toBe(expected);
});

test.each(Object.keys(locales.locales))(
  'renders the actual credit limit in %s',
  async lng => {
    const dir = path.resolve(__dirname, '../../../../../i18n', lng, 'modules');
    const catalog = (name: string) =>
      JSON.parse(readFileSync(path.join(dir, name + '.json'), 'utf8'));
    const translation = {
      grant: catalog('operations-user').grantDialog.validation.amountRequired,
      bonus: catalog('operations-promotion').validation
        .packageCampaignBonusInvalid,
    };
    const i18n = i18next.createInstance().use(new ICU());
    await i18n.init({
      lng,
      fallbackLng: false,
      resources: { [lng]: { translation } },
    });
    for (const key of ['grant', 'bonus']) {
      const message = i18n.t(key, { precision: 7 });
      expect(message).toContain('7');
      expect(message).not.toMatch(/[{}]/);
    }
  },
);
