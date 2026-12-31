import React, { useState } from 'react';
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import api from '@/api';
import { ShifuProvider, useShifu } from '@/store/use-shifu';
import type { Outline } from '@/types/shifu';
import type { TreeItems } from '../dnd-kit-sortable-tree';
import OutlineTree from './OutlineTree';

const mockTrackEvent = jest.fn();

jest.mock('@/lib/tracking', () => ({
  EVENT_NAMES: {},
  tracking: (...args: unknown[]) => mockTrackEvent(...args),
}));

jest.mock('@/api', () => ({
  __esModule: true,
  default: {
    getShifuDetail: jest.fn(),
    getMdflowDraft: jest.fn(),
    saveMdflow: jest.fn(),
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
  name: 'Chapter',
  depth: 0,
  children: [
    {
      id: 'lesson-1',
      bid: 'lesson-1',
      name: 'First lesson',
      depth: 1,
      children: [],
    },
    {
      id: 'lesson-2',
      bid: 'lesson-2',
      name: 'Second lesson',
      depth: 1,
      children: [],
    },
  ],
};

function lessonRow(name: string) {
  return screen.getByRole('button', { name: new RegExp(name) });
}

const lessonSelectEvent = [
  'creator_editor_control_activate',
  { control: 'lesson_select' },
] as const;

it('loads the focused catalog lesson when Enter or Space is pressed', async () => {
  (api.getShifuDetail as jest.Mock).mockResolvedValue({ bid: 'course-1' });
  (api.getProfileItemDefinitions as jest.Mock).mockResolvedValue([]);
  (api.getProfileVariableUsage as jest.Mock).mockResolvedValue({});
  (api.getMdflowDraft as jest.Mock).mockImplementation(
    async ({ outline_bid }: { outline_bid: string }) => ({
      content:
        outline_bid === 'lesson-2' ? 'Second lesson body' : 'First lesson body',
      revision: 1,
    }),
  );

  let actions!: ReturnType<typeof useShifu>['actions'];
  function Editor() {
    const state = useShifu();
    actions = state.actions;
    return (
      <>
        <OutlineTree items={[chapter]} />
        <output>{state.isMdflowLoaded ? state.mdflow : 'unloaded'}</output>
      </>
    );
  }

  render(
    <ShifuProvider>
      <Editor />
    </ShifuProvider>,
  );
  await act(async () => {
    await actions.loadShifu('course-1');
  });

  const user = userEvent.setup();
  await user.click(lessonRow('First lesson'));
  expect(await screen.findByText('First lesson body')).toBeInTheDocument();

  const secondLesson = lessonRow('Second lesson');
  secondLesson.focus();
  expect(secondLesson).toHaveFocus();
  await user.keyboard('{Enter}');
  await waitFor(() => {
    expect(screen.getByText('Second lesson body')).toBeInTheDocument();
  });
  expect(screen.queryByText('First lesson body')).not.toBeInTheDocument();

  const firstLesson = lessonRow('First lesson');
  firstLesson.focus();
  expect(firstLesson).toHaveFocus();
  await user.keyboard(' ');
  await waitFor(() => {
    expect(screen.getByText('First lesson body')).toBeInTheDocument();
  });
  expect(screen.queryByText('Second lesson body')).not.toBeInTheDocument();
});

it('records keyboard selection of another catalog lesson and still opens it when tracking throws', async () => {
  (api.getShifuDetail as jest.Mock).mockResolvedValue({ bid: 'course-1' });
  (api.getProfileItemDefinitions as jest.Mock).mockResolvedValue([]);
  (api.getProfileVariableUsage as jest.Mock).mockResolvedValue({});
  (api.getMdflowDraft as jest.Mock).mockImplementation(
    async ({ outline_bid }: { outline_bid: string }) => ({
      content:
        outline_bid === 'lesson-2' ? 'Second lesson body' : 'First lesson body',
      revision: 1,
    }),
  );
  mockTrackEvent.mockReset();
  mockTrackEvent.mockImplementation(() => undefined);

  let actions!: ReturnType<typeof useShifu>['actions'];
  function Editor() {
    const state = useShifu();
    actions = state.actions;
    return (
      <>
        <OutlineTree items={[chapter]} />
        <output>{state.isMdflowLoaded ? state.mdflow : 'unloaded'}</output>
      </>
    );
  }

  render(
    <ShifuProvider>
      <Editor />
    </ShifuProvider>,
  );
  await act(async () => {
    await actions.loadShifu('course-1');
  });

  const user = userEvent.setup();
  await user.click(lessonRow('First lesson'));
  expect(await screen.findByText('First lesson body')).toBeInTheDocument();
  expect(mockTrackEvent).not.toHaveBeenCalled();

  const secondLesson = lessonRow('Second lesson');
  secondLesson.focus();
  await user.keyboard('{Enter}');
  await waitFor(() => {
    expect(screen.getByText('Second lesson body')).toBeInTheDocument();
  });
  expect(mockTrackEvent.mock.calls).toEqual([lessonSelectEvent]);
  expect(mockTrackEvent.mock.calls[0][1]).not.toHaveProperty('name');
  expect(mockTrackEvent.mock.calls[0][1]).not.toHaveProperty('shifu_bid');
  expect(mockTrackEvent.mock.calls[0][1]).not.toHaveProperty('outline_bid');

  const firstLesson = lessonRow('First lesson');
  firstLesson.focus();
  await user.keyboard(' ');
  await waitFor(() => {
    expect(screen.getByText('First lesson body')).toBeInTheDocument();
  });
  expect(mockTrackEvent.mock.calls).toEqual([
    lessonSelectEvent,
    lessonSelectEvent,
  ]);

  firstLesson.focus();
  await user.keyboard('{Enter}');
  expect(screen.getByText('First lesson body')).toBeInTheDocument();
  expect(mockTrackEvent.mock.calls).toEqual([
    lessonSelectEvent,
    lessonSelectEvent,
  ]);

  mockTrackEvent.mockImplementation(() => {
    throw new Error('Analytics unavailable');
  });
  secondLesson.focus();
  await user.keyboard(' ');
  await waitFor(() => {
    expect(screen.getByText('Second lesson body')).toBeInTheDocument();
  });
  expect(screen.queryByText('Analytics unavailable')).not.toBeInTheDocument();
});

async function renderChapterCatalog(courseBid: string) {
  (api.getShifuDetail as jest.Mock).mockResolvedValue({
    bid: courseBid,
    readonly: true,
  });
  mockTrackEvent.mockReset();
  mockTrackEvent.mockResolvedValue(undefined);
  let actions!: ReturnType<typeof useShifu>['actions'];

  function Editor() {
    actions = useShifu().actions;
    const [items, setItems] = useState<TreeItems<Outline>>([
      { ...chapter, children: chapter.children.map(lesson => ({ ...lesson })) },
      { id: 'empty', bid: 'empty', name: 'Empty chapter', depth: 0 },
    ]);
    return (
      <OutlineTree
        items={items}
        onChange={setItems}
      />
    );
  }

  render(
    <ShifuProvider>
      <Editor />
    </ShifuProvider>,
  );
  await act(async () => {
    await actions.loadShifu('course-1');
  });
  return screen.getByRole('button', { name: /^Chapter/ });
}

it('tracks keyboard chapter toggles once each and still expands when tracking throws', async () => {
  const chapterRow = await renderChapterCatalog('course-1');
  const user = userEvent.setup();
  expect(lessonRow('First lesson')).toBeInTheDocument();
  expect(mockTrackEvent).not.toHaveBeenCalled();

  chapterRow.focus();
  await user.keyboard('{Enter}');

  expect(screen.queryByText('First lesson')).not.toBeInTheDocument();
  const collapseEvent = [
    'creator_editor_control_activate',
    { control: 'chapter_collapse' },
  ];
  expect(mockTrackEvent.mock.calls).toEqual([collapseEvent]);
  fireEvent.keyDown(chapterRow, { key: 'Enter', repeat: true });
  expect(mockTrackEvent).toHaveBeenCalledTimes(1);

  mockTrackEvent.mockImplementation(() => {
    throw new Error('Analytics unavailable');
  });
  await user.keyboard(' ');

  expect(lessonRow('First lesson')).toBeInTheDocument();
  expect(mockTrackEvent.mock.calls).toEqual([
    collapseEvent,
    ['creator_editor_control_activate', { control: 'chapter_expand' }],
  ]);

  await user.click(chapterRow);
  expect(screen.queryByText('First lesson')).not.toBeInTheDocument();
  screen.getByRole('button', { name: /^Empty chapter/ }).focus();
  await user.keyboard('{Enter}');
  expect(mockTrackEvent).toHaveBeenCalledTimes(2);
});

it('does not track chapter toggles without a course ID', async () => {
  const chapterRow = await renderChapterCatalog('');
  const user = userEvent.setup();
  chapterRow.focus();
  await user.keyboard('{Enter}');
  expect(screen.queryByText('First lesson')).not.toBeInTheDocument();
  expect(mockTrackEvent).not.toHaveBeenCalled();
});
