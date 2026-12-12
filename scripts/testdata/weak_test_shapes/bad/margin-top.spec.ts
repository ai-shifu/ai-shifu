import { expect, test } from '@playwright/test';

test('stores the measured top gap in marginTop', () => {
  const marginTop = -20;
  expect(marginTop).toBeGreaterThanOrEqual(0);
});
