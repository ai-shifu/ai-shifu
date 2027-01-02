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
