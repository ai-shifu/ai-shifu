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
      name: 'Second lesson',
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
  return view;
}

it('shows Add Lesson and row settings on a touch catalog', async () => {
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
  try {
    const page = await browser.newPage({
      viewport: { width: 390, height: 844 },
      hasTouch: true,
    });
    const catalogHtml = `<!doctype html>
      <style>
        ${tailwindCss}
        ${componentCss}
        body { margin: 0; width: 390px; }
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
        expect(box!.x + box!.width).toBeLessThanOrEqual(390);
        expect(box!.y + box!.height).toBeLessThanOrEqual(844);
      }
    }
    expect(
      await page
        .getByRole('button', { name: 'Chapter Settings', exact: true })
        .count(),
    ).toBe(1);
    expect(
      await page
        .getByRole('button', { name: 'Lesson Settings', exact: true })
        .count(),
    ).toBe(2);

    const handles = page.locator('.dnd-sortable-tree_simple_handle');
    expect(await handles.count()).toBeGreaterThan(0);
    for (const handle of await handles.all()) {
      const box = await handle.boundingBox();
      expect(box).not.toBeNull();
      expect(box!.width).toBeGreaterThan(0);
      expect(box!.height).toBeGreaterThan(0);
      expect(
        await handle.evaluate(element => getComputedStyle(element).touchAction),
      ).toBe('none');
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

    const desktop = await browser.newPage({
      viewport: { width: 390, height: 844 },
    });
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
  } finally {
    await browser.close();
  }
});
