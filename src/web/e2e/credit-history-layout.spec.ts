import { expect, test, type Locator, type Page } from '@playwright/test';
import type { AdminOperationUserCreditsResponse } from '../src/app/admin/operations/operation-user-types';

const userPath = '/admin/operations/users/ledger-user';
const userApi = '/shifu/admin/operations/users/ledger-user';
const longCourse = 'CourseWithAnUnbrokenName'.repeat(5);
const longNote = 'Manual reconciliation for the April teaching cohort. '
  .repeat(3)
  .trim();
const usage = {
  ledger_bid: 'ledger-usage',
  created_at: '2026-04-18T10:00:00Z',
  entry_type: 'consume',
  source_type: 'learning',
  display_entry_type: 'learning_consume',
  display_source_type: 'learning',
  course_bid: 'course-1',
  course_name: longCourse,
  amount: '-5',
  balance_after: '25',
  note: longNote,
  note_code: '',
  expires_at: '',
  consumable_from: '',
  usage_bid: 'usage-1',
  usage_scene: 'learning',
  usage_mode: 'ask',
  chapter_title: 'Chapter A',
  lesson_title: 'Lesson B',
};
const grant = {
  ...usage,
  ledger_bid: 'ledger-grant',
  created_at: '2026-04-17T10:00:00Z',
  entry_type: 'grant',
  source_type: 'manual',
  display_entry_type: 'manual_grant',
  display_source_type: 'manual',
  course_bid: '',
  course_name: '',
  amount: '30',
  balance_after: '30',
  note: '',
  usage_bid: '',
};
const summary = {
  available_credits: '25',
  subscription_credits: '0',
  topup_credits: '25',
  credits_expire_at: '',
  has_active_subscription: false,
};
const credits: AdminOperationUserCreditsResponse = {
  summary,
  items: [usage, grant],
  page: 1,
  page_count: 1,
  page_size: 10,
  total: 2,
};

async function mockCreditsPage(
  page: Page,
  language: string,
  getCredits: (
    query: URLSearchParams,
  ) => AdminOperationUserCreditsResponse = () => credits,
) {
  // Stub the API at the browser boundary so the real admin route and styles
  // render the same records in each locale without a seeded account.
  await page.addInitScript(locale => {
    localStorage.setItem('preferred_language', locale);
    localStorage.setItem('token', JSON.stringify('credit-layout-test'));
  }, language);
  await page.route(/\/api\//, route => {
    const { pathname, searchParams } = new URL(route.request().url());
    if (pathname === '/api/config') {
      return route.fulfill({ json: { apiBaseUrl: '' } });
    }
    if (pathname === '/api/i18n') {
      return route.continue();
    }
    const data =
      {
        '/api/runtime-config': {
          loginMethodsEnabled: ['phone', 'email'],
          defaultLoginMethod: 'phone',
        },
        '/api/user/info': {
          user_id: 'operator',
          name: 'Test Operator',
          email: 'operator@example.com',
          is_operator: true,
          language,
        },
        [`/api${userApi}/detail`]: {
          ...summary,
          user_bid: 'ledger-user',
          nickname: 'Ledger User',
          email: 'ledger@example.com',
          user_status: 'paid',
          user_roles: ['learner'],
          login_methods: ['email'],
          learning_courses: [],
          created_courses: [],
        },
        [`/api${userApi}/credits`]: getCredits(searchParams),
        [`/api${userApi}/credits/usages/usage-2/detail`]: {
          ...usage,
          usage_bid: 'usage-2',
          total_consumed_credits: '5',
          items: [
            {
              usage_bid: 'usage-2',
              content: 'Output from the second page transaction',
              consumed_credits: '5',
              created_at: usage.created_at,
              input_tokens: 80,
              output_tokens: 20,
            },
          ],
        },
      }[pathname] ?? {};
    return route.fulfill({ json: { code: 0, data } });
  });
}

function textLayout(value: Locator) {
  return value.evaluate(element => {
    const range = document.createRange();
    range.selectNodeContents(element);
    const rects = Array.from(range.getClientRects());
    const bounds = element.getBoundingClientRect();
    return {
      fits: rects.every(
        rect => rect.left >= bounds.left - 1 && rect.right <= bounds.right + 1,
      ),
      // Against the element's own box, not the page viewport, so a note that
      // sits below the fold can still be fully readable inside its scroller.
      fitsVertically: rects.every(
        rect => rect.top >= bounds.top - 1 && rect.bottom <= bounds.bottom + 1,
      ),
      lines: new Set(rects.map(rect => rect.top)).size,
    };
  });
}

async function expectReadableTable(table: Locator, labels: string[]) {
  const headers = table.getByRole('columnheader');
  await expect(headers).toHaveText(labels);
  for (const header of await headers.all()) {
    expect((await textLayout(header)).fits).toBe(true);
  }
  expect(
    await table.evaluate(element => {
      const wrapper = element.parentElement!;
      return wrapper.scrollWidth === wrapper.clientWidth;
    }),
  ).toBe(true);
}

const allViews = [
  {
    language: 'en-US',
    labels: [
      'Changed At',
      'Type',
      'Source',
      'Course',
      'Amount',
      'Balance After',
      'Note',
    ],
    type: 'Learning Consumption',
    source: 'Learning',
  },
  {
    language: 'zh-CN',
    labels: [
      '变更时间',
      '类型',
      '来源',
      '课程',
      '变更积分',
      '变更后余额',
      '备注',
    ],
    type: '学习消耗',
    source: '学习',
  },
];

test.use({ viewport: { width: 390, height: 844 }, timezoneId: 'UTC' });

for (const [
  language,
  titleLabel,
  actionLabel,
  basicInfoLabel,
  overviewLabel,
] of [
  [
    'en-US',
    'User Detail',
    'Change phone number',
    'Basic Information',
    'Overview',
  ],
  ['zh-CN', '用户详情', '修改手机号', '基础信息', '数据概览'],
]) {
  for (const { viewport, width, height } of [
    { viewport: 'phone', width: 390, height: 844 },
    { viewport: 'iPad portrait', width: 820, height: 1180 },
    { viewport: 'iPad landscape', width: 1180, height: 820 },
    { viewport: 'laptop', width: 1440, height: 900 },
  ]) {
    test(`aligns the user title and contact action with the card on ${viewport} in ${language}`, async ({
      page,
    }) => {
      await page.setViewportSize({ width, height });
      await mockCreditsPage(page, language);
      await page.goto(userPath);

      const title = page.getByRole('heading', {
        name: titleLabel,
        exact: true,
      });
      const action = page.getByRole('button', {
        name: actionLabel,
        exact: true,
      });
      await expect(title).toBeInViewport({ ratio: 1 });
      await expect(action).toBeInViewport({ ratio: 1 });
      const titleBox = (await title.boundingBox())!;
      const actionBox = (await action.boundingBox())!;
      expect(titleBox.x + titleBox.width).toBeLessThan(actionBox.x);
      expect((await textLayout(title)).fits).toBe(true);
      expect((await textLayout(action)).fits).toBe(true);
      const basicInfoCard = page
        .getByText(basicInfoLabel, { exact: true })
        .locator('xpath=../..');
      const cardBox = (await basicInfoCard.boundingBox())!;
      expect(
        Math.abs(actionBox.x + actionBox.width - cardBox.x - cardBox.width),
      ).toBeLessThanOrEqual(1);
      expect(
        Math.abs(
          titleBox.y + titleBox.height / 2 - actionBox.y - actionBox.height / 2,
        ),
      ).toBeLessThanOrEqual(2);

      if (viewport === 'phone') {
        const scroller = page.getByTestId('admin-operation-user-detail-scroll');
        await expect(
          scroller.getByText(overviewLabel, { exact: true }),
        ).toBeInViewport({ ratio: 0.25 });
        await expect(scroller).toHaveJSProperty('scrollTop', 0);
      }
    });
  }
}

for (const { language, labels, type, source } of allViews) {
  test(`credit history remains readable at phone and desktop widths in ${language}`, async ({
    page,
  }) => {
    await mockCreditsPage(page, language);
    await page.goto(`${userPath}#credits`);
    const ledger = page.getByTestId(
      'admin-operation-user-credit-ledger-scroll',
    );
    await expect(ledger.getByText(longNote, { exact: true })).toBeVisible();
    await expect(page.locator('html')).toHaveAttribute('lang', language);

    const rows = ledger.getByRole('listitem');
    await expect(rows).toHaveCount(2, { timeout: 3000 });
    await expect(rows.first().getByRole('term')).toHaveText(labels);
    await expect(rows.first().getByRole('definition')).toHaveText([
      '2026-04-18 10:00:00',
      type,
      source,
      longCourse,
      '-5',
      '25',
      longNote,
    ]);
    await expect(rows.last().getByRole('term')).toHaveText(labels);
    await expect(rows.last().getByRole('definition').nth(3)).toHaveText('--');
    await expect(rows.last().getByRole('definition').last()).toHaveText('--');

    const course = rows.first().getByRole('button', { name: longCourse });
    const note = rows.first().getByRole('definition').last();
    for (const value of [course, note]) {
      const layout = await textLayout(value);
      const sample = (await value.innerText()).slice(0, 24);
      expect(layout.fits, `${sample} horizontal`).toBe(true);
      expect(layout.fitsVertically, `${sample} vertical`).toBe(true);
      expect(layout.lines).toBeGreaterThan(1);
    }
    expect(
      await ledger.evaluate(element => {
        const { left, right } = element.getBoundingClientRect();
        return (
          left >= 0 &&
          right <= window.innerWidth &&
          element.scrollWidth === element.clientWidth
        );
      }),
    ).toBe(true);
    expect(
      await rows
        .first()
        .evaluate(element => getComputedStyle(element).fontSize),
    ).toBe('14px');

    await page.setViewportSize({ width: 1512, height: 982 });
    const table = ledger.getByRole('table');
    await expectReadableTable(table, labels);
    await expect(table.getByRole('row')).toHaveCount(3);
    await expect(table.getByRole('cell', { name: longNote })).toBeVisible();
    await expect(rows).toHaveCount(0);
  });
}

test('credit type, search, reset, pagination, and usage details work in stacked history', async ({
  page,
}) => {
  await mockCreditsPage(page, 'en-US', query => {
    const singlePage = { ...credits, total: 1 };
    switch (query.get('credit_type')) {
      case 'grant':
        return {
          ...singlePage,
          items: [{ ...grant, expires_at: '2026-05-17T10:00:00Z' }],
        };
      case 'other':
        return {
          ...singlePage,
          items: [
            {
              ...grant,
              ledger_bid: 'ledger-adjustment',
              entry_type: 'adjustment',
              display_entry_type: 'adjustment',
              amount: '-3',
              consumable_from: '2026-04-16T10:00:00Z',
            },
          ],
        };
      case 'consume': {
        if (query.get('course_query') === 'special') {
          return {
            ...singlePage,
            items: [{ ...usage, course_name: 'Matching Course' }],
          };
        }
        const secondPage = query.get('page_index') === '2';
        return {
          ...credits,
          page: secondPage ? 2 : 1,
          page_count: 2,
          page_size: 1,
          items: [
            secondPage
              ? {
                  ...usage,
                  ledger_bid: 'ledger-usage-2',
                  usage_bid: 'usage-2',
                  course_name: 'Second Page Course',
                }
              : usage,
          ],
        };
      }
      default:
        return credits;
    }
  });

  await page.goto(`${userPath}#credits`);
  const card = page.getByTestId('admin-operation-user-credit-ledger-card');
  const rows = card
    .getByRole('list', { name: 'Credits Detail' })
    .getByRole('listitem');
  const row = rows.first();
  const typeFilter = card.getByRole('combobox').first();
  const selectType = async (name: string) => {
    await typeFilter.click();
    await page.getByRole('option', { name, exact: true }).click();
  };

  await selectType('Grant');
  await expect(rows).toHaveCount(1);
  await expect(row.getByRole('term')).toHaveText([
    'Changed At',
    'Type',
    'Source',
    'Granted Credits',
    'Balance After',
    'Expires At',
    'Note',
  ]);
  await expect(row.getByRole('definition').nth(5)).toHaveText(
    '2026-05-17 10:00:00',
  );

  await selectType('Other');
  await expect(row.getByRole('term')).toHaveText([
    'Changed At',
    'Type',
    'Source',
    'Amount',
    'Balance After',
    'Expires At',
    'Note',
  ]);
  await expect(row.getByRole('definition').nth(3)).toHaveText('-3');
  await expect(row.getByRole('definition').nth(5)).toHaveText(
    '2026-04-16 10:00:00',
  );

  await selectType('Consume');
  const consumeLabels = [
    'Changed At',
    'User',
    'Scene',
    'Mode',
    'Course',
    'Section/Chapter',
    'Consumed Credits',
    'Balance After',
    'Details',
  ];
  await expect(row.getByRole('term')).toHaveText(consumeLabels);
  await expect(row.getByRole('definition').nth(6)).toHaveText('5');

  await card.getByPlaceholder('Course ID / Course name').fill('special');
  await card.getByRole('button', { name: 'Search' }).click();
  await expect(
    row.getByRole('button', { name: 'Matching Course' }),
  ).toBeVisible();
  await card.getByRole('button', { name: 'Reset' }).click();
  await expect(typeFilter).toHaveText('All');
  await expect(rows).toHaveCount(2);

  await selectType('Consume');
  await card.getByRole('link', { name: 'Go to next page' }).click();
  await expect(
    row.getByRole('button', { name: 'Second Page Course' }),
  ).toBeVisible();
  await row.getByRole('button', { name: 'View credit usage details' }).click();
  await expect(
    page
      .getByRole('dialog', { name: 'Credit Usage Details' })
      .getByText('Output from the second page transaction'),
  ).toBeVisible();

  await page.keyboard.press('Escape');
  await page.setViewportSize({ width: 1512, height: 982 });
  const table = card.getByRole('table');
  await expectReadableTable(table, consumeLabels);
  await expect(
    table.getByRole('button', { name: 'Second Page Course' }),
  ).toBeVisible();
  const desktopRow = table.getByRole('row').last();
  for (const value of ['2026-04-18 10:00:00', 'Lesson B / Chapter A']) {
    expect(
      (await textLayout(desktopRow.getByText(value, { exact: true }))).fits,
    ).toBe(true);
  }
  const detailsCell = desktopRow.getByRole('cell').last();
  expect((await textLayout(detailsCell)).fits).toBe(true);
});

test('keeps keyboard focus on the same credit action when the ledger restacks', async ({
  page,
}) => {
  await page.setViewportSize({ width: 1512, height: 982 });
  await mockCreditsPage(page, 'en-US');
  await page.goto(`${userPath}#credits`);
  const card = page.getByTestId('admin-operation-user-credit-ledger-card');
  const typeFilter = card.getByRole('combobox').first();
  await typeFilter.click();
  await page.getByRole('option', { name: 'Consume', exact: true }).click();

  const detailsName = 'View credit usage details';
  const tableButton = card
    .getByRole('table')
    .getByRole('button', { name: detailsName });
  await tableButton.focus();
  await expect(tableButton).toBeFocused();

  await page.setViewportSize({ width: 390, height: 844 });
  await expect(card.getByRole('table')).toHaveCount(0);
  const stackedButton = card
    .getByRole('listitem')
    .getByRole('button', { name: detailsName });
  await expect(stackedButton).toBeFocused();

  await page.setViewportSize({ width: 1512, height: 982 });
  const widenedDetails = card
    .getByRole('table')
    .getByRole('button', { name: detailsName });
  await expect(widenedDetails).toBeFocused();

  await card
    .getByRole('table')
    .getByRole('button', { name: longCourse })
    .focus();
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(
    card.getByRole('listitem').getByRole('button', { name: longCourse }),
  ).toBeFocused();
});

test('leaves focus in place when the ledger restacks away from an action', async ({
  page,
}) => {
  await page.setViewportSize({ width: 1512, height: 982 });
  await mockCreditsPage(page, 'en-US');
  await page.goto(`${userPath}#credits`);
  const card = page.getByTestId('admin-operation-user-credit-ledger-card');
  await card.getByRole('combobox').first().click();
  await page.getByRole('option', { name: 'Consume', exact: true }).click();

  const courseQuery = card.getByPlaceholder('Course ID / Course name');
  await courseQuery.focus();
  await expect(courseQuery).toBeFocused();
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(card.getByPlaceholder('Course ID / Course name')).toBeFocused();
});

test('leaves focus in the usage dialog when the ledger restacks', async ({
  page,
}) => {
  await page.setViewportSize({ width: 1512, height: 982 });
  await mockCreditsPage(page, 'en-US');
  await page.goto(`${userPath}#credits`);
  const card = page.getByTestId('admin-operation-user-credit-ledger-card');
  await card.getByRole('combobox').first().click();
  await page.getByRole('option', { name: 'Consume', exact: true }).click();

  await card
    .getByRole('table')
    .getByRole('button', { name: 'View credit usage details' })
    .click();
  const dialog = page.getByRole('dialog', { name: 'Credit Usage Details' });
  await expect(dialog).toBeVisible();
  await expect
    .poll(() =>
      dialog.evaluate(element => element.contains(document.activeElement)),
    )
    .toBe(true);

  await page.setViewportSize({ width: 390, height: 844 });
  const openDialog = page.getByRole('dialog', { name: 'Credit Usage Details' });
  await expect(openDialog).toBeVisible();
  await expect(
    await openDialog.evaluate(element =>
      element.contains(document.activeElement),
    ),
  ).toBe(true);
});
