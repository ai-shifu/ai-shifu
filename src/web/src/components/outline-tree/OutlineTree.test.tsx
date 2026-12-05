import React from 'react';
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import api from '@/api';
import { ShifuProvider, useShifu } from '@/store/use-shifu';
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
    getMdflow: jest.fn(),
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
  (api.getMdflow as jest.Mock).mockImplementation(
    async ({ outline_bid }: { outline_bid: string }) =>
      outline_bid === 'lesson-2' ? 'Second lesson body' : 'First lesson body',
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
  (api.getMdflow as jest.Mock).mockImplementation(
    async ({ outline_bid }: { outline_bid: string }) =>
      outline_bid === 'lesson-2' ? 'Second lesson body' : 'First lesson body',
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
