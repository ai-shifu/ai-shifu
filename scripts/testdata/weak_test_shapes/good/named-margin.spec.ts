import { expect, test } from '@playwright/test';

test('checks both bounds of a measured margin', () => {
  const margin = 4;
  expect(margin).toBeGreaterThanOrEqual(0);
  expect(margin).toBeLessThanOrEqual(8);
});

test('does not treat unrelated names as margins', () => {
  const manager = 4;
  const imaging = 4;
  const styles = { 'margin-left': 4 };
  expect(manager).toBeGreaterThanOrEqual(0);
  expect(imaging).toBeLessThanOrEqual(8);
  expect(styles['margin-left']).toBeGreaterThanOrEqual(0);
});
