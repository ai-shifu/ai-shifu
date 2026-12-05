import React, { useState } from 'react';
import { act, fireEvent, render, screen, within } from '@testing-library/react';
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
  return within(row).getByRole('button', {
    name: 'component.outlineTree.reorder',
  });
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
