import { expect, test, type Page } from '@playwright/test';
import { checkDictationLayout, layouts } from './dictation-layout';

import {
  image,
  openDictationLesson,
  type DictationFixture,
} from './dictation-fixture';

const record = {
  element_type: 'text',
  element_bid: 'fixture-content',
  generated_block_bid: 'fixture-block',
  content: 'Teaching content',
  is_dictation_anchor: true,
  is_marker: true,
  is_new: false,
  is_renderable: true,
  is_speakable: false,
};
async function openAsk(
  page: Page,
  options: DictationFixture & { live?: boolean } = {},
) {
  const fixture = await openDictationLesson(
    page,
    options,
    [record],
    options.live ? 'live_voice' : 'text',
  );
  await expect(page.getByText('Teaching content')).toBeVisible();
  const draft = page.getByRole('textbox');
  if (!(await draft.isVisible())) {
    await page
      .getByRole('button', {
        name: options.locale === 'zh-CN' ? /追问/ : /ask/i,
      })
      .first()
      .click();
  }
  await expect(draft).toBeEditable();
  return {
    ...fixture,
    draft,
    mic: page.getByRole('button', { name: 'Dictate a question', exact: true }),
    stop: page.getByRole('button', { name: 'Stop and edit' }),
    send: page.getByRole('button', { name: 'Send', exact: true }),
  };
}

test('keyboard Stop inserts editable speech and preserves the selection', async ({
  page,
}) => {
  const { draft, mic, stop, uploads, questions, capture } = await openAsk(page);
  await draft.fill('Keep this wording');
  await draft.evaluate((field: HTMLTextAreaElement) =>
    field.setSelectionRange(5, 9),
  );
  await mic.press('Space');
  await expect(stop).toBeEnabled();
  const cancel = page.getByRole('button', { name: 'Cancel dictation' });
  await expect(cancel).toBeFocused();
  await page.keyboard.press('Tab');
  await expect(stop).toBeFocused();
  await page.waitForTimeout(500);
  await stop.press('Enter');
  await expect(draft).toHaveValue('Keep spoken words wording');
  expect(
    await draft.evaluate((field: HTMLTextAreaElement) => field.selectionStart),
  ).toBe(17);
  expect(uploads).toHaveLength(1);
  expect(uploads[0].toString()).toContain('fixture-content');
  expect(questions).toEqual([]);
  expect(await capture()).toEqual({ opens: 1, stops: 1 });
});

test('Only the regular submit button sends the edited draft after repeated activation', async ({
  page,
}) => {
  const { draft, mic, stop, send, uploads, questions, capture } =
    await openAsk(page);
  await draft.fill('My draft');
  await page.locator('input[type=file]').setInputFiles(image);
  await expect(mic).toBeEnabled();
  await mic.evaluate((button: HTMLButtonElement) => {
    button.click();
    button.click();
  });
  await expect(stop).toBeEnabled();
  await page.waitForTimeout(500);
  await expect(
    stop.locator('..').getByRole('button', { name: 'Send', exact: true }),
  ).toHaveCount(0);
  await stop.evaluate((button: HTMLButtonElement) => {
    button.click();
    button.click();
  });
  await expect(draft).toHaveValue('My draft spoken words');
  expect(questions).toEqual([]);
  await draft.fill('My draft spoken words revised');
  await send.click();
  await expect
    .poll(() => questions)
    .toEqual([
      [
        'My draft spoken words revised\n\n![learner-image](/api/learn/images/fixture-image.png)',
      ],
    ]);
  expect(uploads).toHaveLength(1);
  expect(await capture()).toEqual({ opens: 1, stops: 1 });
});

test('denied microphone permission keeps typing available', async ({
  page,
}) => {
  const { draft, mic, uploads, questions } = await openAsk(page, {
    microphone: 'denied',
  });
  await draft.fill('Preserve this');
  await mic.click();
  await expect(
    page.getByText('Microphone access was denied. You can still type.', {
      exact: true,
    }),
  ).toBeVisible();
  await expect(draft).toHaveValue('Preserve this');
  await draft.fill('I can still type');
  expect(uploads).toEqual([]);
  expect(questions).toEqual([]);
});

test('quota rejection keeps the draft and sends no question', async ({
  page,
}) => {
  const { draft, mic, stop, uploads, questions } = await openAsk(page, {
    transcribe: route =>
      route.fulfill({
        json: { code: 4024, message: 'SYNTHETIC_UNSAFE_DETAIL' },
      }),
  });
  const group = page.locator('[data-slot="input-group"]:has(textarea:enabled)');
  const single = await group.boundingBox();
  const original = 'Keep these words in my draft. '.repeat(10);
  await draft.fill(original);
  await draft.evaluate((field: HTMLTextAreaElement) =>
    field.setSelectionRange(5, 16, 'backward'),
  );
  const before = await group.boundingBox();
  expect(before!.height).toBeGreaterThan(single!.height);
  await mic.click();
  await expect(stop).toBeEnabled();
  expect(await group.boundingBox()).toEqual(single);
  await page.waitForTimeout(500);
  await stop.click();
  await expect(
    page.getByText(
      'The hourly dictation limit has been reached. Type instead or try again next hour.',
      { exact: true },
    ),
  ).toBeVisible();
  await expect(page.getByText('SYNTHETIC_UNSAFE_DETAIL')).toHaveCount(0);
  await expect(mic).toBeEnabled();
  await expect(draft).toHaveValue(original);
  expect(await group.boundingBox()).toEqual(before);
  expect(
    await draft.evaluate((field: HTMLTextAreaElement) => [
      field.selectionStart,
      field.selectionEnd,
      field.selectionDirection,
    ]),
  ).toEqual([5, 16, 'backward']);
  expect(uploads).toHaveLength(1);
  expect(questions).toEqual([]);
});

test('a site outage during capture preserves typing', async ({ page }) => {
  const { draft, mic, stop, uploads, questions, capture } = await openAsk(
    page,
    {
      transcribe: route =>
        route.fulfill({
          json: { code: 4026, message: 'SYNTHETIC_UNSAFE_DETAIL' },
        }),
    },
  );
  await draft.fill('My original question');
  await draft.evaluate((field: HTMLTextAreaElement) =>
    field.setSelectionRange(2, 7, 'backward'),
  );
  await mic.click();
  await expect(stop).toBeEnabled();
  await page.waitForTimeout(500);
  await stop.click();
  await expect(
    page.getByText('Dictation is currently unavailable. You can still type.', {
      exact: true,
    }),
  ).toBeVisible();
  await expect(page.getByText('SYNTHETIC_UNSAFE_DETAIL')).toHaveCount(0);
  await expect(mic).toHaveCount(0);
  await expect(draft).toHaveValue('My original question');
  expect(
    await draft.evaluate((field: HTMLTextAreaElement) => [
      field.selectionStart,
      field.selectionEnd,
      field.selectionDirection,
    ]),
  ).toEqual([2, 7, 'backward']);
  await draft.fill('Typing still works');
  expect(await capture()).toEqual({ opens: 1, stops: 1 });
  expect(uploads).toHaveLength(1);
  expect(questions).toEqual([]);
});

test('cancelling a pending transcription discards the late transcript', async ({
  page,
}) => {
  let resolveUpload!: () => void;
  const hold = new Promise<void>(resolve => {
    resolveUpload = resolve;
  });
  let respond!: Promise<void>;
  const { draft, mic, stop, uploads, questions } = await openAsk(page, {
    transcribe: route => {
      respond = hold
        .then(() =>
          route.fulfill({ json: { code: 0, data: { text: 'late text' } } }),
        )
        .catch(() => {});
      return respond;
    },
  });
  await draft.fill('Preserve this');
  await mic.click();
  await expect(stop).toBeEnabled();
  await page.waitForTimeout(500);
  await stop.click();
  await expect.poll(() => uploads.length).toBe(1);
  await page.getByRole('button', { name: 'Cancel dictation' }).press('Escape');
  await expect(draft).toHaveValue('Preserve this');
  await draft.fill('New draft');
  resolveUpload();
  await respond;
  await expect(draft).toHaveValue('New draft');
  expect(questions).toEqual([]);
});

test('silence never uploads or sends a previous draft', async ({ page }) => {
  const { draft, mic, stop, uploads, questions, capture } = await openAsk(
    page,
    { microphone: 'silence' },
  );
  await draft.fill('Preserve this');
  await mic.click();
  await expect(stop).toBeEnabled();
  await page.waitForTimeout(500);
  await stop.click();
  await expect(draft).toHaveValue('Preserve this');
  expect(uploads).toEqual([]);
  expect(questions).toEqual([]);
  expect(await capture()).toEqual({ opens: 1, stops: 1 });
});

test('an unconfigured site keeps typing available without asking for microphone access', async ({
  page,
}) => {
  const { draft, mic, capture } = await openAsk(page, {
    siteEnabled: false,
  });
  await expect(mic).toHaveCount(0);
  await draft.fill('Typing remains available');
  expect(await capture()).toEqual({ opens: 0, stops: 0 });
});

test('uses localized microphone controls and error copy', async ({ page }) => {
  const { draft, uploads } = await openAsk(page, {
    locale: 'zh-CN',
    microphone: 'denied',
  });
  await draft.fill('保留草稿');
  await page
    .getByRole('button', { name: '语音输入追问', exact: true })
    .press('Space');
  await expect(
    page.getByText('无法访问麦克风，你仍可输入文字。', { exact: true }),
  ).toBeVisible();
  await expect(draft).toHaveValue('保留草稿');
  expect(uploads).toEqual([]);
});

for (const [name, layout] of Object.entries(layouts)) {
  test.describe(`Ask on ${name}`, () => {
    test.use(layout);
    test('keeps dictation separate from the Live microphone through every transition', async ({
      page,
    }) => {
      const live = page.getByRole('button', {
        name: 'Turn on microphone',
        exact: true,
      });
      const composer = await checkDictationLayout(page, async transcribe => {
        const ask = await openAsk(page, { live: true, transcribe });
        await expect(live).toBeEnabled();
        return ask;
      });
      await composer.draft.fill('');
      await expect(live).toBeEnabled();
      expect(composer.liveSessions).toEqual([]);
      expect(composer.questions).toEqual([]);
      expect(composer.uploads).toHaveLength(1);
    });

    test('keeps a one-line dictation bar and restores the draft', async ({
      page,
    }) => {
      await checkDictationLayout(page, transcribe =>
        openAsk(page, { transcribe }),
      );
    });
  });
}
