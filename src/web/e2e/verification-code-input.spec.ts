import { expect, test } from '@playwright/test';

test('clicking the verification code box only moves focus when code entry is available', async ({
  page,
}) => {
  await page.route('**/api/runtime-config*', route =>
    route.fulfill({
      json: { code: 0, data: { loginMethodsEnabled: ['email'] } },
    }),
  );
  await page.route('**/api/user/send_email_code', route =>
    route.fulfill({ json: { code: 0, data: { expire_in: 300 } } }),
  );

  await page.goto('/login');
  const email = page.getByRole('textbox', { name: 'Email', exact: true });
  const code = page.getByRole('textbox', { name: 'Verification code' });
  await email.fill('learner@example.com');
  await expect(code).toBeDisabled();
  await code.click({ force: true });
  await expect(email).toBeFocused();

  await page.getByRole('checkbox').check();
  await page.getByRole('button', { name: 'Send Code' }).click();
  await code.click();
  await expect(code).toBeFocused();
  await page.keyboard.type('1234');
  await expect(code).toHaveValue('1234');
});
