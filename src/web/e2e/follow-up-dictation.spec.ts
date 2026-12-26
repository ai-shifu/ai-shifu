import { expect, test, type Page, type Route } from '@playwright/test';
import { checkDictationLayout, layouts } from './dictation-layout';
import { expectOpusUpload, startOpusRecording } from './dictation-opus';

const courseId = 'fixture-course';
const lessonId = 'fixture-lesson';
const courseApi = `/api/learn/shifu/${courseId}`;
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
const lesson = {
  bid: lessonId,
  title: 'Sample lesson',
  status: 'in_progress',
  is_paid: false,
  type: 'trial',
  children: [],
};

type Fixtures = {
  live?: boolean;
  microphone?: 'speech' | 'silence' | 'denied';
  courseEnabled?: boolean;
  opus?: boolean;
  lessonEnabled?: boolean;
  locale?: string;
  transcribe?: (route: Route) => Promise<void>;
};

async function openAsk(page: Page, options: Fixtures = {}) {
  const mode = options.live ? 'live_voice' : 'text';
  const liveSessions: string[] = [];
  const uploads: Buffer[] = [];
  const questions: string[][] = [];
  await page.addInitScript(
    ({ microphone, locale }) => {
      localStorage.setItem('preferred_language', locale);
      localStorage.setItem(
        'token',
        JSON.stringify('synthetic-learner-session'),
      );
      localStorage.setItem('token_faked', '0');
      const testSignals = { opens: 0, stops: 0 };
      Object.assign(window, { testSignals });
      Object.defineProperty(navigator.mediaDevices, 'getUserMedia', {
        value: async () => {
          testSignals.opens++;
          await Reflect.get(window, 'waitForMicrophone')?.();
          if (microphone === 'denied') {
            throw new DOMException('Permission was denied', 'NotAllowedError');
          }
          const context = new AudioContext();
          const output = context.createMediaStreamDestination();
          const tone = context.createOscillator();
          const volume = context.createGain();
          volume.gain.value = microphone === 'silence' ? 0 : 0.2;
          tone.connect(volume).connect(output);
          tone.start();
          await context.resume();
          const [track] = output.stream.getAudioTracks();
          const stop = track.stop.bind(track);
          track.stop = () => {
            if (track.readyState === 'ended') return;
            testSignals.stops++;
            stop();
            void context.close();
          };
          return output.stream;
        },
      });
    },
    {
      microphone: options.microphone ?? 'speech',
      locale: options.locale ?? 'en-US',
    },
  );
  const fixtures: Record<string, unknown> = {
    '/api/runtime-config': {},
    '/api/learn/live-follow-up/readiness': { status: 'ready' },
    '/api/user/info': {
      user_id: 'fixture-learner',
      nickname: 'Fixture Learner',
      language: options.locale ?? 'en-US',
      has_password: true,
    },
    '/api/user/profile-onboarding': {
      enabled: false,
      should_show: false,
      presentation: 'hidden',
      guided_available: false,
      handled: true,
      has_learner_profile: false,
      learner_profile: '',
      learner_profile_updated_at: null,
      max_length: 200,
    },
    [courseApi]: {
      bid: courseId,
      title: 'Synthetic lesson',
      description: 'Disposable course fixture',
      price: 0,
      tts_enabled: true,
      dictation_enabled: options.courseEnabled ?? true,
      dictation_opus: options.opus,
      default_listen_mode_enabled: false,
      is_owner: false,
    },
    [`${courseApi}/outline-item-tree`]: {
      outline_items: [
        {
          bid: 'fixture-chapter',
          title: 'Sample chapter',
          status: 'in_progress',
          type: 'chapter',
          is_paid: false,
          children: [{ ...lesson, follow_up_mode: mode }],
        },
      ],
    },
    [`${courseApi}/records/${lessonId}`]: {
      elements: [record],
      dictation_enabled:
        'lessonEnabled' in options ? options.lessonEnabled : true,
      follow_up_mode: mode,
    },
    [`${courseApi}/records/${lessonId}/reset-status`]: { can_reset: false },
    [`${courseApi}/run/${lessonId}`]: { is_running: false, running_time: 0 },
  };

  await page.route('**/api/**', async route => {
    const request = route.request();
    const { pathname } = new URL(request.url());
    if (pathname === '/api/i18n') return route.continue();
    if (pathname === '/api/config') {
      return route.fulfill({ json: { apiBaseUrl: '' } });
    }
    if (
      pathname === `${courseApi}/follow-up/${lessonId}/transcription` &&
      request.method() === 'POST'
    ) {
      uploads.push(request.postDataBuffer()!);
      if (options.transcribe) return options.transcribe(route);
      return route.fulfill({
        json: { code: 0, data: { text: 'spoken words' } },
      });
    }
    if (pathname === `${courseApi}/live-follow-up/${lessonId}/session`) {
      liveSessions.push(request.method());
      return route.abort();
    }
    if (pathname === '/api/learn/images' && request.method() === 'POST') {
      return route.fulfill({
        json: { code: 0, data: '/api/learn/images/fixture-image.png' },
      });
    }
    if (
      pathname === `${courseApi}/run/${lessonId}` &&
      request.method() === 'PUT'
    ) {
      const body = request.postDataJSON();
      if (body.input_type === 'ask') questions.push(body.input.input);
      return route.fulfill({
        contentType: 'text/event-stream',
        body: 'data: {"type":"break"}\n\n',
      });
    }
    if (!(pathname in fixtures) || request.method() !== 'GET')
      return route.continue();
    return route.fulfill({ json: { code: 0, data: fixtures[pathname] } });
  });
  await page.goto(`/c/${courseId}?lessonid=${lessonId}&mode=read`);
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
    uploads,
    liveSessions,
    questions,
    draft,
    mic: page.getByRole('button', { name: 'Dictate a question', exact: true }),
    stop: page.getByRole('button', { name: 'Stop and edit' }),
    send: page.getByRole('button', { name: 'Send', exact: true }),
    capture: () => page.evaluate(() => Reflect.get(window, 'testSignals')),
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

test('Send submits combined text once after repeated activation', async ({
  page,
}) => {
  const { draft, mic, stop, send, uploads, questions, capture } =
    await openAsk(page);
  await draft.fill('My draft');
  await page.locator('input[type=file]').setInputFiles({
    name: 'fixture.png',
    mimeType: 'image/png',
    buffer: Buffer.from(
      'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jhTcAAAAASUVORK5CYII=',
      'base64',
    ),
  });
  await expect(mic).toBeEnabled();
  await mic.evaluate((button: HTMLButtonElement) => {
    button.click();
    button.click();
  });
  await expect(stop).toBeEnabled();
  await page.waitForTimeout(500);
  await send.evaluate((button: HTMLButtonElement) => {
    button.click();
    button.click();
  });
  await expect
    .poll(() => questions)
    .toEqual([
      [
        'My draft spoken words\n\n![learner-image](/api/learn/images/fixture-image.png)',
      ],
    ]);
  expect(uploads).toHaveLength(1);
  expect(await capture()).toEqual({ opens: 1, stops: 1 });
});

test('a compatible course receives one compact recording when sending a question', async ({
  page,
}) => {
  const { draft, mic, stop, send, uploads, questions, capture } = await openAsk(
    page,
    { opus: true },
  );
  await draft.fill('My question');
  await startOpusRecording(page, mic, stop);
  expect(uploads).toHaveLength(0);
  await send.click();
  await expect.poll(() => questions).toEqual([['My question spoken words']]);
  expectOpusUpload(uploads);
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
  const { draft, mic, stop, send, uploads, questions } = await openAsk(page, {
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
  await send.click();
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

test('a publication disabling dictation during capture rejects Send and preserves typing', async ({
  page,
}) => {
  const { draft, mic, stop, send, uploads, questions, capture } = await openAsk(
    page,
    {
      transcribe: route =>
        route.fulfill({
          json: { code: 4025, message: 'SYNTHETIC_UNSAFE_DETAIL' },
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
  await send.click();
  await expect(
    page.getByText(
      'Dictation has been disabled for this course. You can still type.',
      { exact: true },
    ),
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

test('cancelling a pending Send discards the late transcript', async ({
  page,
}) => {
  let resolveUpload!: () => void;
  const hold = new Promise<void>(resolve => {
    resolveUpload = resolve;
  });
  let respond!: Promise<void>;
  const { draft, mic, stop, send, uploads, questions } = await openAsk(page, {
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
  await send.click();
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
  const { draft, mic, stop, send, uploads, questions, capture } = await openAsk(
    page,
    { microphone: 'silence' },
  );
  await draft.fill('Preserve this');
  await mic.click();
  await expect(stop).toBeEnabled();
  await page.waitForTimeout(500);
  await send.click();
  await expect(draft).toHaveValue('Preserve this');
  expect(uploads).toEqual([]);
  expect(questions).toEqual([]);
  expect(await capture()).toEqual({ opens: 1, stops: 1 });
});

test('a stale lesson cannot enable the microphone on a disabled course', async ({
  page,
}) => {
  const { draft, mic, capture } = await openAsk(page, {
    courseEnabled: false,
    lessonEnabled: true,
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
