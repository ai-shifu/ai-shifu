import { expect, test, type Page } from '@playwright/test';

const teaching = [
  'Pick one moment where learners hear an explanation but have little chance to try it.',
  'Use a concrete classroom example and give learners enough information to make a decision.',
  'Offer a short retry with a different example so learners can practice on their own.',
  'Ask learners to explain what they would do next and why before moving ahead.',
];

const slide = (title: string) =>
  `<div style="padding: 24px; background: #eff6ff">
    <h2>${title}</h2>
    <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 16px">
      ${teaching.map((paragraph, index) => `<div style="padding: 16px"><h3>Step ${index + 1}</h3><p>${paragraph}</p></div>`).join('')}
    </div>
  </div>`;

const lessonElement = (id: string, type: string, content: string) => ({
  type: 'element',
  content: {
    element_bid: id,
    generated_block_bid: `${id}-turn`,
    element_type: type,
    content,
    is_final: true,
  },
});

test.use({ viewport: { width: 1512, height: 980 } });

async function openGuideCourse(page: Page) {
  await page.goto('/admin');
  await page
    .locator('[data-onboarding-id^="guide-course-card-"]')
    .getByRole('link')
    .click();
}

test('reopening Learning Simulation keeps the same teaching in view', async ({
  page,
}) => {
  await openGuideCourse(page);
  await expectTeachingPositionPreserved(page);
});

test('reopening Learning Simulation keeps the same teaching in view with a Chinese profile', async ({
  page,
}) => {
  await page.route('**/api/user/info', async route => {
    const response = await route.fetch();
    const profile = await response.json();
    await route.fulfill({
      response,
      json: { ...profile, data: { ...profile.data, language: 'zh-CN' } },
    });
  });
  await openGuideCourse(page);
  await expect(page.locator('html')).toHaveAttribute('lang', 'zh-CN');
  await expectTeachingPositionPreserved(page);
});

async function expectTeachingPositionPreserved(page: Page) {
  const readingHeading = 'What to look for in the answers';
  const slides = ['A teaching sequence', 'A practice task', 'Useful feedback'];
  const run = [
    { type: 'preview_engine', content: '2.0' },
    lessonElement('intro', 'text', teaching.join('\n\n')),
    lessonElement('slide-1', 'html', slide(slides[0])),
    lessonElement('practice', 'text', teaching.join('\n\n')),
    lessonElement('slide-2', 'html', slide(slides[1])),
    lessonElement(
      'reflection',
      'text',
      `### ${readingHeading}\n\n${teaching.join('\n\n')}`,
    ),
    lessonElement('slide-3', 'html', slide(slides[2])),
    lessonElement('question', 'interaction', '?[{{answer}} ...Your answer]'),
    { type: 'done', is_terminal: true },
  ];
  await page.route(/\/api\/learn\/shifu\/[^/]+\/preview\/[^/]+$/, route =>
    route.fulfill({
      contentType: 'text/event-stream',
      body: run.map(event => `data: ${JSON.stringify(event)}\n\n`).join(''),
    }),
  );

  await page.getByTestId('learning-simulation-start').click();

  const transcript = page.locator('[class*="debugAreaContent"]');
  const heading = transcript.getByRole('heading', { name: readingHeading });
  const frames = transcript.locator('iframe');
  for (const [index, title] of slides.entries()) {
    await expect(
      frames.nth(index).contentFrame().getByRole('heading', { name: title }),
    ).toBeVisible();
  }

  const readFrameHeights = () =>
    frames.evaluateAll(elements =>
      elements.map(element => element.getBoundingClientRect().height),
    );
  const waitForSlideLayout = async () => {
    // Embedded slides can report a new height after their content becomes visible.
    let previousHeights = '';
    let lastResize = Date.now();
    await expect
      .poll(async () => {
        const heights = (await readFrameHeights()).join(',');
        if (heights !== previousHeights) {
          previousHeights = heights;
          lastResize = Date.now();
        }
        return Date.now() - lastResize;
      })
      .toBeGreaterThanOrEqual(250);
  };
  const readHeadingOffset = async () =>
    (await heading.boundingBox())!.y - (await transcript.boundingBox())!.y;
  const collapseAndReopen = async () => {
    const toggle = page.getByTestId('learning-simulation-toggle');
    await toggle.click();
    await expect(transcript).toBeHidden();
    await toggle.click();
    await expect(transcript).toBeVisible();
    await waitForSlideLayout();
  };

  await waitForSlideLayout();
  await expect
    .poll(async () => {
      const offset = await readHeadingOffset();
      await transcript.evaluate((element, offset) => {
        element.scrollTop += offset - 260;
      }, offset);
      return Math.round(await readHeadingOffset());
    })
    .toBe(260);
  await expect(heading).toBeInViewport();
  const before = await readHeadingOffset();

  await collapseAndReopen();
  expect(await readHeadingOffset()).toBeCloseTo(before, 0);

  const end = await transcript.evaluate(element => {
    element.scrollTop = element.scrollHeight;
    return element.scrollTop;
  });
  await collapseAndReopen();
  expect(await transcript.evaluate(element => element.scrollTop)).toBe(end);
}
