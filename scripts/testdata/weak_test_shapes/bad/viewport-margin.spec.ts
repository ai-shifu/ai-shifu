import { expect, test } from '@playwright/test';

test('never checks the drawer right edge', async ({ page }) => {
  const box = await page.getByTestId('drawer').boundingBox();
  expect(box!.x).toBeGreaterThanOrEqual(
    0,
  );
});
