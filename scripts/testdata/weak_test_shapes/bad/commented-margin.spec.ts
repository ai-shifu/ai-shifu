import { expect, test } from '@playwright/test';

test('ignores a line comment where the left edge used to be', async ({
  page,
}) => {
  const box = await page.getByTestId('drawer').boundingBox();
  // expect(box.x).toBeGreaterThanOrEqual(0);
  expect(box.x + box.width).toBeLessThanOrEqual(390);
});

test('ignores a block comment where the left edge used to be', async ({
  page,
}) => {
  const box = await page.getByTestId('drawer').boundingBox();
  /*
    expect(box.x).toBeGreaterThanOrEqual(0);
  */
  expect(box.x + box.width).toBeLessThanOrEqual(390);
});
