import {
  devices,
  expect,
  test,
  type Page,
  type Request,
} from '@playwright/test';

const course = 'sibling-course';
const lesson = 'sibling-lesson';
const api = `/api/learn/shifu/${course}`;
const run = `${api}/run/${lesson}`;
const questions = [
  { key: 'place', hint: 'Which place?', value: 'Library' },
  { key: 'day', hint: 'Which day?', value: 'Monday' },
  { key: 'time', hint: 'What time?', value: 'Noon' },
];

const elements = questions.map(({ key, hint }, index) => ({
  element_bid: `question-${key}`,
  generated_block_bid: 'planning-turn',
  element_index: index,
  sequence_number: index + 1,
  element_type: 'interaction',
  content: `?[{{${key}}} ...${hint}]`,
  is_renderable: true,
  is_marker: false,
  is_speakable: false,
  is_new: true,
  is_final: true,
}));

const next = {
  ...elements[0],
  element_bid: 'plan-confirmation',
  generated_block_bid: 'next-turn',
  element_type: 'text',
  sequence_number: 4,
  content: 'Your meeting is scheduled.',
};

async function openLesson(
  page: Page,
  streamQuestions: boolean,
  interrupt?: 'before-save' | 'after-save' | 'after-final' | 'mid-text',
) {
  await page.addInitScript(() => {
    localStorage.setItem('preferred_language', 'en-US');
    localStorage.setItem('token', JSON.stringify('learner-fixture'));
    localStorage.setItem('token_faked', '0');
  });
  const item = {
    status: 'in_progress',
    type: 'trial',
    is_paid: true,
    follow_up_mode: 'disabled',
  };
  const lessonItem = {
    ...item,
    bid: lesson,
    title: 'Plan',
    position: '1.1',
    children: [],
  };
  const completion = {
    outline_bid: lesson,
    title: lessonItem.title,
    status: 'completed',
    has_children: false,
  };
  const fixtures = {
    '/api/runtime-config': { loginMethodsEnabled: ['phone'] },
    '/api/user/info': {
      user_id: 'learner',
      language: 'en-US',
      email: 'learner@example.com',
    },
    [api]: {
      bid: course,
      title: 'Scheduling',
      keywords: [],
      description: 'Make a plan',
      price: '0.00',
      tts_enabled: false,
    },
    [`${api}/outline-item-tree`]: {
      outline_items: [
        {
          ...item,
          bid: 'chapter',
          title: 'Meetings',
          position: '1',
          children: [lessonItem],
        },
      ],
    },
    [run]: { is_running: false, running_time: 0 },
  };
  let started = !streamQuestions;
  const answers = new Map<string, string>();
  const requests: Record<string, unknown>[] = [];
  await page.route('**/api/**', async route => {
    const request = route.request();
    const { pathname } = new URL(request.url());
    if (pathname === '/api/i18n') return route.continue();
    if (pathname === '/api/config')
      return route.fulfill({ json: { apiBaseUrl: '' } });
    const respond = (data: unknown) =>
      route.fulfill({ json: { code: 0, data } });
    if (pathname === `${api}/records/${lesson}`) {
      return respond({
        follow_up_mode: 'disabled',
        outline_progress_updates:
          answers.size === questions.length ? [completion] : [],
        elements: started
          ? [
              ...elements.map(element => ({
                ...element,
                payload: { user_input: answers.get(element.element_bid) ?? '' },
              })),
              ...(answers.size === questions.length ? [next] : []),
            ]
          : [],
      });
    }
    if (pathname === run && request.method() === 'PUT') {
      const body = request.postDataJSON();
      const initialRun = !started;
      const index = elements.findIndex(
        e => e.element_bid === body.answer_element_bid,
      );
      if (index >= 0) {
        const interruption = interrupt;
        if (interruption !== 'after-final' && interruption !== 'mid-text')
          interrupt = undefined;
        if (interruption === 'before-save') return route.abort('failed');
        const inputText = body.input[questions[index].key]?.[0];
        answers.set(
          body.answer_element_bid,
          JSON.stringify({ inputText, selectedValues: [], buttonText: '' }),
        );
        if (interruption === 'mid-text' && answers.size === questions.length) {
          const content = { ...next, is_final: false, content: 'Your meeting' };
          return route.fulfill({
            contentType: 'text/event-stream',
            body: `data: ${JSON.stringify({ type: 'element', content })}\n\n`,
          });
        }
        if (
          interruption === 'after-save' ||
          (interruption === 'after-final' && answers.size === questions.length)
        ) {
          return route.abort('failed');
        }
      }
      // The server waits silently for siblings. Only the last answer advances.
      const events: object[] = [];
      if (initialRun) {
        events.push(...elements.map(content => ({ type: 'element', content })));
        started = true;
      } else if (index >= 0 && answers.size === questions.length) {
        lessonItem.status = 'completed';
        events.push(
          { type: 'element', content: { ...next, is_final: false } },
          { type: 'outline_item_update', content: completion },
          { type: 'element', content: next },
        );
      }
      events.push({ type: 'done', content: '', is_terminal: true });
      await route.fulfill({
        contentType: 'text/event-stream',
        body: events
          .map(event => `data: ${JSON.stringify(event)}\n\n`)
          .join(''),
      });
      if (!initialRun) requests.push(body);
      return;
    }
    return respond(fixtures[pathname] ?? {});
  });
  await page.goto(`/c/${course}?lessonid=${lesson}&mode=read`);
  return requests;
}

async function fillDrafts(page: Page) {
  const fields = questions.map(q => page.getByPlaceholder(q.hint));
  const send = (index: number) =>
    page
      .getByRole('group')
      .filter({ has: fields[index] })
      .getByRole('button', { name: 'Send', exact: true })
      .click();
  for (const [i, field] of fields.entries()) {
    await field.fill(questions[i].value);
  }
  return { fields, send };
}

for (const interruption of ['before-save', 'after-save'] as const) {
  test(`retries an interrupted sibling only if history lacks the answer (${interruption})`, async ({
    page,
  }) => {
    const requests = await openLesson(page, false, interruption);
    const { fields, send } = await fillDrafts(page);
    const failure = page.waitForEvent(
      'requestfailed',
      req => req.method() === 'PUT' && new URL(req.url()).pathname === run,
    );
    await send(1);
    expect((await failure).postDataJSON().answer_element_bid).toBe(
      elements[1].element_bid,
    );
    await expect(fields[1]).toBeEditable();
    await expect(fields[1]).toHaveValue(questions[1].value);

    await send(0);
    await expect.poll(() => requests.length).toBe(1);
    await expect(fields[1]).toHaveValue(questions[1].value);
    await send(1);
    const retry = interruption === 'before-save';
    if (retry) await expect.poll(() => requests.length).toBe(2);
    await send(2);
    const order = retry ? [0, 1, 2] : [0, 2];
    await expect
      .poll(() => requests.length)
      .toBeGreaterThanOrEqual(order.length);
    expect(requests).toMatchObject(
      order.map(i => ({
        answer_element_bid: elements[i].element_bid,
        input: { [questions[i].key]: [questions[i].value] },
      })),
    );
    await expect(page.getByText(next.content)).toBeVisible();
  });
}

for (const interruption of ['after-final', 'mid-text'] as const) {
  test(`restores the complete saved next turn (${interruption})`, async ({
    page,
  }) => {
    const requests = await openLesson(page, false, interruption);
    const { send } = await fillDrafts(page);
    for (const index of [0, 1, 2]) {
      await expect.poll(() => requests.length).toBe(index);
      await send(index);
    }
    await expect(page.getByText(next.content)).toBeVisible();
    expect(requests).toHaveLength(2);
  });
}

test('keeps the first answer in flight and lets the learner retry a sibling draft', async ({
  page,
}) => {
  const requests = await openLesson(page, false);
  const { fields, send } = await fillDrafts(page);

  // Delay the first SSE event while the run status still reports idle.
  const first = Promise.withResolvers<void>();
  const attempts: Request[] = [];
  await page.route(
    url => url.pathname === run,
    async route => {
      if (route.request().method() === 'PUT') {
        attempts.push(route.request());
        if (attempts.length === 1) await first.promise;
      }
      await route.fallback();
    },
  );
  try {
    await send(0);
    await expect.poll(() => attempts.length).toBe(1);
    await send(1);
    const notice = page.getByRole('region').getByRole('status');
    await expect
      .poll(async () => attempts.length > 1 || (await notice.isVisible()))
      .toBe(true);
    expect(attempts).toHaveLength(1);
    await expect(fields[1]).toHaveValue(questions[1].value);
  } finally {
    first.resolve();
  }

  expect(await (await attempts[0].response())?.finished()).toBeNull();
  for (const i of [1, 2]) {
    await expect.poll(() => requests.length).toBe(i);
    await expect(fields[i]).toHaveValue(questions[i].value);
    await send(i);
  }
  await expect(page.getByText(next.content)).toBeVisible();
  expect(requests.map(body => body.answer_element_bid)).toEqual(
    elements.map(element => element.element_bid),
  );
});

for (const { name, device, order } of [
  { name: 'desktop', device: devices['Desktop Chrome'], order: [1, 2, 0] },
  { name: 'mobile', device: devices['Pixel 5'], order: [2, 0, 1] },
]) {
  test.describe(name, () => {
    const { viewport, userAgent, hasTouch, isMobile } = device;
    test.use({ viewport, userAgent, hasTouch, isMobile });
    test('answers sibling questions out of order without rewinding the lesson', async ({
      page,
    }) => {
      const requests = await openLesson(page, isMobile);
      const fields = questions.map(q => page.getByPlaceholder(q.hint));
      const checkAnswers = async () => {
        for (const [i, field] of fields.entries()) {
          await expect(field).toHaveCount(1);
          await expect(field).toHaveValue(questions[i].value);
        }
      };
      for (const [i, field] of fields.entries()) {
        await field.fill(questions[i].value);
      }
      for (const [count, index] of order.entries()) {
        const question = questions[index];
        if (isMobile) {
          await page
            .getByRole('group')
            .filter({ has: fields[index] })
            .getByRole('button', { name: 'Send', exact: true })
            .tap();
        } else {
          await fields[index].press('Enter');
        }
        await expect(page.getByRole('dialog')).toHaveCount(0);
        await expect.poll(() => requests.length).toBe(count + 1);
        expect(requests[count]).toMatchObject({
          answer_element_bid: elements[index].element_bid,
          input_type: 'normal',
        });
        expect(requests[count].input).toEqual({
          [question.key]: [question.value],
        });
        expect(
          Object.keys(requests[count]).filter(key => key.startsWith('reload_')),
        ).toEqual([]);
        await checkAnswers();
        await expect(page.getByText(next.content)).toHaveCount(
          count === questions.length - 1 ? 1 : 0,
        );

        // Reopen a partially answered turn. Only submitted answers are durable.
        if (!isMobile && count === 1) {
          await page.reload();
          const pending = order[2];
          await fields[pending].fill(questions[pending].value);
          await checkAnswers();
        }
      }
      expect(requests).toHaveLength(questions.length);
      await page.reload();
      await expect(page.getByText(next.content)).toBeVisible();
      await checkAnswers();

      // History ending in prose can resume with an empty run, never an answer.
      for (const resume of requests.slice(questions.length)) {
        expect(resume.input).toEqual({ input: [''] });
        expect(resume).not.toHaveProperty('answer_element_bid');
        expect(
          Object.keys(resume).filter(key => key.startsWith('reload_')),
        ).toEqual([]);
      }
    });
  });
}
