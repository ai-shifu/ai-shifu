import { readFileSync } from 'node:fs';
import { expect, test, type Locator } from '@playwright/test';
import tailwind from '@tailwindcss/postcss';
import { build } from 'esbuild';
import postcss from 'postcss';
import { compile } from 'sass';
import chatCopy from '../../i18n/en-US/modules/chat.json';

const classroomCss = compile(
  'src/app/c/[[...id]]/components/chat/listen-mode-renderer.scss',
).css;

const viewports = [
  { width: 390, height: 844 },
  { width: 820, height: 1180 },
];

for (const viewport of viewports) {
  test(`keeps Fullscreen above the classroom slide at ${viewport.width}px`, async ({
    page,
  }) => {
    await page.setViewportSize(viewport);
    await page.setContent(`
      <div class="listen-slide-shell" style="height: 75vh">
        <article class="listen-slide-root">
          <h1>Choose a first step for this lesson</h1>
        </article>
        <button class="classroom-fullscreen-button">Fullscreen</button>
      </div>
    `);
    await page.addStyleTag({ content: classroomCss });

    const fullscreen = page.getByRole('button', { name: 'Fullscreen' });
    const slide = page.getByRole('article');
    await expect(fullscreen).toBeInViewport();
    await expect(slide.getByRole('heading')).toBeInViewport();
    const buttonBox = (await fullscreen.boundingBox())!;
    const slideBox = (await slide.boundingBox())!;

    expect(buttonBox.y + buttonBox.height).toBeLessThanOrEqual(slideBox.y);
    expect(buttonBox.x).toBeGreaterThanOrEqual(0);
    expect(buttonBox.x + buttonBox.width).toBeLessThanOrEqual(viewport.width);
  });
}

type ClassroomHarness = { script: string; css: string };

const layoutTest = test.extend<
  Record<never, never>,
  { harness: ClassroomHarness }
>({
  harness: [
    async ({}, use) => {
      const globals = 'src/app/globals.css';
      const [bundle, utilities] = await Promise.all([
        build({
          entryPoints: ['e2e/classroom-fullscreen-layout.harness.tsx'],
          bundle: true,
          write: false,
          format: 'iife',
          jsx: 'automatic',
          define: {
            'process.env.NODE_ENV': '"production"',
            'process.env': '{}',
          },
          alias: { 'next/image': './e2e/next-image-stub.tsx' },
          loader: {
            '.scss': 'empty',
            '.css': 'empty',
            '.svg': 'dataurl',
            '.png': 'dataurl',
            '.jpg': 'dataurl',
            '.webp': 'dataurl',
          },
        }),
        postcss([tailwind()]).process(readFileSync(globals, 'utf8'), {
          from: globals,
        }),
      ]);
      // RootLayout loads globals and the package stylesheet before the route styles.
      const slideCss = readFileSync(
        require.resolve('markdown-flow-ui/dist/markdown-flow-ui.css'),
        'utf8',
      );
      await use({
        script: bundle.outputFiles[0].text,
        css: [utilities.css, slideCss, classroomCss].join('\n'),
      });
    },
    { scope: 'worker' },
  ],
});

const expectTextFitsSlide = async (text: Locator, slide: Locator) => {
  await expect(text).toBeVisible();
  await expect(text).toBeInViewport({ ratio: 1 });
  const slideBox = (await slide.boundingBox())!;
  const { words, box, fontSize } = await text.evaluate(element => {
    // The element can fit while its last words are clipped or ellipsized.
    const range = document.createRange();
    range.selectNodeContents(element);
    return {
      words: range.getBoundingClientRect().toJSON(),
      box: element.getBoundingClientRect().toJSON(),
      fontSize: parseFloat(getComputedStyle(element).fontSize),
    };
  });

  const gutter = 16;
  const tolerance = 1; // DOM text and element bounds can differ by a fractional pixel.
  expect(words.width).toBeGreaterThan(0);
  expect(words.height).toBeGreaterThan(0);
  expect(words.left).toBeGreaterThanOrEqual(
    Math.max(box.left, slideBox.x + gutter) - tolerance,
  );
  expect(words.right).toBeLessThanOrEqual(
    Math.min(box.right, slideBox.x + slideBox.width - gutter) + tolerance,
  );
  expect(words.top).toBeGreaterThanOrEqual(
    Math.max(box.top, slideBox.y) - tolerance,
  );
  expect(words.bottom).toBeLessThanOrEqual(
    Math.min(box.bottom, slideBox.y + slideBox.height) + tolerance,
  );
  return fontSize;
};

for (const viewport of viewports) {
  layoutTest(
    `keeps Fullscreen above the slide and all empty-state text readable at ${viewport.width}px`,
    async ({ page, harness }) => {
      const title =
        'Start by comparing two possible explanations for the same observation';
      await page.setViewportSize(viewport);
      await page.route('http://classroom.test/layout', route =>
        route.fulfill({
          contentType: 'text/html',
          body: `<!doctype html><html lang="en"><head>
          <meta name="viewport" content="width=device-width, initial-scale=1">
          <style>html, body, #root { height: 100%; margin: 0; }</style>
          </head><body><div id="root" data-title="${title}"></div></body></html>`,
        }),
      );
      await page.goto('http://classroom.test/layout');
      await page.addStyleTag({ content: harness.css });
      await page.addScriptTag({ content: harness.script });
      const slide = page.locator('.listen-slide-root');
      const fullscreen = page.getByRole('button', {
        name: chatCopy.classroomEnterFullscreen,
      });
      await expect(fullscreen).toBeInViewport({ ratio: 1 });
      await fullscreen.click({ trial: true });
      const buttonBox = (await fullscreen.boundingBox())!;
      const slideBox = (await slide.boundingBox())!;
      expect(buttonBox.y + buttonBox.height).toBeLessThanOrEqual(
        slideBox.y + 1,
      );
      const titleSize = await expectTextFitsSlide(
        slide.getByText(title, { exact: true }),
        slide,
      );
      const tipsSize = await expectTextFitsSlide(
        slide.getByText(chatCopy.classroomTitlePlaceholderTips, {
          exact: true,
        }),
        slide,
      );
      expect(tipsSize).toBeGreaterThanOrEqual(16);
      expect(titleSize).toBeGreaterThan(tipsSize);
      expect(await page.pageErrors()).toEqual([]);
    },
  );
}
