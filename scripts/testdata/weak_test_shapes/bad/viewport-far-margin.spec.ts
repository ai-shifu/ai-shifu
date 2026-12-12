import { expect, test } from '@playwright/test';

test('never checks the drawer left edge', async ({ page }) => {
  const viewport = { width: 390, height: 844 };
  const box = await page.getByTestId('drawer').boundingBox();
  expect(box!.x + box!.width).toBeLessThanOrEqual(viewport.width);
});
