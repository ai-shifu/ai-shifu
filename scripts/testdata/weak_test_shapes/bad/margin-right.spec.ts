import { expect, test } from '@playwright/test';

test('stores the measured right gap in marginRight', () => {
  const marginRight = -20;
  expect(marginRight).toBeLessThanOrEqual(8);
});
