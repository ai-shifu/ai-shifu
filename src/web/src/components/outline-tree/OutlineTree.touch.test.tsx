import React, { useState } from 'react';
import fs from 'fs';
import path from 'path';
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { chromium } from '@playwright/test';
import postcss from 'postcss';
import tailwind from '@tailwindcss/postcss';
import api from '@/api';
import { ShifuProvider, useShifu } from '@/store/use-shifu';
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
  useTranslation: () => ({ t: (key: string) => key }),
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

function lessonNames() {
  return screen.getAllByTitle(/lesson/).map(node => node.textContent);
}

function dragHandle(lessonName: string) {
  const row = screen.getByRole('button', { name: new RegExp(lessonName) });
  return within(row).getByRole('button', { name: 'reorder' });
}

function layoutCatalogRows() {
  document
    .querySelectorAll('li.dnd-sortable-tree_simple_wrapper')
    .forEach((row, index) => {
      const top = index * 40;
      const rect = {
        top,
        bottom: top + 36,
        left: 0,
        right: 320,
        width: 320,
        height: 36,
        x: 0,
        y: top,
        toJSON() {
          return rect;
        },
      };
      (row as HTMLElement).getBoundingClientRect = () => rect;
    });
}

function installPointerEvent() {
  class CatalogPointerEvent extends MouseEvent {
    isPrimary: boolean;
    pointerId: number;
    pointerType: string;
    constructor(type: string, props: PointerEventInit = {}) {
      super(type, props);
      this.isPrimary = props.isPrimary ?? true;
      this.pointerId = props.pointerId ?? 1;
      this.pointerType = props.pointerType ?? 'touch';
    }
  }
  window.PointerEvent =
    CatalogPointerEvent as unknown as typeof window.PointerEvent;
}

async function dragVertically(target: Element, fromY: number, toY: number) {
  installPointerEvent();
  const pointer = {
    button: 0,
    buttons: 1,
    isPrimary: true,
    pointerId: 1,
    pointerType: 'touch' as const,
    clientX: 16,
  };
  layoutCatalogRows();
  fireEvent.pointerDown(target, { ...pointer, clientY: fromY });
  fireEvent.pointerMove(document, { ...pointer, clientY: fromY - 8 });
  fireEvent.pointerMove(document, { ...pointer, clientY: toY });
  await act(async () => {
    fireEvent.pointerUp(document, {
      ...pointer,
      buttons: 0,
      clientY: toY,
    });
    await new Promise(resolve => setTimeout(resolve, 0));
  });
}

function Catalog() {
  const [items, setItems] = useState([chapter]);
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

it('reorders a lesson from its handle and keeps a row drag from changing the catalog', async () => {
  (api.getShifuDetail as jest.Mock).mockResolvedValue({ bid: 'course-1' });
  (api.reorderOutlineTree as jest.Mock).mockResolvedValue(undefined);

  await renderCatalog();
  expect(lessonNames()).toEqual(['First lesson', 'Second lesson']);

  await dragVertically(dragHandle('Second lesson'), 100, 50);

  expect(lessonNames()).toEqual(['Second lesson', 'First lesson']);
  expect(api.reorderOutlineTree).toHaveBeenCalledWith({
    shifu_bid: 'course-1',
    outlines: [
      {
        bid: 'chapter-1',
        children: [
          { bid: 'lesson-2', children: [] },
          { bid: 'lesson-1', children: [] },
        ],
      },
    ],
  });

  await dragVertically(screen.getByText('Second lesson'), 20, 70);

  expect(lessonNames()).toEqual(['Second lesson', 'First lesson']);
  expect(api.reorderOutlineTree).toHaveBeenCalledTimes(1);
});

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
    const names = ['chapter-add-section', 'chapter-settings'];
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
        .getByRole('button', { name: 'chapter-settings', exact: true })
        .count(),
    ).toBe(3);

    const handles = page.getByRole('button', {
      name: 'reorder',
      exact: true,
      includeHidden: true,
    });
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
          name: 'chapter-add-section',
          exact: true,
          includeHidden: true,
        })
        .boundingBox(),
    ).toBeNull();
  } finally {
    await browser.close();
  }
});
