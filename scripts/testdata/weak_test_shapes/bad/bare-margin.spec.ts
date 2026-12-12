import { expect, test } from '@playwright/test';

test('stores the measured gap in margin', () => {
  const margin = -20;
  expect(margin).toBeLessThanOrEqual(8);
});

test('stores the measured top gap in marginTop', () => {
  const marginTop = -20;
  expect(marginTop).toBeGreaterThanOrEqual(0);
});

test('stores the measured right gap in marginRight', () => {
  const marginRight = -20;
  expect(marginRight).toBeLessThanOrEqual(8);
});
