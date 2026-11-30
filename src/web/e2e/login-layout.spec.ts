import { expect, test, type Locator } from '@playwright/test';
import enAuth from '../../i18n/en-US/modules/auth.json';
import zhAuth from '../../i18n/zh-CN/modules/auth.json';

async function expectNativeHintToFit(input: Locator, width: number) {
  const hint = await input.evaluate((field: HTMLInputElement) => {
    const style = getComputedStyle(field);
    const placeholder = getComputedStyle(field, '::placeholder');
    const canvas = document.createElement('canvas').getContext('2d')!;
    canvas.font = `${placeholder.fontWeight} ${placeholder.fontSize} ${placeholder.fontFamily}`;
    return {
      visible:
        field.matches(':placeholder-shown') && Number(placeholder.opacity) > 0,
      fontSize: parseFloat(placeholder.fontSize),
      textWidth: canvas.measureText(field.placeholder).width,
      available:
        field.clientWidth -
        parseFloat(style.paddingLeft) -
        parseFloat(style.paddingRight),
    };
  });
  expect(hint.visible).toBe(true);
  expect(hint.textWidth, `hint width at ${width}px`).toBeLessThanOrEqual(
    hint.available,
  );
  return hint.fontSize;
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

  test('fits the SMS sign-in hints inside the fields and accepts typing', async ({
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
      const leftMargin = card!.x;
      const rightMargin = width - card!.x - card!.width;
      expect(leftMargin).toBeGreaterThanOrEqual(0);
      expect(leftMargin).toBeLessThanOrEqual(8);
      expect(rightMargin).toBeGreaterThanOrEqual(0);
      expect(rightMargin).toBeLessThanOrEqual(8);
      await expectNativeHintToFit(phone, width);
      await expectNativeHintToFit(code, width);
    }

    await phone.click();
    await expect(phone).toBeFocused();
    await page.keyboard.type('13800138000');
    await expect(phone).toHaveValue('13800138000');
    await phone.fill('');
    await expect(phone).toHaveValue('');
    await expectNativeHintToFit(phone, 430);
  });
});

for (const { locale, auth, placeholder } of [
  {
    locale: 'en-US',
    auth: enAuth,
    placeholder: 'Phone number (CN) or username',
  },
  { locale: 'zh-CN', auth: zhAuth, placeholder: '手机号或用户名' },
]) {
  test.describe(`${locale} password sign-in on phones`, () => {
    test.use({ locale, viewport: { width: 390, height: 844 } });

    test('fits the combined phone or username hint on one line', async ({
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
      await page.getByRole('tab', { name: auth.passwordTab }).click();
      const identifier = page.getByRole('textbox', {
        name: auth.identifierPhoneOrUsername,
      });
      await expect(identifier).toHaveAttribute('placeholder', placeholder);
      await page.evaluate(() => document.fonts.ready);
      for (const width of [320, 375, 390, 430]) {
        await page.setViewportSize({ width, height: 844 });
        await expectNativeHintToFit(identifier, width);
      }
    });
  });
}

test.describe('Chinese sign-in', () => {
  test.use({ locale: 'zh-CN', viewport: { width: 320, height: 568 } });

  test('fits all four sign-in method labels inside their tabs at 375px', async ({
    page,
  }) => {
    await page.setViewportSize({ width: 375, height: 812 });
    await page.route('**/api/runtime-config', route =>
      route.fulfill({
        json: {
          data: {
            loginMethodsEnabled: ['phone', 'email', 'password', 'google'],
          },
        },
      }),
    );
    await page.goto('/login');
    const tabs = page.getByRole('tablist');
    await expect(tabs.getByRole('tab')).toHaveCount(4);
    await page.evaluate(() => document.fonts.ready);
    for (const name of [
      zhAuth.phoneTab,
      zhAuth.email,
      zhAuth.passwordTab,
      zhAuth.googleTab,
    ]) {
      const tab = tabs.getByRole('tab', { name, exact: true });
      await expect(tab).toBeInViewport({ ratio: 1 });
      const fits = await tab.evaluate(button => {
        const range = document.createRange();
        range.selectNodeContents(button);
        const text = range.getBoundingClientRect();
        const box = button.getBoundingClientRect();
        return (
          text.left >= box.left &&
          text.right <= box.right &&
          text.top >= box.top &&
          text.bottom <= box.bottom
        );
      });
      expect(fits, name).toBe(true);
    }
  });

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
      const fontSize = await expectNativeHintToFit(input, width);
      expect(fontSize).toBe(width < 640 ? 16 : 14);
    }
  });
});
