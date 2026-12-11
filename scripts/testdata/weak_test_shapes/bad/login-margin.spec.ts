import { expect, test } from '@playwright/test';

test('fits the sign-in card on a phone', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const card = await page.getByTestId('login-card').boundingBox();
  const width = 390;
  expect(card!.x).toBeLessThanOrEqual(8);
  expect(width - card!.x - card!.width).toBeLessThanOrEqual(8);
});
