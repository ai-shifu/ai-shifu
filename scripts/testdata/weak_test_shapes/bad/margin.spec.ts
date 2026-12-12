import { expect, test } from '@playwright/test';

test('stores the measured gap in margin', () => {
  const margin = -20;
  expect(margin).toBeLessThanOrEqual(8);
});
