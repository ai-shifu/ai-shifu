import { expect, test, type Page, type Route } from '@playwright/test';
import { checkDictationLayout, layouts } from './dictation-layout';

const courseId = 'fixture-course';
const lessonId = 'fixture-lesson';
const courseApi = `/api/learn/shifu/${courseId}`;
const record = {
  element_type: 'interaction',
  element_bid: 'fixture-interaction',
  generated_block_bid: 'fixture-block',
  content: '?[%{{fixture_answer}}...Write a sample answer]',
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
  follow_up_mode: 'disabled',
  children: [],
};

type Fixtures = {
  microphone?: 'speech' | 'silence' | 'denied';
  siteEnabled?: boolean;
  legacyLessonFlag?: boolean;
  locale?: string;
  history?: (typeof record & { user_input?: string })[];
  content?: string;
  expectField?: boolean;
  liveSession?: (route: Route) => Promise<void>;
  transcribe?: (route: Route) => Promise<void>;
  submit?: (route: Route) => Promise<void>;
};

async function openAnswer(
  page: Page,
  mode: 'read' | 'listen',
  options: Fixtures = {},
) {
  const uploads: Buffer[] = [];
  const answers: unknown[] = [];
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
      get dictation_enabled() {
        return options.siteEnabled ?? true;
      },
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
          children: [lesson],
        },
      ],
    },
    [`${courseApi}/records/${lessonId}`]: {
      elements: [
        ...(options.history ?? []),
        { ...record, content: options.content ?? record.content },
      ],
      get dictation_enabled() {
        return options.legacyLessonFlag;
      },
      follow_up_mode: options.liveSession ? 'live_voice' : 'disabled',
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
    if (
      pathname === `${courseApi}/live-follow-up/${lessonId}/session` &&
      request.method() === 'POST' &&
      options.liveSession
    ) {
      return options.liveSession(route);
    }
    if (
      pathname === '/api/learn/live-follow-up/owner' &&
      request.method() === 'POST' &&
      options.liveSession
    ) {
      return route.fulfill({
        json: {
          code: 0,
          data: {
            operation_status: 'missing',
            admission_revision: null,
            rotation_enabled: false,
          },
        },
      });
    }
    if (pathname === '/api/learn/images/fixture-image.png') {
      return route.fulfill({ contentType: image.mimeType, body: image.buffer });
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
      if (options.submit) return options.submit(route);
      const body = request.postDataJSON();
      if (body.input?.fixture_answer) answers.push(body.input);
      return route.fulfill({
        contentType: 'text/event-stream',
        body: 'data: {"type":"break"}\n\n',
      });
    }
    if (!(pathname in fixtures) || request.method() !== 'GET')
      return route.continue();
    return route.fulfill({ json: { code: 0, data: fixtures[pathname] } });
  });
  await page.goto(`/c/${courseId}?lessonid=${lessonId}&mode=${mode}`);
  await expect(page.getByTestId('course-chat-page')).toBeVisible();
  if (mode === 'listen') {
    await expect(page.locator('.listen-slide-root')).toBeVisible();
  } else {
    await expect(page.locator('.listen-slide-root')).toHaveCount(0);
  }
  const draft = page.getByPlaceholder('Write a sample answer');
  if (options.expectField !== false) await expect(draft).toBeEditable();
  return {
    uploads,
    answers,
    draft,
    mic: page.getByRole('button', { name: 'Dictate an answer', exact: true }),
    stop: page.getByRole('button', { name: 'Stop and edit' }),
    submit: page.getByRole('button', { name: 'Submit', exact: true }),
    capture: () => page.evaluate(() => Reflect.get(window, 'testSignals')),
  };
}

for (const mode of ['read', 'listen'] as const) {
  test(`a keyboard Stop edits the active answer in ${mode} with follow-ups disabled`, async ({
    page,
  }) => {
    const { draft, mic, stop, uploads, answers, capture } = await openAnswer(
      page,
      mode,
    );
    await draft.fill('Keep this wording');
    await draft.evaluate((field: HTMLTextAreaElement) =>
      field.setSelectionRange(5, 9),
    );
    await mic.press('Space', { timeout: 5000 });
    await expect(stop).toBeEnabled();
    await page.waitForTimeout(500);
    await stop.press('Enter');
    await expect(draft).toHaveValue('Keep spoken words wording');
    expect(
      await draft.evaluate((field: HTMLTextAreaElement) => [
        field.selectionStart,
        field.selectionEnd,
      ]),
    ).toEqual([17, 17]);
    expect(uploads).toHaveLength(1);
    expect(uploads[0].toString()).toMatch(
      /name="input_kind"\r\n\r\ninteraction/,
    );
    expect(uploads[0].toString()).toContain('fixture-interaction');
    expect(answers).toEqual([]);
    expect(await capture()).toEqual({ opens: 1, stops: 1 });
  });
}

for (const mode of ['read', 'listen'] as const) {
  test(`an unavailable model returns the ${mode} answer to typing until course reload`, async ({
    page,
  }) => {
    const { draft, uploads, answers, capture } = await openAnswer(page, mode, {
      locale: 'zh-CN',
      transcribe: route =>
        route.fulfill({
          json: { code: 4026, message: 'SYNTHETIC_UNSAFE_DETAIL' },
        }),
    });
    const mic = page.getByRole('button', { name: '语音输入回答' });
    const stop = page.getByRole('button', { name: '停止录音并编辑' });
    await draft.fill('Original answer');
    await draft.evaluate((field: HTMLTextAreaElement) =>
      field.setSelectionRange(2, 7, 'backward'),
    );
    await mic.click();
    await expect(stop).toBeEnabled();
    await page.waitForTimeout(500);
    await stop.click();
    await expect(
      page.getByText('语音输入暂时不可用。你仍可打字输入。', { exact: true }),
    ).toBeVisible();
    await expect(page.getByText('SYNTHETIC_UNSAFE_DETAIL')).toHaveCount(0);
    await expect(mic).toHaveCount(0);
    await expect(draft).toHaveValue('Original answer');
    expect(
      await draft.evaluate((field: HTMLTextAreaElement) => [
        field.selectionStart,
        field.selectionEnd,
        field.selectionDirection,
      ]),
    ).toEqual([2, 7, 'backward']);
    await draft.fill('Keep typing');
    expect(await capture()).toEqual({ opens: 1, stops: 1 });
    expect(uploads).toHaveLength(1);
    expect(answers).toEqual([]);
    await page.reload();
    await expect(mic).toBeEnabled();
  });
}

test('reloading a resumed lesson picks up site model changes without resetting history', async ({
  page,
}) => {
  const deployment = { siteEnabled: true };
  const { draft, mic } = await openAnswer(page, 'read', deployment);
  await expect(mic).toBeEnabled();
  deployment.siteEnabled = false;
  await page.reload();
  await expect(draft).toBeEditable();
  await expect(mic).toHaveCount(0);
  deployment.siteEnabled = true;
  await page.reload();
  await expect(mic).toBeEnabled();
});

const mixedPrompt =
  '?[%{{fixture_answer}} First option//first || Second option//second ...Write a sample answer]';
const image = {
  name: 'fixture.png',
  mimeType: 'image/png',
  buffer: Buffer.from(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jhTcAAAAASUVORK5CYII=',
    'base64',
  ),
};

for (const mode of ['read', 'listen'] as const) {
  test(`The regular submit button sends one edited ${mode} answer with its choice and attachment`, async ({
    page,
  }) => {
    const { draft, mic, stop, submit, uploads, answers } = await openAnswer(
      page,
      mode,
      { content: mixedPrompt },
    );
    await page.getByText('First option', { exact: true }).click();
    await draft.fill('My draft');
    await page.locator('input[type=file]').setInputFiles(image);
    await expect(
      page.getByRole('img', { name: 'Attached image 1' }),
    ).toBeVisible();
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
    expect(answers).toEqual([]);
    await draft.fill('My draft spoken words revised');
    await submit.click();
    await expect
      .poll(() => answers)
      .toEqual([
        {
          fixture_answer: [
            'first',
            'My draft spoken words revised\n\n![learner-image](/api/learn/images/fixture-image.png)',
          ],
        },
      ]);
    expect(uploads).toHaveLength(1);
  });
}

function heldTranscript() {
  let release!: () => void;
  const hold = new Promise<void>(resolve => {
    release = resolve;
  });
  let response: Promise<void> | undefined;
  return {
    transcribe(route: Route) {
      response = hold
        .then(() =>
          route.fulfill({ json: { code: 0, data: { text: 'discard me' } } }),
        )
        .catch(() => {});
      return response;
    },
    async respond() {
      release();
      await response;
    },
  };
}

test('cancelling during transcription keeps the cursor and ignores a late transcript', async ({
  page,
}) => {
  const held = heldTranscript();
  const { draft, mic, stop, uploads, answers } = await openAnswer(
    page,
    'read',
    {
      transcribe: held.transcribe,
    },
  );
  await draft.fill('Keep this');
  await draft.evaluate((field: HTMLTextAreaElement) =>
    field.setSelectionRange(1, 4),
  );
  await mic.click();
  await expect(stop).toBeEnabled();
  await page.waitForTimeout(500);
  await stop.click();
  await expect.poll(() => uploads.length).toBe(1);
  await page.getByRole('button', { name: 'Cancel dictation' }).press('Escape');
  await expect(mic).toBeFocused();
  await expect(draft).toHaveValue('Keep this');
  expect(
    await draft.evaluate((field: HTMLTextAreaElement) => [
      field.selectionStart,
      field.selectionEnd,
    ]),
  ).toEqual([1, 4]);
  await draft.fill('New draft');
  await held.respond();
  await expect(draft).toHaveValue('New draft');
  expect(answers).toEqual([]);
});

test('changing choices discards the pending edit and leaves the new option selected', async ({
  page,
}) => {
  const held = heldTranscript();
  const { draft, mic, stop, uploads, answers } = await openAnswer(
    page,
    'read',
    {
      content: mixedPrompt,
      transcribe: held.transcribe,
    },
  );
  await draft.fill('Keep my draft');
  await mic.click();
  await expect(stop).toBeEnabled();
  await page.waitForTimeout(500);
  await stop.click();
  await expect.poll(() => uploads.length).toBe(1);
  await page.getByText('Second option', { exact: true }).click();
  await expect(mic).toBeVisible();
  await expect(
    page.getByRole('checkbox', { name: 'Second option' }),
  ).toBeChecked();
  await held.respond();
  await expect(draft).toHaveValue('Keep my draft');
  expect(answers).toEqual([]);
});

test('switching to Read replaces the input and discards a pending Listen result', async ({
  page,
}) => {
  const held = heldTranscript();
  const { draft, mic, stop, uploads, answers } = await openAnswer(
    page,
    'listen',
    {
      transcribe: held.transcribe,
    },
  );
  await mic.click();
  await expect(stop).toBeEnabled();
  await page.waitForTimeout(500);
  await stop.click();
  await expect.poll(() => uploads.length).toBe(1);
  await page.getByRole('radio', { name: 'Read', exact: true }).click();
  await expect(page.locator('.listen-slide-root')).toHaveCount(0);
  await draft.fill('Read answer draft');
  await held.respond();
  await expect(draft).toHaveValue('Read answer draft');
  expect(answers).toEqual([]);
});

test('Listen keeps typing after localized permission denial', async ({
  page,
}) => {
  const { draft, uploads, answers } = await openAnswer(page, 'listen', {
    locale: 'zh-CN',
    microphone: 'denied',
  });
  await draft.fill('保留草稿');
  await page
    .getByRole('button', { name: '语音输入回答', exact: true })
    .press('Space');
  await expect(
    page.getByText('无法访问麦克风，你仍可输入文字。', { exact: true }),
  ).toBeVisible();
  await expect(draft).toHaveValue('保留草稿');
  expect(uploads).toEqual([]);
  expect(answers).toEqual([]);
});

test('an empty transcript restores the multiline answer and its attachment', async ({
  page,
}) => {
  const { draft, mic, stop, uploads, answers } = await openAnswer(
    page,
    'read',
    {
      content: mixedPrompt,
      transcribe: route =>
        route.fulfill({ json: { code: 0, data: { text: '  ' } } }),
    },
  );
  const group = page.locator('[data-slot="input-group"]:has(textarea:enabled)');
  const preview = page.getByRole('img', { name: 'Attached image 1' });
  await page.getByText('First option', { exact: true }).click();
  await page.locator('input[type=file]').setInputFiles(image);
  await expect(preview).toBeVisible();
  await draft.fill('First line');
  const oneLine = await group.boundingBox();
  const original = 'First line\nSecond line';
  await draft.fill(original);
  const before = await group.boundingBox();
  expect(before!.height).toBeGreaterThan(oneLine!.height);
  await mic.click();
  await expect(stop).toBeEnabled();
  expect(await group.boundingBox()).toEqual(oneLine);
  await expect(preview).toBeVisible();
  await page.waitForTimeout(500);
  await stop.click();
  await expect(mic).toBeVisible();
  await expect(draft).toHaveValue(original);
  await expect(preview).toBeVisible();
  await expect(
    page.getByRole('checkbox', { name: 'First option' }),
  ).toBeChecked();
  expect(await group.boundingBox()).toEqual(before);
  expect(uploads).toHaveLength(1);
  expect(answers).toEqual([]);
});

test('silent recording leaves the existing answer untouched', async ({
  page,
}) => {
  const { draft, mic, stop, uploads, answers, capture } = await openAnswer(
    page,
    'read',
    {
      microphone: 'silence',
    },
  );
  await draft.fill('Keep my draft');
  await mic.click();
  await expect(stop).toBeEnabled();
  await page.waitForTimeout(500);
  await stop.click();
  await expect(mic).toBeVisible();
  await expect(draft).toHaveValue('Keep my draft');
  expect(uploads).toEqual([]);
  expect(answers).toEqual([]);
  expect(await capture()).toEqual({ opens: 1, stops: 1 });
});

test('a stale course opt-out cannot disable the site model for an editable answer', async ({
  page,
}) => {
  const { draft, mic } = await openAnswer(page, 'read', {
    siteEnabled: true,
    legacyLessonFlag: false,
  });
  await draft.fill('I can type');
  await expect(mic).toBeEnabled();
});

for (const siteEnabled of [false, true]) {
  test(`a new attempt uses site availability (${siteEnabled})`, async ({
    page,
  }) => {
    const { draft, mic } = await openAnswer(page, 'listen', {
      siteEnabled,
      legacyLessonFlag: undefined,
    });
    await draft.fill('I can type');
    await expect(mic).toHaveCount(siteEnabled ? 1 : 0);
  });
}

test('answered, inactive and older questions do not offer dictation', async ({
  page,
}) => {
  const { mic } = await openAnswer(page, 'read', {
    history: [
      {
        ...record,
        element_bid: 'older-open-interaction',
        generated_block_bid: 'older-open-block',
        content: '?[%{{older_open}}...Earlier empty answer]',
      },
      {
        ...record,
        element_bid: 'previous-interaction',
        content: '?[%{{previous}}...Previous answer]',
        user_input: 'Already submitted',
      },
      {
        ...record,
        element_bid: 'inactive-interaction',
        is_dictation_anchor: false,
        content: '?[%{{inactive}}...Inactive answer]',
      },
    ],
  });
  await expect(page.getByPlaceholder('Previous answer')).toHaveValue(
    'Already submitted',
  );
  await expect(mic).toHaveCount(1);
});

test('a choice-only prompt has no dictation action', async ({ page }) => {
  const { mic } = await openAnswer(page, 'read', {
    content:
      '?[%{{fixture_answer}} First option//first | Second option//second]',
    expectField: false,
  });
  await expect(
    page.getByRole('button', { name: 'First option' }),
  ).toBeVisible();
  await expect(mic).toHaveCount(0);
});

test('the answer microphone yields to a pending Live voice session', async ({
  page,
}) => {
  let resume!: () => void;
  const waiting = new Promise<void>(resolve => {
    resume = resolve;
  });
  let starts = 0;
  const { mic, draft, uploads } = await openAnswer(page, 'read', {
    history: [
      {
        ...record,
        element_bid: 'teaching',
        generated_block_bid: 'teaching-block',
        element_type: 'text',
        content: 'Earlier teaching',
      },
    ],
    liveSession: async route => {
      starts++;
      await waiting;
      await route
        .fulfill({
          json: { code: 4018, message: 'Synthetic capacity rejection' },
        })
        .catch(() => {});
    },
  });
  await draft.fill('Answer draft');
  await expect(mic).toBeVisible();
  const start = page.getByRole('button', { name: 'Turn on microphone' });
  if (!(await start.isVisible())) {
    await page
      .getByRole('button', { name: 'Ask', exact: true })
      .first()
      .click();
  }
  await start.click({ timeout: 5000 });
  await expect.poll(() => starts).toBe(1);
  await expect(mic).toHaveCount(0);
  await expect(draft).toHaveValue('Answer draft');
  resume();
  await expect(mic).toBeVisible();
  expect(uploads).toEqual([]);
});

test.describe('Submitting answers on a phone', () => {
  test.use(layouts.phone);

  test('keeps a new selection when a transcript arrives late', async ({
    page,
  }) => {
    const held = heldTranscript();
    const { draft, mic, stop, uploads, answers } = await openAnswer(
      page,
      'read',
      {
        transcribe: held.transcribe,
      },
    );
    await draft.fill('Keep my answer');
    await draft.evaluate((field: HTMLTextAreaElement) =>
      field.setSelectionRange(0, 4),
    );
    await mic.tap();
    await expect(stop).toBeEnabled();
    await page.waitForTimeout(500);
    await stop.tap();
    await expect.poll(() => uploads.length).toBe(1);
    await draft.evaluate((field: HTMLTextAreaElement) =>
      field.setSelectionRange(8, 14),
    );
    await held.respond();
    await expect(mic).toBeVisible();
    await expect(draft).toHaveValue('Keep my answer');
    expect(
      await draft.evaluate((field: HTMLTextAreaElement) => [
        field.selectionStart,
        field.selectionEnd,
      ]),
    ).toEqual([8, 14]);
    expect(answers).toEqual([]);
  });

  test('dictates and submits siblings one at a time across a reload', async ({
    page,
  }) => {
    const history = ['first', 'second'].map(key => ({
      ...record,
      element_bid: `${key}-interaction`,
      content: `?[%{{${key}_answer}}...${key} answer]`,
      user_input: '',
    }));
    const requests: Record<string, unknown>[] = [];
    const { draft, mic, stop, uploads } = await openAnswer(page, 'read', {
      history,
      submit: route => {
        const body = route.request().postDataJSON();
        requests.push(body);
        const saved = history.find(
          q => q.element_bid === body.answer_element_bid,
        );
        if (saved) {
          const [inputText] = Object.values<string[]>(body.input)[0];
          saved.user_input = JSON.stringify({ inputText, selectedValues: [] });
        }
        return route.fulfill({
          contentType: 'text/event-stream',
          body: 'data: {"type":"done","content":"","is_terminal":true}\n\n',
        });
      },
    });
    const first = page.getByPlaceholder('first answer');
    const second = page.getByPlaceholder('second answer');
    await expect(mic).toHaveCount(3);
    await first.fill('Typed');
    for (const [index, { key, field, text }] of [
      { key: 'second', field: second, text: 'spoken words' },
      { key: 'first', field: first, text: 'Typed spoken words' },
      { key: 'fixture', field: draft, text: 'spoken words' },
    ].entries()) {
      const group = page.getByRole('group').filter({ has: field });
      await group.locator(mic).tap();
      await expect(stop).toBeEnabled();
      await page.waitForTimeout(500);
      await stop.tap();
      await expect(field).toHaveValue(text);
      const bid = `${key}-interaction`;
      expect(uploads[index].toString()).toContain(
        `name="anchor_element_bid"\r\n\r\n${bid}\r\n`,
      );
      const edited = `${text} for ${key}`;
      await field.fill(edited);
      expect(requests).toHaveLength(index);
      await group.getByRole('button', { name: 'Send', exact: true }).tap();
      await expect(group.locator(mic)).toHaveCount(0);
      await expect(mic).toHaveCount(2 - index);
      expect(requests).toHaveLength(index + 1);
      expect(requests[index].answer_element_bid).toBe(bid);
      expect(requests[index].input_type).toBe('normal');
      expect(requests[index].input).toEqual({ [`${key}_answer`]: [edited] });
      await expect(field).toHaveValue(edited);
      if (index === 0) await expect(first).toHaveValue('Typed');
      if (index === 1) {
        await page.reload();
        await expect(first).toHaveValue('Typed spoken words for first');
        await expect(second).toHaveValue('spoken words for second');
        await expect(mic).toHaveCount(1);
      }
    }
    expect(uploads).toHaveLength(3);
  });
});

for (const [name, layout] of Object.entries(layouts)) {
  test.describe(`Answers on ${name}`, () => {
    test.use(layout);
    test('dictates each pending answer in the current teaching block independently', async ({
      page,
    }) => {
      const { draft, mic, stop, uploads, answers } = await openAnswer(
        page,
        'read',
        {
          history: [
            {
              ...record,
              element_bid: 'first-interaction',
              content: '?[%{{first_answer}}...First answer]',
            },
          ],
        },
      );
      const first = page.getByPlaceholder('First answer');
      await expect(first).toBeEditable();
      await draft.fill('Second draft');
      await expect(mic).toHaveCount(2);

      await mic.first().click();
      await expect(stop).toBeEnabled();
      await page.waitForTimeout(500);
      await stop.click();
      await expect(first).toHaveValue('spoken words');
      await expect(draft).toHaveValue('Second draft');

      await mic.last().click();
      await expect(stop).toBeEnabled();
      await page.waitForTimeout(500);
      await stop.click();
      await expect(draft).toHaveValue('Second draft spoken words');
      await expect(first).toHaveValue('spoken words');
      expect(uploads).toHaveLength(2);
      expect(uploads[0].toString()).toContain(
        'name="anchor_element_bid"\r\n\r\nfirst-interaction\r\n',
      );
      expect(uploads[1].toString()).toContain(
        `name="anchor_element_bid"\r\n\r\n${record.element_bid}\r\n`,
      );
      expect(answers).toEqual([]);
    });

    for (const mode of ['read', 'listen'] as const) {
      test(`keeps a one-line dictation bar and restores the ${mode} draft`, async ({
        page,
      }) => {
        await checkDictationLayout(page, transcribe =>
          openAnswer(page, mode, { transcribe }),
        );
      });
    }
  });
}
