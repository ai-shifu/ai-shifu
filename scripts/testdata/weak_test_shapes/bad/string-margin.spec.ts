import { expect, test } from '@playwright/test';

test('ignores a lower bound that exists only in a double-quoted string', async ({
  page,
}) => {
  const box = await page.getByTestId('drawer').boundingBox();
  const note = "expect(box.x).toBeGreaterThanOrEqual(0)";
  expect(box.x + box.width).toBeLessThanOrEqual(390);
  return note;
});

test('ignores a lower bound that exists only in a single-quoted string', async ({
  page,
}) => {
  const box = await page.getByTestId('drawer').boundingBox();
  const note = 'expect(box.x).toBeGreaterThanOrEqual(0)';
  expect(box.x + box.width).toBeLessThanOrEqual(390);
  return note;
});

test('ignores a lower bound that exists only in a template string', async ({
  page,
}) => {
  const box = await page.getByTestId('drawer').boundingBox();
  const note = `expect(box.x).toBeGreaterThanOrEqual(0)`;
  expect(box.x + box.width).toBeLessThanOrEqual(390);
  return note;
});
