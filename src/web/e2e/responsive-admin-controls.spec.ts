import {
  expect,
  test,
  type Locator,
  type Page,
  type Route,
} from '@playwright/test';

async function openAdminPage(
  page: Page,
  path: string,
  locale = 'en-US',
  override?: (route: Route, data: unknown) => Promise<boolean>,
) {
  await page.addInitScript(language => {
    localStorage.setItem('preferred_language', language);
    localStorage.setItem('token', JSON.stringify('responsive-layout-fixture'));
    localStorage.setItem('token_faked', '0');
  }, locale);
  const course = {
    bid: 'course-1',
    name: 'Introduction to algebra',
    title: 'Introduction to algebra',
    description: 'Explore equations through examples.',
    created_user_bid: 'layout-operator',
    state: 1,
    is_owner: true,
    can_publish: true,
    readonly: false,
  };
  const fixtures: Record<string, unknown> = {
    '/api/shifu/shifus/course-1': course,
    '/api/shifu/shifus/course-1/detail': course,
    '/api/shifu/shifus/course-1/outlines': [],
    '/api/profiles/get-profile-item-definitions': [],
    '/api/user/onboarding/status': { eligible: false, scenes: {} },
    '/api/config': { apiBaseUrl: '' },
    '/api/runtime-config': {
      loginMethodsEnabled: ['phone', 'email'],
      defaultLoginMethod: 'phone',
      billingEnabled: true,
      stripeEnabled: true,
      paymentChannels: ['stripe'],
      homeUrl: '/admin',
    },
    '/api/billing/overview': {
      wallet: { available_credits: 120, reserved_credits: 0 },
      subscription: null,
      billing_alerts: [],
    },
    '/api/dashboard/shifus/course-1/ratings': {
      items: [],
      total: 0,
      summary: {
        average_score: '0',
        rating_count: 0,
        user_count: 0,
        latest_rated_at: null,
      },
    },
    '/api/dashboard/shifus/course-1/follow-ups': {
      items: [
        {
          generated_block_bid: 'ask-1',
          user_bid: 'learner-1',
          lesson_title: 'Understanding equations',
          chapter_title: 'Foundations',
        },
      ],
      total: 1,
      summary: {
        follow_up_count: 1,
        user_count: 1,
        lesson_count: 1,
        latest_follow_up_at: null,
      },
    },
    '/api/billing/catalog': {
      plans: [
        ['studio-monthly', 5900],
        ['growth-monthly', 22900],
        ['growth-yearly', 219900],
        ['business-monthly', 41900],
        ['business-yearly', 399900],
        ['scale-monthly', 83900],
        ['scale-yearly', 799900],
      ].map(([plan, price]) => ({
        product_bid: plan,
        product_code: `creator-global-${plan}`,
        product_type: 'plan',
        billing_interval: String(plan).endsWith('yearly') ? 'year' : 'month',
        price_amount: price,
        credit_amount: 3000,
        currency: 'USD',
      })),
      topups: [
        ['credits-250', 2900, 250],
        ['credits-3000', 27900, 3000],
      ].map(([pack, price, credits]) => ({
        product_bid: pack,
        product_code: `creator-global-${pack}`,
        product_type: 'topup',
        price_amount: price,
        credit_amount: credits,
        currency: 'USD',
      })),
    },
    '/api/user/info': {
      user_id: 'layout-operator',
      nickname: 'Layout Operator',
      language: locale,
      has_password: true,
      is_operator: true,
      is_creator: true,
    },
  };

  await page.route('**/api/**', async route => {
    const { pathname } = new URL(route.request().url());
    if (pathname === '/api/i18n') {
      await route.continue();
      return;
    }
    const data = fixtures[pathname] ?? { items: [], total: 0, page_count: 0 };
    if (await override?.(route, data)) return;
    await route.fulfill({
      json:
        pathname === '/api/config' ? data : { code: 0, message: 'OK', data },
    });
  });

  await page.goto(path);
  await expect(page.locator('html')).toHaveAttribute('lang', locale);
  await page.evaluate(() => document.fonts.ready);
}

async function expectReadableText(control: Locator, singleLine = true) {
  await expect(control).toBeVisible();
  await expect
    .poll(() =>
      control.evaluate((element, singleLine) => {
        const range = document.createRange();
        const walker = document.createTreeWalker(element, NodeFilter.SHOW_TEXT);
        const lines: number[] = [];

        for (let node = walker.nextNode(); node; node = walker.nextNode()) {
          if (!node.textContent?.trim()) continue;

          range.selectNodeContents(node);
          let left = 0;
          let right = document.documentElement.clientWidth;
          for (
            let parent = node.parentElement;
            parent;
            parent = parent.parentElement
          ) {
            if (getComputedStyle(parent).overflowX !== 'visible') {
              const box = parent.getBoundingClientRect();
              left = Math.max(left, box.left + parent.clientLeft);
              right = Math.min(
                right,
                box.left + parent.clientLeft + parent.clientWidth,
              );
            }
          }
          for (const line of range.getClientRects()) {
            if (line.width === 0) continue;

            const y = (line.top + line.bottom) / 2;
            const first = document.elementFromPoint(line.left + 1, y);
            const last = document.elementFromPoint(line.right - 1, y);
            if (
              line.left < left - 1 ||
              line.right > right + 1 ||
              !element.contains(first) ||
              !element.contains(last)
            ) {
              return `Clipped text: "${node.textContent}" (${Math.round(line.left)}–${Math.round(line.right)}px, visible area ${Math.round(left)}–${Math.round(right)}px)`;
            }
            lines.push(line.top);
          }
        }
        return lines.length > 0 &&
          (!singleLine || lines.every(top => Math.abs(top - lines[0]) <= 1))
          ? null
          : 'Text did not fit';
      }, singleLine),
    )
    .toBeNull();
}

test('keyboard focus reveals the full Template management tab with the sidebar expanded', async ({
  page,
}) => {
  await page.setViewportSize({ width: 820, height: 1180 });
  await openAdminPage(page, '/admin/operations/credit-notifications');
  await expect(page.locator('#admin-sidebar-panel')).toBeVisible();

  const tabs = page.getByTestId('admin-credit-notification-tabs');
  const first = tabs.getByRole('tab').first();
  const last = tabs.getByRole('tab', { name: /template management/i });
  await first.focus();
  await first.press('End');
  await expect(last).toBeFocused();
  await expect(last).toHaveAttribute('aria-selected', 'true');
  await expectReadableText(last);
});

const tabCases = [
  ['/admin/billing', 'Credit Details', 390, 'en-US'],
  [
    '/admin/operations/credit-notifications',
    'Notification Config',
    390,
    'en-US',
  ],
  ['/admin/operations/config', 'TTS Consumption Multipliers', 390, 'en-US'],
  ['/admin/operations/billing', 'Brand & payment setup', 390, 'en-US'],
  ['/admin/operations/billing', 'Usage Attention', 820, 'en-US'],
  ['/admin/operations/promotions', 'Referral Campaigns', 820, 'en-US'],
  ['/admin/operations/billing', '用量关注', 390, 'zh-CN'],
  ['/admin/operations/promotions', '邀请活动', 390, 'zh-CN'],
] as const;

for (const [path, name, width, locale] of tabCases) {
  test(`${name} is readable and selectable at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 1180 });
    await openAdminPage(page, path, locale);
    if (width === 820) {
      await expect(page.locator('#admin-sidebar-panel')).toBeVisible();
    }

    const tab = page.getByRole('tab', { name, exact: true });
    const first = tab.locator('..').getByRole('tab').first();
    await first.focus();
    if (name === 'Notification Config' || name === 'Brand & payment setup') {
      await first.press('ArrowRight');
    } else {
      await first.press('End');
    }
    await expect(tab).toBeFocused();
    await expect(tab).toHaveAttribute('aria-selected', 'true');
    await expectReadableText(tab);
  });
}

test('Personalization Guide preview and save are readable on one phone row', async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await openAdminPage(page, '/admin/operations/profile-onboarding');
  const preview = page.getByRole('button', {
    name: 'Preview interactive questions',
  });
  const save = page.getByRole('button', { name: 'Save settings' });
  await expect(save).toBeEnabled();
  await preview.focus();
  await preview.press('Tab');
  await expect(save).toBeFocused();
  await expectReadableText(preview);
  await expectReadableText(save);
  expect((await save.boundingBox())?.y).toBe((await preview.boundingBox())?.y);
});

async function expectFullPlaceholder(input: Locator) {
  await expect(input).toBeVisible();
  const widths = await input.evaluate((element: HTMLInputElement) => {
    const style = getComputedStyle(element);
    const placeholderStyle = getComputedStyle(element, '::placeholder');
    const context = document.createElement('canvas').getContext('2d')!;
    context.font = placeholderStyle.font;
    return {
      available:
        element.clientWidth -
        parseFloat(style.paddingLeft) -
        parseFloat(style.paddingRight),
      text: Math.ceil(context.measureText(element.placeholder).width),
    };
  });
  expect(
    widths.available,
    (await input.getAttribute('placeholder')) ?? '',
  ).toBeGreaterThanOrEqual(widths.text);
}

test('Credit Notifications filter labels are unobscured with closed selects at 820px', async ({
  page,
}) => {
  await page.setViewportSize({ width: 820, height: 1180 });
  await openAdminPage(page, '/admin/operations/credit-notifications');
  await expect(page.locator('#admin-sidebar-panel')).toBeVisible();
  for (const label of ['Notification type', 'Delivery status']) {
    await expectReadableText(page.getByText(label, { exact: true }).first());
  }
});

const dashboardCases = [
  ['ratings', 390, 844],
  ['ratings', 820, 1180],
  ['ratings', 1180, 820],
  ['ratings', 1440, 900],
  ['asks', 820, 1180],
  ['follow-ups', 820, 1180],
] as const;

for (const [route, width, height] of dashboardCases) {
  test(`${route} search hints are readable at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    await openAdminPage(page, `/admin/dashboard/course-1/${route}`);
    if (width >= 820) {
      await expect(page.locator('#admin-sidebar-panel')).toBeVisible();
    }
    const chapter = page.getByPlaceholder('Chapter / lesson name', {
      exact: true,
    });
    const learner = page.getByPlaceholder('Mobile / Nickname', { exact: true });
    await expectFullPlaceholder(chapter);
    if (width >= 820) await expectFullPlaceholder(learner);
    if (width === 1180) {
      expect((await chapter.boundingBox())?.y).toBe(
        (await learner.boundingBox())?.y,
      );
    }
  });
}

for (const [locale, statusLabel, value, chapterHint] of [
  ['zh-CN', '原始输出定位', '全部状态', '章/节名称'],
  ['en-US', 'Original Output Status', 'All Statuses', 'Chapter / lesson name'],
] as const) {
  test(`Ask status fits inside the phone filter panel in ${locale}`, async ({
    page,
  }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await openAdminPage(page, '/admin/dashboard/course-1/asks', locale);

    const status = page.getByRole('combobox', {
      name: statusLabel,
      exact: true,
    });
    const chapter = page.getByPlaceholder(chapterHint, { exact: true });
    await status.scrollIntoViewIfNeeded();
    await expect(chapter).toBeVisible();

    const statusBox = (await status.boundingBox())!;
    const chapterBox = (await chapter.boundingBox())!;
    expect(statusBox.x + statusBox.width).toBeLessThanOrEqual(
      chapterBox.x + chapterBox.width + 1,
    );
    await expectReadableText(
      page.getByText(statusLabel, { exact: true }),
      false,
    );
    await expect(status).toHaveText(value);
    await expectReadableText(status);
  });
}

async function expectTextFitsPhoneRow(control: Locator) {
  await expectReadableText(control);
  const widths = await control.evaluate(element => ({
    text: element.textContent?.trim() ?? '',
    available: element.clientWidth,
    textWidth: element.scrollWidth,
  }));
  expect(widths.text.length, widths.text).toBeGreaterThan(0);
  expect(widths.textWidth, widths.text).toBeGreaterThan(0);
  expect(widths.available, widths.text).toBeGreaterThanOrEqual(
    widths.textWidth - 1,
  );
  expect(widths.available, widths.text).toBeLessThanOrEqual(342);
}

test('English Question History filter labels and hints fit on a phone', async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await openAdminPage(page, '/admin/dashboard/course-1/asks');
  await expect(
    page.getByText('Question History', { exact: true }),
  ).toBeVisible();

  const learner = page.getByPlaceholder('Mobile / Nickname', { exact: true });
  const chapter = page.getByPlaceholder('Chapter / lesson name', {
    exact: true,
  });
  const date = page.getByRole('button', {
    name: 'Time Asked',
    exact: true,
  });
  const field = (control: Locator) =>
    control.locator('xpath=ancestor::div[span][1]');

  const learnerLabel = field(learner).getByText('Learner', { exact: true });
  const chapterLabel = field(chapter).getByText('Chapter', { exact: true });
  const dateLabel = field(date).getByText('Time Asked', { exact: true });
  const dateHint = date.getByText('Start time ~ End time', { exact: true });
  for (const control of [learnerLabel, chapterLabel, dateLabel, dateHint]) {
    await control.scrollIntoViewIfNeeded();
    await expectTextFitsPhoneRow(control);
  }
  await learner.scrollIntoViewIfNeeded();
  await chapter.scrollIntoViewIfNeeded();
  await expectFullPlaceholder(learner);
  await expectFullPlaceholder(chapter);

  for (const input of [learner, chapter]) {
    const widths = await input.evaluate((element: HTMLInputElement) => {
      const style = getComputedStyle(element);
      const placeholderStyle = getComputedStyle(element, '::placeholder');
      const context = document.createElement('canvas').getContext('2d')!;
      context.font = placeholderStyle.font;
      return {
        available:
          element.clientWidth -
          parseFloat(style.paddingLeft) -
          parseFloat(style.paddingRight),
        text: Math.ceil(context.measureText(element.placeholder).width),
      };
    });
    expect(widths.text).toBeGreaterThan(0);
    expect(widths.available).toBeLessThanOrEqual(342);
  }
});

test('Promotions coupon search hints fit at 1440px', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await openAdminPage(page, '/admin/operations/promotions');
  for (const hint of [
    'Coupon code',
    'Coupon name',
    'Course ID / Course name',
  ]) {
    await expectFullPlaceholder(page.getByPlaceholder(hint, { exact: true }));
  }
});

test('Orders hints and closed values fit with their chevrons at 1440px', async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await openAdminPage(page, '/admin/orders');
  await expectFullPlaceholder(
    page.getByPlaceholder('Email or Mobile', { exact: true }),
  );

  const course = page.getByRole('button', { name: 'Course Name', exact: true });
  const status = page.getByRole('combobox').filter({ hasText: 'Success' });
  for (const [control, value] of [
    [course, 'Course Name'],
    [status, 'Success'],
  ] as const) {
    await expectReadableText(control);
    const text = control.getByText(value, { exact: true });
    const chevron = control.locator('svg').last();
    const right = await text.evaluate(element => {
      const range = document.createRange();
      range.selectNodeContents(element);
      return range.getBoundingClientRect().right;
    });
    const icon = await chevron.boundingBox();
    expect(right).toBeLessThan(icon!.x);
  }
});

test('Voice Clones shows the complete Chinese user search hint at 390px', async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await openAdminPage(page, '/admin/operations/voice-clones', 'zh-CN');
  await expectFullPlaceholder(
    page.getByPlaceholder('昵称 / 手机号 / 邮箱', { exact: true }),
  );
});

test('the billing plan comparison still scrolls inside its own table region', async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await openAdminPage(page, '/admin/billing');
  const comparison = page.getByTestId('global-plan-grid').locator('..');
  await expect(comparison).toBeVisible();
  expect(
    await comparison.evaluate(region => {
      region.scrollLeft = region.scrollWidth;
      return {
        scrollsLocally:
          region.scrollLeft > 0 &&
          getComputedStyle(region).overflowX === 'auto',
        pageStaysFixed:
          document.documentElement.scrollWidth ===
          document.documentElement.clientWidth,
      };
    }),
  ).toEqual({ scrollsLocally: true, pageStaysFixed: true });
});

test('Course Settings and its contents fit after the phone drawer settles', async ({
  page,
}, testInfo) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await openAdminPage(page, '/shifu/course-1');
  const warning = page.getByRole('alertdialog');
  if (await warning.isVisible()) {
    await warning.getByRole('button').last().click();
  }
  const settings = page.locator('[data-onboarding-id="editor-settings-entry"]');
  await expect(settings).toBeVisible();
  await settings.click();

  const drawer = page.getByRole('dialog', { name: 'Course Settings' });
  const close = drawer.getByRole('button', { name: 'Close', exact: true });
  await expect(drawer).toBeVisible();
  await drawer.evaluate(async panel => {
    await Promise.all(
      panel.getAnimations().map(animation => animation.finished),
    );
  });

  const guidance = drawer.getByText(/Used on the course card and learner page/);
  const instructions = drawer.getByRole('textbox', {
    name: 'AI teaching instructions',
  });
  for (const element of [drawer, close, guidance, instructions]) {
    await expect(element).toBeVisible();
    const box = await element.boundingBox();
    expect(box!.x).toBeGreaterThanOrEqual(0);
    expect(box!.x + box!.width).toBeLessThanOrEqual(390);
  }
  await expectReadableText(guidance, false);
  await expectReadableText(
    drawer.getByText('Requirements and constraints for AI teaching'),
    false,
  );
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(
    390,
  );
  await page.screenshot({
    path: testInfo.outputPath('course-settings.png'),
    style: 'nextjs-portal { display: none; }',
  });
  await close.click();
  await expect(drawer).toBeHidden();
});

test('Course Settings preserve a removed dictation slot until the teacher selects the fallback', async ({
  page,
}) => {
  let active = true;
  let rawSlot = '9';
  let catalogReads = 0;
  let title = 'Introduction to algebra';
  const initialAsk = {
    ask_enabled_status: 5102,
    ask_model: '4',
    ask_system_prompt: 'Use the glossary for follow-up answers.',
    ask_provider_config: {
      provider: 'llm',
      mode: 'provider_only',
      config: { custom_setting: 'kept' },
    },
  };
  const ask = { ...initialAsk };
  const saved: Array<Record<string, unknown>> = [];

  await openAdminPage(page, '/shifu/course-1', 'en-US', async (route, data) => {
    const { pathname } = new URL(route.request().url());
    if (pathname === '/api/llm/dictation-model-options') {
      catalogReads++;
      await route.fulfill({
        json: {
          code: 0,
          data: {
            enabled: true,
            ready: true,
            options: [
              {
                index: '1',
                display_name: 'Everyday speech',
                available: true,
                is_default: true,
              },
              {
                index: '3',
                display_name: 'Unavailable speech',
                available: false,
                is_default: false,
              },
            ],
          },
        },
      });
      return true;
    }
    if (pathname !== '/api/shifu/shifus/course-1/detail') return false;
    if (route.request().method() === 'POST') {
      const update = route.request().postDataJSON();
      saved.push(update);
      active = update.dictation_enabled ?? active;
      rawSlot = update.dictation_model_slot ?? rawSlot;
      title = update.name ?? title;
      for (const key of Object.keys(ask) as Array<keyof typeof ask>) {
        if (key in update) Object.assign(ask, { [key]: update[key] });
      }
    }
    await route.fulfill({
      json: {
        code: 0,
        data: {
          ...(data as object),
          ...ask,
          name: title,
          keywords: ['Algebra'],
          price: 0,
          dictation_enabled: active,
          dictation_model_slot: rawSlot,
          dictation_model_index: rawSlot === '9' ? '1' : rawSlot,
          dictation_model_fallback: rawSlot === '9',
        },
      },
    });
    return true;
  });

  const warning = page.getByRole('alertdialog');
  if (await warning.isVisible())
    await warning.getByRole('button').last().click();
  const settings = page.locator('[data-onboarding-id="editor-settings-entry"]');
  const drawer = page.getByRole('dialog', { name: 'Course Settings' });
  const selector = drawer.getByRole('combobox', { name: 'Dictation model' });
  const toggle = drawer.getByRole('switch', { name: 'Enable dictation' });
  const save = drawer.getByRole('button', { name: 'Close', exact: true });

  await settings.click();
  await expect(toggle).toBeChecked();
  await expect(selector).toHaveText('Everyday speech');
  await toggle.click();
  await expect
    .poll(() => saved.at(-1))
    .toMatchObject({ dictation_enabled: false });
  expect(ask).toEqual(initialAsk);
  await toggle.click();
  await expect
    .poll(() => saved.at(-1))
    .toMatchObject({ dictation_enabled: true });
  expect(ask).toEqual(initialAsk);
  await save.click();
  await expect(drawer).toBeHidden();
  expect(ask).toEqual(initialAsk);

  await settings.click();
  await drawer.getByRole('textbox', { name: 'Course name' }).fill('Algebra 2');
  await save.click();
  await expect(drawer).toBeHidden();
  expect(saved.at(-1)).toMatchObject({ name: 'Algebra 2' });
  expect(saved.at(-1)).not.toHaveProperty('dictation_model_slot');

  await settings.click();
  await toggle.click();
  await expect(selector).toHaveCount(0);
  await save.click();
  await expect(drawer).toBeHidden();
  expect(saved.at(-1)).toMatchObject({ dictation_enabled: false });
  expect(rawSlot).toBe('9');

  await settings.click();
  await toggle.click();
  await expect(selector).toHaveText('Everyday speech');
  const beforeOpen = catalogReads;
  await selector.press('Enter');
  await expect.poll(() => catalogReads).toBeGreaterThan(beforeOpen);
  await expect(
    page.getByRole('option', { name: /Unavailable speech/ }),
  ).toHaveAttribute('aria-disabled', 'true');
  await page.getByRole('option', { name: 'Everyday speech' }).press('Enter');
  await save.click();
  await expect(drawer).toBeHidden();
  expect(saved.at(-1)).toMatchObject({
    dictation_enabled: true,
    dictation_model_slot: '1',
  });

  await page.reload();
  await settings.click();
  await expect(toggle).toBeChecked();
  await expect(selector).toHaveText('Everyday speech');
});

for (const state of ['off', 'unavailable', 'readonly', 'unusable'] as const) {
  test(`Course Settings respect dictation availability (${state})`, async ({
    page,
  }) => {
    let writes = 0;
    await openAdminPage(
      page,
      '/shifu/course-1',
      'en-US',
      async (route, data) => {
        const { pathname } = new URL(route.request().url());
        if (pathname === '/api/llm/dictation-model-options') {
          await route.fulfill({
            json: {
              code: 0,
              data: {
                enabled: state !== 'off',
                ready: state !== 'unavailable',
                options: [
                  {
                    index: '1',
                    display_name: 'Everyday speech',
                    available: state !== 'unavailable',
                    is_default: true,
                  },
                  {
                    index: '3',
                    display_name: 'Alternate speech',
                    available: false,
                    is_default: false,
                  },
                ],
              },
            },
          });
          return true;
        }
        if (
          ![
            '/api/shifu/shifus/course-1',
            '/api/shifu/shifus/course-1/detail',
          ].includes(pathname)
        )
          return false;
        if (route.request().method() === 'POST') writes++;
        await route.fulfill({
          json: {
            code: 0,
            data: {
              ...(data as object),
              readonly: state === 'readonly',
              keywords: ['Algebra'],
              price: 0,
              dictation_enabled: true,
              dictation_model_slot: '3',
              dictation_model_index: '3',
              dictation_model_fallback: false,
            },
          },
        });
        return true;
      },
    );
    const warning = page.getByRole('alertdialog');
    if (await warning.isVisible())
      await warning.getByRole('button').last().click();
    const settings = page.locator(
      '[data-onboarding-id="editor-settings-entry"]',
    );
    const catalogResponse = page.waitForResponse(
      '**/api/llm/dictation-model-options',
    );
    await settings.click();
    await catalogResponse;

    const drawer = page.getByRole('dialog', { name: 'Course Settings' });
    const toggle = drawer.getByRole('switch', { name: 'Enable dictation' });
    const selector = drawer.getByRole('combobox', { name: 'Dictation model' });
    if (state === 'off') {
      await expect(toggle).toHaveCount(0);
      await expect(selector).toHaveCount(0);
    } else if (state === 'unavailable' || state === 'readonly') {
      await expect(toggle).toBeChecked();
      await expect(toggle).toBeDisabled();
      await expect(selector).toBeDisabled();
      if (state === 'unavailable')
        await expect(
          drawer.getByText('Dictation is currently unavailable on this site.'),
        ).toBeVisible();
    } else {
      await expect(toggle).toBeEnabled();
      await expect(selector).toHaveText('Alternate speechUnavailable');
      await selector.press('Enter');
      await expect(
        page.getByRole('option', { name: 'Everyday speech' }),
      ).toBeEnabled();
      await expect(
        page.getByRole('option', { name: /Alternate speech/ }),
      ).toHaveAttribute('aria-disabled', 'true');
    }
    expect(writes).toBe(0);
  });
}
