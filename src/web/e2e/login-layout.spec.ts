import { expect, test, type Locator } from '@playwright/test';
import enAuth from '../../i18n/en-US/modules/auth.json';
import zhAuth from '../../i18n/zh-CN/modules/auth.json';

async function expectHintToFit(field: Locator) {
  const copy = await field.getAttribute('placeholder');
  const hint = field.locator('..').getByText(copy!, { exact: true });
  await expect(hint).toBeVisible();
  const box = await field.boundingBox();
  const fits = await hint.evaluate((element, bounds) => {
    const range = document.createRange();
    range.selectNodeContents(element);
    const lines = Array.from(range.getClientRects());
    return (
      lines.length > 0 &&
      lines.every(
        line =>
          line.left >= bounds.x &&
          line.right <= bounds.x + bounds.width &&
          line.top >= bounds.y &&
          line.bottom <= bounds.y + bounds.height,
      )
    );
  }, box!);
  expect(fits, `Visible text must fit the input: ${copy}`).toBe(true);
}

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

test.describe('English sign-in on phones', () => {
  test.use({ locale: 'en-US', viewport: { width: 390, height: 844 } });

  test('fits the SMS sign-in hints inside the fields and accepts typing through the hint', async ({
    page,
  }) => {
    await page.goto('/login');
    const phone = page.getByRole('textbox', {
      name: enAuth.phone,
      exact: true,
    });
    const code = page.getByRole('textbox', {
      name: enAuth.smsVerificationCode,
    });
    await expect(phone).toHaveAttribute(
      'placeholder',
      'Please enter phone number',
    );
    await expect(code).toHaveAttribute(
      'placeholder',
      enAuth.verificationCodePlaceholder,
    );
    await page.evaluate(() => document.fonts.ready);

    for (const width of [375, 390, 430]) {
      await page.setViewportSize({ width, height: 844 });
      const card = await page.getByTestId('login-card').boundingBox();
      expect(card!.x).toBeLessThanOrEqual(8);
      expect(width - card!.x - card!.width).toBeLessThanOrEqual(8);
      await expectHintToFit(phone);
      await expectHintToFit(code);
    }

    const hint = page.getByText(enAuth.phonePlaceholder, { exact: true });
    const box = await hint.boundingBox();
    await page.mouse.click(box!.x + box!.width / 2, box!.y + box!.height / 2);
    await expect(phone).toBeFocused();
    await page.keyboard.type('13800138000');
    await expect(phone).toHaveValue('13800138000');
    await expect(hint).toBeHidden();
    await phone.fill('');
    await expect(hint).toBeVisible();
  });

  test('specifies Mainland China for the combined phone or username field', async ({
    page,
  }) => {
    await page.route('**/api/runtime-config', route =>
      route.fulfill({
        json: {
          data: {
            loginMethodsEnabled: ['phone', 'password'],
            defaultLoginMethod: 'phone',
          },
        },
      }),
    );
    await page.goto('/login');
    await page.getByRole('tab', { name: enAuth.passwordTab }).click();
    const identifier = page.getByRole('textbox', {
      name: enAuth.identifierPhoneOrUsername,
    });
    await expect(identifier).toHaveAttribute(
      'placeholder',
      'Mainland China phone number or username',
    );
    await page.evaluate(() => document.fonts.ready);
    await expectHintToFit(identifier);
  });
});

test.describe('Chinese SMS challenge', () => {
  test.use({ locale: 'zh-CN', viewport: { width: 320, height: 568 } });

  test('fits the full hint at the original input size', async ({ page }) => {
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
    await expect(dialog.getByRole('heading')).toHaveCSS('font-size', '16px');
    await page.evaluate(() => document.fonts.ready);

    for (const width of [320, 375, 390, 580, 639, 640, 1280]) {
      await page.setViewportSize({ width, height: 680 });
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
      expect(hint.fontSize).toBe(width < 640 ? 16 : 14);
    }
  });
});
