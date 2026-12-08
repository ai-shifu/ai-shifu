import { expect, test } from '@playwright/test';
import { compile } from 'sass';

const editorCss = compile('src/components/shifu-edit/shifu-edit.scss').css;

for (const viewport of [
  { width: 390, height: 844 },
  { width: 820, height: 1180 },
]) {
  test(`compact editor panels fill the workspace below the header at ${viewport.width}px`, async ({
    page,
  }) => {
    await page.setViewportSize(viewport);
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await page.setContent(`
      <header><h1>Teaching a longer course</h1></header>
      <main style="position: relative; overflow: hidden; height: 75vh">
        <div role="dialog" aria-label="Catalog" class="editor-slide-over"
          data-side="left" data-open="false">Lesson list</div>
        <div role="dialog" aria-label="Learning Simulation" class="editor-slide-over"
          data-side="right" data-open="false">Simulation content</div>
      </main>
    `);
    await page.addStyleTag({ content: editorCss });

    const workspace = (await page.getByRole('main').boundingBox())!;
    const header = page.getByRole('heading', {
      name: 'Teaching a longer course',
    });
    const panels = page.getByRole('dialog', { includeHidden: true });
    await expect(panels).toHaveCount(2);
    for (const panel of await panels.all()) {
      await expect(panel).toBeHidden();
      await panel.evaluate(element =>
        element.setAttribute('data-open', 'true'),
      );
      await expect(panel).toBeVisible();
      expect(await panel.boundingBox()).toEqual(workspace);
      await expect(header).toBeInViewport();
      await panel.evaluate(element =>
        element.setAttribute('data-open', 'false'),
      );
      await expect(panel).toBeHidden();
    }
  });
}
