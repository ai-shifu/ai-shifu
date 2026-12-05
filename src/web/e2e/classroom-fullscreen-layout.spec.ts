import { execFileSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { expect, test, type Locator } from '@playwright/test';
import { compile } from 'sass';

const classroomCss = compile(
  'src/app/c/[[...id]]/components/chat/listen-mode-renderer.scss',
).css;

for (const viewport of [
  { width: 390, height: 844 },
  { width: 820, height: 1180 },
]) {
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
    expect(buttonBox.x + buttonBox.width).toBeLessThanOrEqual(viewport.width);
  });
}

const classroomCopy = JSON.parse(
  readFileSync(
    path.resolve(process.cwd(), '../i18n/en-US/modules/chat.json'),
    'utf8',
  ),
) as {
  classroomEnterFullscreen: string;
  classroomTitlePlaceholderTips: string;
};

const sectionTitle = 'Choose a first step for this lesson';
const harnessBundlePath = path.resolve(
  '/tmp/classroom-fullscreen-layout-harness.js',
);

const buildProductionHarness = () => {
  execFileSync(
    'npx',
    [
      '--yes',
      'esbuild',
      'e2e/classroom-fullscreen-layout.harness.tsx',
      '--bundle',
      '--format=iife',
      '--platform=browser',
      `--outfile=${harnessBundlePath}`,
      '--alias:@=./src',
      '--alias:next/image=./e2e/next-image-stub.tsx',
      '--loader:.scss=empty',
      '--loader:.css=empty',
      '--loader:.svg=dataurl',
      '--loader:.png=dataurl',
      '--loader:.jpg=dataurl',
      '--loader:.webp=dataurl',
      '--jsx=automatic',
      '--log-level=warning',
    ],
    { stdio: 'inherit' },
  );
};

let productionCss = '';

test.beforeAll(() => {
  buildProductionHarness();
  execFileSync(
    'node',
    [
      '--input-type=module',
      '-e',
      `
        import fs from 'node:fs';
        import postcss from 'postcss';
        import tailwind from '@tailwindcss/postcss';
        const from = 'src/app/globals.css';
        const result = await postcss([tailwind()]).process(fs.readFileSync(from, 'utf8'), { from });
        fs.writeFileSync('/tmp/classroom-globals.css', result.css);
      `,
    ],
    { stdio: 'inherit' },
  );
  productionCss = `${readFileSync('/tmp/classroom-globals.css', 'utf8')}\n${classroomCss}`;
});

type VisibleBox = {
  x: number;
  y: number;
  width: number;
  height: number;
  visibleWidth: number;
  visibleHeight: number;
};

const readVisibleBox = async (locator: Locator) =>
  locator.evaluate((element): VisibleBox => {
    const rect = element.getBoundingClientRect();
    let left = rect.left;
    let top = rect.top;
    let right = rect.right;
    let bottom = rect.bottom;
    let parent = element.parentElement;
    while (parent) {
      const style = window.getComputedStyle(parent);
      const clips = ['hidden', 'clip', 'scroll', 'auto'].some(value =>
        `${style.overflow} ${style.overflowX} ${style.overflowY}`.includes(
          value,
        ),
      );
      if (clips) {
        const parentRect = parent.getBoundingClientRect();
        left = Math.max(left, parentRect.left);
        top = Math.max(top, parentRect.top);
        right = Math.min(right, parentRect.right);
        bottom = Math.min(bottom, parentRect.bottom);
      }
      parent = parent.parentElement;
    }
    left = Math.max(left, 0);
    top = Math.max(top, 0);
    right = Math.min(right, window.innerWidth);
    bottom = Math.min(bottom, window.innerHeight);
    return {
      x: rect.x,
      y: rect.y,
      width: rect.width,
      height: rect.height,
      visibleWidth: Math.max(0, right - left),
      visibleHeight: Math.max(0, bottom - top),
    };
  });

const expectUnclipped = (box: VisibleBox) => {
  expect(box.width).toBeGreaterThan(0);
  expect(box.height).toBeGreaterThan(0);
  expect(box.visibleWidth).toBeCloseTo(box.width, 0);
  expect(box.visibleHeight).toBeCloseTo(box.height, 0);
};

const expectInside = (inner: VisibleBox, outer: VisibleBox) => {
  expect(inner.x).toBeGreaterThanOrEqual(outer.x - 1);
  expect(inner.y).toBeGreaterThanOrEqual(outer.y - 1);
  expect(inner.x + inner.width).toBeLessThanOrEqual(outer.x + outer.width + 1);
  expect(inner.y + inner.height).toBeLessThanOrEqual(
    outer.y + outer.height + 1,
  );
};

for (const viewport of [
  { width: 390, height: 844 },
  { width: 820, height: 1180 },
]) {
  test(`keeps the production classroom fullscreen control and empty title visible at ${viewport.width}px`, async ({
    page,
  }) => {
    const pageErrors: string[] = [];
    page.on('pageerror', error => {
      pageErrors.push(error.message);
    });
    await page.setViewportSize(viewport);
    await page.route('http://classroom.test/layout', async route => {
      await route.fulfill({
        status: 200,
        contentType: 'text/html',
        body: `<!doctype html>
          <html>
            <head>
              <style>
                html, body, #root { height: 100%; margin: 0; }
                #root { display: flex; min-height: 0; }
                #root > .listen-reveal-wrapper { flex: 1 1 auto; min-height: 0; }
              </style>
            </head>
            <body>
              <script>
                window.process = { env: { NODE_ENV: 'production' } };
              </script>
              <div id="root"></div>
            </body>
          </html>`,
      });
    });
    await page.goto('http://classroom.test/layout');
    await page.addStyleTag({ content: productionCss });
    await page.addScriptTag({ path: harnessBundlePath });

    const fullscreen = page.getByRole('button', {
      name: classroomCopy.classroomEnterFullscreen,
    });
    const title = page.getByText(sectionTitle);
    const tips = page.getByText(classroomCopy.classroomTitlePlaceholderTips);
    const slide = page.locator('.listen-slide-root');
    await expect(fullscreen).toBeVisible();
    await expect(title).toBeVisible();
    await expect(tips).toBeVisible();
    await expect(
      page.locator('.listen-reveal-wrapper--classroom'),
    ).toBeVisible();
    await expect(title).toHaveClass(/text-\[40px\]/);
    await expect(title).toHaveClass(/max-lg:text-balance/);
    await expect(title).toHaveClass(/max-lg:px-4/);
    await expect(tips).toHaveClass(/text-\[18px\]/);
    await expect(tips).toHaveClass(/leading-7/);
    await expect(tips).toHaveClass(/max-lg:px-4/);

    const buttonBox = await readVisibleBox(fullscreen);
    const titleBox = await readVisibleBox(title);
    const tipsBox = await readVisibleBox(tips);
    const slideBox = await readVisibleBox(slide);

    expectUnclipped(buttonBox);
    expectUnclipped(titleBox);
    expectUnclipped(tipsBox);
    expect(buttonBox.y + buttonBox.height).toBeLessThanOrEqual(slideBox.y + 1);
    expectInside(titleBox, slideBox);
    expectInside(tipsBox, slideBox);
    expect(pageErrors).toEqual([]);
  });
}
