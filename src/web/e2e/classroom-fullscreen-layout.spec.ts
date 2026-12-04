import { expect, test } from '@playwright/test';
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
