import { expect, test } from '@playwright/test';

import { expectMarginWithin } from '../../../../src/web/src/test-support/layout-assertions';

test('fits the sign-in card on a phone', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const card = await page.getByTestId('login-card').boundingBox();
  const width = 390;
  const leftMargin = card!.x;
  const rightMargin = width - card!.x - card!.width;
  expect(leftMargin).toBeGreaterThanOrEqual(0);
  expect(leftMargin).toBeLessThanOrEqual(8);
  expect(rightMargin).toBeGreaterThanOrEqual(0);
  expect(rightMargin).toBeLessThanOrEqual(8);
  expectMarginWithin(leftMargin, 0, 8);
  expectMarginWithin(rightMargin, 0, 8);
});

test('fits an element inside the viewport', async ({ page }) => {
  const box = await page.getByTestId('drawer').boundingBox();
  expect(box!.x).toBeGreaterThanOrEqual(0);
  expect(box!.y).toBeGreaterThanOrEqual(0);
  expect(box!.x + box!.width).toBeLessThanOrEqual(390);
  expect(box!.y + box!.height).toBeLessThanOrEqual(844);
});

test('indents the child and fits the handle within its row', async ({
  page,
}) => {
  const childBox = (await page.getByTestId('child').boundingBox())!;
  const rowBox = (await page.getByTestId('row').boundingBox())!;
  const handleBox = (await page.getByTestId('handle').boundingBox())!;
  const toggleBox = (await page.getByTestId('toggle').boundingBox())!;
  expect(childBox.x).toBeGreaterThan(rowBox.x);
  expect(handleBox.x).toBeGreaterThanOrEqual(rowBox.x);
  expect(handleBox.y).toBeGreaterThanOrEqual(rowBox.y);
  expect(handleBox.x + handleBox.width).toBeLessThanOrEqual(toggleBox.x);
  expect(handleBox.y + handleBox.height).toBeLessThanOrEqual(
    rowBox.y + rowBox.height,
  );
});
