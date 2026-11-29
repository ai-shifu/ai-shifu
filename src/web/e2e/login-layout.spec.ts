import { expect, test } from '@playwright/test';
import zhAuth from '../../i18n/zh-CN/modules/auth.json';

test('sign-in help has no underline on hover or keyboard focus', async ({
  page,
}) => {
  await page.goto('/login');
  const help = page.locator('a[href="#feedback"]');
  await expect(help).toHaveCSS('text-decoration-line', 'none');
  await help.hover();
  await expect(help).toHaveCSS('text-decoration-line', 'none');
  await page.mouse.move(0, 0);
  await help.focus();
  await page.keyboard.press('Shift+Tab');
  await page.keyboard.press('Tab');
  await expect(help).toBeFocused();
  await expect(help).toHaveCSS('text-decoration-line', 'none');
  await expect(help).not.toHaveCSS('outline-style', 'none');
});

test.describe('Chinese SMS challenge', () => {
  test.use({ locale: 'zh-CN', viewport: { width: 320, height: 568 } });

  test('keeps the full hint visible below the title size', async ({ page }) => {
    await page.goto('/login');
    await page.locator('#phone').fill('13800138000');
    await page.locator('#terms').check();
    await page
      .getByRole('button', { name: zhAuth.sendVerificationCode })
      .click();
    const dialog = page.getByRole('dialog', {
      name: zhAuth.captchaDialogTitle,
    });
    const input = dialog.getByPlaceholder(zhAuth.captchaDialogPlaceholder);
    await expect(input).toBeEnabled();
    await page.evaluate(() => document.fonts.ready);

    for (const width of [320, 580, 1280]) {
      await page.setViewportSize({ width, height: 680 });
      const titleSize = await dialog
        .getByRole('heading')
        .evaluate(heading => parseFloat(getComputedStyle(heading).fontSize));
      const hint = await input.evaluate((field: HTMLInputElement) => {
        const style = getComputedStyle(field);
        const placeholder = getComputedStyle(field, '::placeholder');
        const canvas = document.createElement('canvas').getContext('2d')!;
        canvas.font = `${placeholder.fontWeight} ${placeholder.fontSize} ${placeholder.fontFamily}`;
        return {
          fontSize: parseFloat(placeholder.fontSize),
          textWidth: canvas.measureText(field.placeholder).width,
          available:
            field.clientWidth -
            parseFloat(style.paddingLeft) -
            parseFloat(style.paddingRight),
        };
      });
      expect(hint.textWidth, `hint width at ${width}px`).toBeLessThanOrEqual(
        hint.available,
      );
      expect(hint.fontSize).toBeLessThan(titleSize);
    }
  });
});
