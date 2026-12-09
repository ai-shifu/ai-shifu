import fs from 'fs';
import path from 'path';
import React, { useState } from 'react';
import { act, render } from '@testing-library/react';
import { chromium } from '@playwright/test';
import postcss from 'postcss';
import tailwind from '@tailwindcss/postcss';
import api from '@/api';
import { ShifuProvider, useShifu } from '@/store/use-shifu';
import type { Outline } from '@/types/shifu';
import type { TreeItems } from '../dnd-kit-sortable-tree';
import OutlineTree from './OutlineTree';

jest.mock('@/lib/tracking', () => ({
  EVENT_NAMES: {},
  tracking: jest.fn(),
}));

jest.mock('@/api', () => ({
  __esModule: true,
  default: {
    getShifuDetail: jest.fn(),
    reorderOutlineTree: jest.fn(),
    getProfileItemDefinitions: jest.fn(),
    getProfileVariableUsage: jest.fn(),
  },
}));

jest.mock('@/api/learning', () => ({
  LEARNING_PERMISSION: { GUEST: 'guest', TRIAL: 'trial', NORMAL: 'normal' },
}));

jest.mock('../chapter-setting', () => () => null);
jest.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string) =>
      ({
        'module.chapterSetting.addLessonAriaLabel': 'Add Lesson',
        'module.chapterSetting.chapterSettingsTitle': 'Chapter Settings',
        'module.chapterSetting.lessonSettingsTitle': 'Lesson Settings',
      })[key] ?? key,
  }),
}));

const chapter = {
  id: 'chapter-1',
  bid: 'chapter-1',
  depth: 0,
  name: 'Chapter',
  children: [
    {
      id: 'lesson-1',
      bid: 'lesson-1',
      depth: 1,
      name: 'First lesson',
      children: [],
    },
    {
      id: 'lesson-2',
      bid: 'lesson-2',
      depth: 1,
      name: 'Second lesson with a long title that reaches the row actions',
      is_hidden: true,
      children: [],
    },
  ],
};

function Catalog() {
  const [items, setItems] = useState<TreeItems<Outline>>([chapter]);
  return (
    <div style={{ width: 360, height: 160, overflowY: 'auto' }}>
      <ol>
        <OutlineTree
          items={items}
          onChange={setItems}
        />
      </ol>
    </div>
  );
}

async function renderCatalog() {
  let actions!: ReturnType<typeof useShifu>['actions'];
  function Harness() {
    const state = useShifu();
    actions = state.actions;
    return <Catalog />;
  }
  const view = render(
    <ShifuProvider>
      <Harness />
    </ShifuProvider>,
  );
  await act(async () => {
    await actions.loadShifu('course-1');
  });
  act(() => actions.setCurrentNode(chapter.children[0]));
  return view;
}

it('keeps touch controls visible and shows a handle only on the hovered desktop row', async () => {
  (api.getShifuDetail as jest.Mock).mockResolvedValue({ bid: 'course-1' });
  const view = await renderCatalog();
  const tailwindCss = (
    await postcss([tailwind()]).process(
      `@import "tailwindcss";
@source "${path.join(process.cwd(), 'src/components/dnd-kit-sortable-tree/ui/simple/SimpleTreeItemWrapper.tsx')}";
@source "${path.join(process.cwd(), 'src/components/outline-tree')}";`,
      { from: path.join(process.cwd(), 'src/app/globals.css') },
    )
  ).css;
  const componentCss = [
    'src/components/dnd-kit-sortable-tree/ui/simple/simple-tree-item-wrapper.css',
    'src/components/outline-tree/outline-tree.css',
  ]
    .map(file => fs.readFileSync(path.join(process.cwd(), file), 'utf8'))
    .join('\n');
  if (typeof setImmediate === 'undefined') {
    global.setImmediate = ((
      fn: (...args: unknown[]) => void,
      ...args: unknown[]
    ) => setTimeout(fn, 0, ...args)) as unknown as typeof setImmediate;
  }
  const browser = await chromium.launch();
  const viewport = { width: 820, height: 1180 };
  try {
    const page = await browser.newPage({
      viewport,
      hasTouch: true,
    });
    const catalogHtml = `<!doctype html>
      <style>
        ${tailwindCss}
        ${componentCss}
        body { margin: 0; }
        .catalog { width: 360px; }
      </style>
      <div class="catalog">${view.container.innerHTML}</div>`;
    await page.setContent(catalogHtml);
    const names = ['Add Lesson', 'Chapter Settings', 'Lesson Settings'];
    for (const name of names) {
      const buttons = page.getByRole('button', {
        name,
        exact: true,
        includeHidden: true,
      });
      expect(await buttons.count()).toBeGreaterThan(0);
      for (const button of await buttons.all()) {
        const box = await button.boundingBox();
        expect(box).not.toBeNull();
        expect(box!.width).toBeGreaterThan(0);
        expect(box!.height).toBeGreaterThan(0);
        expect(box!.x).toBeGreaterThanOrEqual(0);
        expect(box!.y).toBeGreaterThanOrEqual(0);
        expect(box!.x + box!.width).toBeLessThanOrEqual(viewport.width);
        expect(box!.y + box!.height).toBeLessThanOrEqual(viewport.height);
      }
    }
    const chapterSettings = await page
      .getByRole('button', { name: 'Chapter Settings', exact: true })
      .all();
    const lessonSettingsButtons = await page
      .getByRole('button', { name: 'Lesson Settings', exact: true })
      .all();
    expect(chapterSettings).toHaveLength(1);
    expect(lessonSettingsButtons).toHaveLength(2);
    const chapterSettingsBox = await chapterSettings[0].boundingBox();
    expect(chapterSettingsBox).not.toBeNull();
    for (const button of lessonSettingsButtons) {
      expect((await button.boundingBox())?.x).toBe(chapterSettingsBox!.x);
    }
    const addBox = (await page
      .getByRole('button', { name: 'Add Lesson', exact: true })
      .boundingBox())!;
    const permissionIcons = await page
      .getByRole('img', { name: 'module.chapterSetting.free' })
      .all();
    expect(permissionIcons).toHaveLength(2);
    for (const icon of permissionIcons) {
      expect((await icon.boundingBox())?.x).toBe(addBox.x);
    }
    const hiddenBox = (await page
      .getByRole('img', { name: 'module.chapterSetting.hidden' })
      .boundingBox())!;
    expect(hiddenBox.x).toBeLessThan(addBox.x);

    const handles = page.locator('.dnd-sortable-tree_simple_handle');
    expect(await handles.count()).toBeGreaterThan(0);
    const touchHandles = await handles.all();
    for (const handle of touchHandles) {
      const box = await handle.boundingBox();
      expect(box).not.toBeNull();
      expect(box!.width).toBeGreaterThanOrEqual(24);
      expect(box!.height).toBeGreaterThan(0);
      expect(
        await handle.evaluate(element => getComputedStyle(element).touchAction),
      ).toBe('none');
      expect(
        await handle.evaluate(element =>
          Number(getComputedStyle(element).opacity),
        ),
      ).toBeGreaterThan(0);
    }
    expect(
      await page.getByText('First lesson').evaluate(element => {
        let node: Element | null = element;
        while (node) {
          if (getComputedStyle(node).touchAction === 'none') {
            return 'none';
          }
          node = node.parentElement;
        }
        return 'scrollable';
      }),
    ).toBe('scrollable');
    expect(
      await page.evaluate(() => window.matchMedia('(hover: none)').matches),
    ).toBe(true);

    const desktop = await browser.newPage({ viewport });
    await desktop.setContent(catalogHtml);
    expect(
      await desktop.evaluate(() => window.matchMedia('(hover: hover)').matches),
    ).toBe(true);
    expect(
      await desktop
        .getByRole('button', {
          name: 'Add Lesson',
          exact: true,
          includeHidden: true,
        })
        .boundingBox(),
    ).toBeNull();

    const rows = desktop.locator('.dnd-sortable-tree_simple_tree-item');
    const firstRow = rows.first();
    const collapseButton = firstRow.getByRole('button').first();
    const handle = firstRow.locator('.dnd-sortable-tree_simple_handle');
    const rowBox = (await firstRow.boundingBox())!;
    const secondRowBox = (await rows.nth(1).boundingBox())!;
    const collapseBox = (await collapseButton.boundingBox())!;
    const handleBox = (await handle.boundingBox())!;

    expect(rowBox.height).toBe(32);
    expect(secondRowBox.y - rowBox.y - rowBox.height).toBe(3);
    expect(secondRowBox.x).toBeGreaterThan(rowBox.x);
    expect(handleBox.x).toBeGreaterThanOrEqual(rowBox.x);
    expect(handleBox.y).toBeGreaterThanOrEqual(rowBox.y);
    expect(handleBox.y + handleBox.height).toBeLessThanOrEqual(
      rowBox.y + rowBox.height,
    );
    expect(handleBox.x + handleBox.width).toBeLessThanOrEqual(collapseBox.x);
    const desktopHandles = await desktop
      .locator('.dnd-sortable-tree_simple_handle')
      .all();
    const [desktopBoxes, touchBoxes] = await Promise.all([
      Promise.all(desktopHandles.map(handle => handle.boundingBox())),
      Promise.all(touchHandles.map(handle => handle.boundingBox())),
    ]);
    expect(desktopBoxes).toEqual(touchBoxes);
    expect(
      await handle.evaluate(element => getComputedStyle(element).opacity),
    ).toBe('0');

    await firstRow.hover();
    await handle.hover();
    expect(
      await handle.evaluate(element =>
        Number(getComputedStyle(element).opacity),
      ),
    ).toBeGreaterThan(0);
    expect(await collapseButton.boundingBox()).toEqual(collapseBox);

    const firstLessonTitle = desktop.getByText('First lesson');
    const secondLessonTitle = desktop.getByText('Second lesson');
    const selectedLesson = rows.nth(1);
    const otherLesson = rows.nth(2);
    const selectedBadge = selectedLesson.locator('.outline-tree_badges img');
    const badges = otherLesson.locator('.outline-tree_badges');
    const lastBadgeBox = (await badges.locator('img').last().boundingBox())!;
    const lessonSettings = otherLesson.getByRole('button', {
      name: 'Lesson Settings',
      includeHidden: true,
    });
    const titleBox = await secondLessonTitle.boundingBox();

    const firstLessonTitleBox = (await firstLessonTitle.boundingBox())!;
    const chapterTitleBox = (await firstRow
      .getByText('Chapter', { exact: true })
      .boundingBox())!;
    expect(firstLessonTitleBox.x - chapterTitleBox.x).toBe(8);
    expect(firstLessonTitleBox.x).toBe(
      (await page.getByText('First lesson').boundingBox())?.x,
    );
    expect(firstLessonTitleBox.x - secondRowBox.x).toBe(24);
    expect((await selectedBadge.boundingBox())?.x).toBe(lastBadgeBox.x);
    expect(await lessonSettings.isVisible()).toBe(false);
    await secondLessonTitle.hover();
    expect(await badges.isVisible()).toBe(false);
    expect((await lessonSettings.boundingBox())?.x).toBe(lastBadgeBox.x);
    expect(await secondLessonTitle.boundingBox()).toEqual(titleBox);
    expect(
      await selectedLesson.evaluate(
        element => getComputedStyle(element).backgroundColor,
      ),
    ).toBe('rgb(229, 229, 229)');
    expect(
      await otherLesson.evaluate(
        element => getComputedStyle(element.parentElement!).backgroundColor,
      ),
    ).toBe('rgb(243, 243, 243)');

    const sourceHandle = rows
      .nth(1)
      .locator('.dnd-sortable-tree_simple_handle');
    const targetHandle = rows
      .nth(2)
      .locator('.dnd-sortable-tree_simple_handle');

    await firstLessonTitle.hover({ position: { x: 2, y: 6 } });
    await desktop.mouse.down();
    await secondLessonTitle.hover({ position: { x: 24, y: 6 } });
    expect(
      await sourceHandle.evaluate(element => getComputedStyle(element).opacity),
    ).toBe('0');
    expect(
      await targetHandle.evaluate(element =>
        Number(getComputedStyle(element).opacity),
      ),
    ).toBeGreaterThan(0);
    await desktop.mouse.up();
    expect(
      await desktop.evaluate(() => window.getSelection()?.toString()),
    ).toContain('lesson');
  } finally {
    await browser.close();
  }
});
