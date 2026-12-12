import { expect, test } from '@playwright/test';

test('orders and aligns adjacent controls', async ({ page }) => {
  const first = (await page.getByTestId('first').boundingBox())!;
  const second = (await page.getByTestId('second').boundingBox())!;

  expect(second.x).toBeGreaterThanOrEqual(first.x);
  expect(first.y).toBeLessThanOrEqual(second.y);
});

test('allows a wrapped peer coordinate with a trailing comma', async ({
  page,
}) => {
  const first = (await page.getByTestId('first').boundingBox())!;
  const second = (await page.getByTestId('second').boundingBox())!;

  expect(second.x).toBeGreaterThanOrEqual(
    first.x,
  );
  expect(second.x).toBeGreaterThanOrEqual(first.x,);
});
