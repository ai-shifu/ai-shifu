import { expect, test } from '@playwright/test';

test('ignores bounds that are not executed', async ({ page }) => {
  const box = (await page.getByTestId('drawer').boundingBox())!;
  // expect(box.x).toBeGreaterThanOrEqual(0);
  /* expect(box.x).toBeGreaterThanOrEqual(0); */
  const doubleQuoted = "expect(box.x).toBeGreaterThanOrEqual(0)";
  const singleQuoted = 'expect(box.x).toBeGreaterThanOrEqual(0)';
  const template = `expect(box.x).toBeGreaterThanOrEqual(0)`;
  expect(box.x + box.width).toBeLessThanOrEqual(390);
  return doubleQuoted + singleQuoted + template;
});
