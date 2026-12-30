import React from 'react';
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react';
import api from '@/api';
import { AlertProvider } from '@/components/ui/AlertProvider';
import Header from './Header';

import {
  ShifuProvider,
  UnresolvedLessonSavesError,
  useShifu,
} from '@/store/use-shifu';

let mockUseRealShifu = false;
let mockIsSaving = false;
const mockSaveMdflow = jest.fn();
const mockToast = jest.fn();
const mockTrackEvent = jest.fn();
const mockCurrentShifu = {
  bid: 'course-1',
  name: 'Published Course',
  description: 'A teacher-written course description.',
  canPublish: true,
  readonly: false,
  url: 'https://example.test/c/course-1',
  tts_enabled: true,
};

jest.mock('@/api', () => ({
  __esModule: true,
  default: {
    publishShifu: jest.fn(),
    getShifuDetail: jest.fn(),
    getMdflowDraft: jest.fn(),
    saveMdflow: jest.fn(),
    getProfileItemDefinitions: jest.fn(),
    getProfileVariableUsage: jest.fn(),
  },
}));

jest.mock('@/store', () => ({
  useShifu: () =>
    mockUseRealShifu
      ? jest.requireActual('@/store/use-shifu').useShifu()
      : {
          isSaving: mockIsSaving,
          error: null,
          currentShifu: mockCurrentShifu,
          actions: {
            saveMdflow: mockSaveMdflow,
            loadShifu: jest.fn(),
          },
        },
}));

jest.mock('@/hooks/use-toast', () => ({
  showDefaultToast: (description: string) => mockToast({ description }),
  useToast: () => ({
    toast: mockToast,
  }),
}));

jest.mock('@/hooks/use-tracking', () => ({
  useTracking: () => ({
    trackEvent: mockTrackEvent,
  }),
}));

jest.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string) => key,
  }),
}));

jest.mock('next/link', () => ({
  __esModule: true,
  default: ({
    children,
    href,
    ...props
  }: React.ComponentProps<'a'> & { href: string }) => (
    <a
      href={href}
      {...props}
    >
      {children}
    </a>
  ),
}));

jest.mock('@/components/preview', () => ({
  __esModule: true,
  default: () => <div data-testid='preview' />,
}));

jest.mock('@/components/shifu-setting', () => ({
  __esModule: true,
  default: () => <div data-testid='shifu-setting' />,
}));

jest.mock('@/components/ui/DropdownMenu', () => ({
  DropdownMenu: ({ children }: React.PropsWithChildren) => (
    <div>{children}</div>
  ),
  DropdownMenuTrigger: ({ children }: React.PropsWithChildren) => (
    <div>{children}</div>
  ),
  DropdownMenuContent: ({ children }: React.PropsWithChildren) => (
    <div>{children}</div>
  ),
  DropdownMenuItem: ({
    children,
    onSelect,
    disabled,
  }: React.PropsWithChildren<{
    onSelect?: () => void;
    disabled?: boolean;
  }>) => {
    if (!React.isValidElement(children)) {
      return (
        <button
          type='button'
          disabled={disabled}
          onClick={() => {
            onSelect?.();
          }}
        >
          {children}
        </button>
      );
    }

    const child = children as React.ReactElement<{
      onClick?: React.MouseEventHandler<HTMLElement>;
      disabled?: boolean;
    }>;

    return React.cloneElement(child, {
      disabled: Boolean(disabled || child.props.disabled),
      onClick: (event: React.MouseEvent<HTMLElement>) => {
        child.props.onClick?.(event);
        if (!disabled) {
          onSelect?.();
        }
      },
    });
  },
}));

const renderHeader = (props: React.ComponentProps<typeof Header> = {}) =>
  render(
    <AlertProvider>
      <Header {...props} />
    </AlertProvider>,
  );

describe('Header publish success link', () => {
  beforeEach(() => {
    mockUseRealShifu = false;
    mockIsSaving = false;
    mockSaveMdflow.mockReset().mockResolvedValue(undefined);
    mockToast.mockReset();
    mockTrackEvent.mockReset();
    mockCurrentShifu.name = 'Published Course';
    mockCurrentShifu.description = 'A teacher-written course description.';
    mockCurrentShifu.canPublish = true;
    mockCurrentShifu.readonly = false;
    mockCurrentShifu.url = 'https://example.test/c/course-1';
    (api.publishShifu as jest.Mock).mockReset();
    Object.defineProperty(navigator, 'share', {
      configurable: true,
      value: undefined,
    });
    Object.defineProperty(navigator, 'canShare', {
      configurable: true,
      value: undefined,
    });
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: {
        writeText: jest.fn().mockResolvedValue(undefined),
      },
    });
  });

  afterEach(() => {
    jest.restoreAllMocks();
  });

  const expectNoRejectedLearningLink = () => {
    expect(
      screen.queryByRole('button', {
        name: 'component.header.copyLearningLink',
      }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText('component.header.learningLink'),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole('link', { name: 'javascript:alert(1)' }),
    ).not.toBeInTheDocument();
    for (const link of screen.queryAllByRole('link', { hidden: true })) {
      const href = link.getAttribute('href');
      expect(href).toBeTruthy();
      expect(href).not.toMatch(/^javascript:/i);
    }
  };

  it('starts publishing without writing a draft while lesson content is loading', async () => {
    mockUseRealShifu = true;
    (api.getShifuDetail as jest.Mock).mockResolvedValue(mockCurrentShifu);
    (api.getProfileItemDefinitions as jest.Mock).mockResolvedValue([]);
    (api.getProfileVariableUsage as jest.Mock).mockResolvedValue({});
    (api.saveMdflow as jest.Mock).mockClear();
    let resolveContent!: (draft: { content: string; revision: number }) => void;
    (api.getMdflowDraft as jest.Mock).mockReturnValue(
      new Promise<{ content: string; revision: number }>(resolve => {
        resolveContent = resolve;
      }),
    );

    let actions!: ReturnType<typeof useShifu>['actions'];
    function CourseEditor() {
      actions = useShifu().actions;
      return (
        <AlertProvider>
          <Header />
        </AlertProvider>
      );
    }
    render(
      <ShifuProvider>
        <CourseEditor />
      </ShifuProvider>,
    );
    await act(async () => {
      await actions.loadShifu(mockCurrentShifu.bid);
    });
    let loading!: Promise<boolean>;
    act(() => {
      actions.setCurrentNode({
        id: 'lesson-1',
        bid: 'lesson-1',
        depth: 1,
        name: 'Lesson',
        position: '',
      });
      loading = actions.loadMdflow('lesson-1', mockCurrentShifu.bid);
    });
    expect(api.getMdflowDraft).toHaveBeenCalledWith({
      shifu_bid: mockCurrentShifu.bid,
      outline_bid: 'lesson-1',
    });

    fireEvent.click(
      screen.getByRole('button', { name: 'component.header.publish' }),
    );
    await waitFor(() => expect(api.publishShifu).toHaveBeenCalledTimes(1));
    expect(api.saveMdflow).not.toHaveBeenCalled();

    await act(async () => {
      resolveContent({ content: 'Existing lesson content', revision: 1 });
      expect(await loading).toBe(true);
    });
    expect(api.saveMdflow).not.toHaveBeenCalled();
  });

  test('publishes only after the teacher approves the affected lessons for this attempt', async () => {
    const failure = {
      shifuId: 'course-1',
      outlineId: 'lesson-1',
      lessonName: 'First retained lesson',
      reason: 'conflict' as const,
    };
    const additionalFailure = {
      ...failure,
      outlineId: 'lesson-2',
      lessonName: 'Second retained lesson',
    };
    mockSaveMdflow
      .mockRejectedValueOnce(new UnresolvedLessonSavesError([failure]))
      .mockRejectedValueOnce(new UnresolvedLessonSavesError([failure]))
      .mockRejectedValueOnce(
        new UnresolvedLessonSavesError([failure, additionalFailure]),
      );
    (api.publishShifu as jest.Mock).mockResolvedValue(
      'https://example.test/c/course-1',
    );
    renderHeader();

    const publish = screen.getByRole('button', {
      name: 'component.header.publish',
    });
    fireEvent.click(publish);
    expect(await screen.findByText(failure.lessonName)).toBeVisible();
    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.shifu.draftRecovery.returnToEditing',
      }),
    );
    await waitFor(() => expect(publish).toBeEnabled());
    expect(api.publishShifu).not.toHaveBeenCalled();
    expect(mockTrackEvent).toHaveBeenCalledWith('creator_publish_result', {
      shifu_bid: 'course-1',
      learning_mode: 'default',
      outcome: 'cancelled',
    });

    const confirm = () =>
      screen.findByRole('button', {
        name: 'module.shifu.draftRecovery.publishSaved',
      });
    fireEvent.click(publish);
    fireEvent.click(await confirm());
    expect(await screen.findByText(additionalFailure.lessonName)).toBeVisible();
    expect(api.publishShifu).not.toHaveBeenCalled();
    fireEvent.click(await confirm());
    await waitFor(() => expect(api.publishShifu).toHaveBeenCalledTimes(1));
    expect(mockSaveMdflow.mock.calls).toEqual([
      [],
      [],
      [undefined, [failure]],
      [undefined, [failure, additionalFailure]],
    ]);
    const recoveryEvent = 'creator_lesson_draft_recovery_action';
    expect(
      mockTrackEvent.mock.calls.filter(([event]) => event === recoveryEvent),
    ).toStrictEqual([
      [recoveryEvent, { surface: 'publish', action: 'return_to_editing' }],
      [recoveryEvent, { surface: 'publish', action: 'use_saved_draft' }],
      [recoveryEvent, { surface: 'publish', action: 'use_saved_draft' }],
    ]);
  });

  test('reserves the history label space without a clickable link during autosave', () => {
    const props = {
      lessonHistoryUrl: '/shifu/course-1/history?lessonid=lesson-1',
      lessonHistoryUpdatedAt: new Date(),
    };
    const { container, rerender } = render(<Header {...props} />, {
      wrapper: AlertProvider,
    });
    const history = { name: 'module.shifu.history.title' };
    const label = 'component.header.lastLessonModifiedWithRelativeTime';
    expect(screen.getByRole('link', history)).toHaveTextContent(label);
    expect(container.querySelector('.lucide-history')).toHaveClass(
      'h-4',
      'w-4',
    );

    mockIsSaving = true;
    rerender(<Header {...props} />);
    expect(screen.queryByRole('link', history)).not.toBeInTheDocument();
    expect(container.querySelector('.animate-spin')).toHaveClass('h-4', 'w-4');
    expect(screen.getByText(label)).toHaveClass('invisible');

    mockIsSaving = false;
    rerender(<Header {...props} />);
    expect(screen.getByRole('link', history)).toHaveTextContent(label);
    expect(container.querySelector('.animate-spin')).not.toBeInTheDocument();
  });

  test('keeps one accessible tooltip on the lesson history link', async () => {
    const historyUrl = '/shifu/course-1/history?lessonid=lesson-1';
    renderHeader({ lessonHistoryUrl: historyUrl });

    const historyLink = screen.getByRole('link', {
      name: 'module.shifu.history.title',
    });
    expect(historyLink).toHaveAttribute('href', historyUrl);
    expect(historyLink).not.toHaveAttribute('title');

    fireEvent.focus(historyLink);

    const tooltip = await screen.findByRole('tooltip');
    expect(tooltip).toHaveTextContent('module.shifu.history.title');
    expect(screen.getAllByRole('tooltip')).toHaveLength(1);
  });

  test('shows a parameterless learning link after publishing', async () => {
    (api.publishShifu as jest.Mock).mockResolvedValue(
      'https://example.test/c/course-1?mode=listen&lessonid=lesson-2#outline',
    );

    renderHeader();

    fireEvent.click(
      screen.getByRole('button', { name: 'component.header.publish' }),
    );

    const learningLink = await screen.findByRole('link', {
      name: 'https://example.test/c/course-1',
    });
    expect(learningLink).toHaveAttribute(
      'href',
      'https://example.test/c/course-1',
    );
    expect(learningLink.getAttribute('href')).not.toContain('?');
    expect(mockTrackEvent).toHaveBeenCalledWith('creator_publish_attempt', {
      shifu_bid: 'course-1',
      learning_mode: 'default',
    });
    expect(mockTrackEvent).toHaveBeenCalledWith('creator_publish_result', {
      shifu_bid: 'course-1',
      learning_mode: 'default',
      outcome: 'success',
    });
    const eventNames = mockTrackEvent.mock.calls.map(([name]) => name);
    expect(eventNames).not.toContain('creator_publish_click');
    expect(eventNames).not.toContain('creator_publish_confirm');
  });

  test('records save and publish failures as one terminal result', async () => {
    mockSaveMdflow.mockRejectedValueOnce(new Error('private save failure'));

    renderHeader();
    fireEvent.click(
      screen.getByRole('button', { name: 'component.header.publish' }),
    );

    await waitFor(() => {
      expect(mockTrackEvent).toHaveBeenCalledWith('creator_publish_result', {
        shifu_bid: 'course-1',
        learning_mode: 'default',
        outcome: 'failed',
        failure_stage: 'save',
      });
    });
    expect(api.publishShifu).not.toHaveBeenCalled();
    expect(JSON.stringify(mockTrackEvent.mock.calls)).not.toContain(
      'private save failure',
    );
    await waitFor(() => {
      expect(
        screen.getByRole('button', { name: 'component.header.publish' }),
      ).toBeEnabled();
    });

    mockTrackEvent.mockReset();
    mockSaveMdflow.mockResolvedValueOnce(undefined);
    (api.publishShifu as jest.Mock).mockRejectedValueOnce(
      new Error('private publish failure'),
    );
    fireEvent.click(
      screen.getByRole('button', { name: 'component.header.publish' }),
    );

    await waitFor(() => {
      expect(mockTrackEvent).toHaveBeenCalledWith('creator_publish_result', {
        shifu_bid: 'course-1',
        learning_mode: 'default',
        outcome: 'failed',
        failure_stage: 'publish',
      });
    });
    expect(JSON.stringify(mockTrackEvent.mock.calls)).not.toContain(
      'private publish failure',
    );
  });

  test('keeps the success dialog link parameterless when opening a learning mode fails', async () => {
    (api.publishShifu as jest.Mock).mockResolvedValue(
      'https://example.test/c/course-1',
    );
    jest.spyOn(window, 'open').mockReturnValue(null);

    renderHeader();

    fireEvent.click(
      screen.getByRole('button', {
        name: 'component.header.publishAndOpenClassroomMode',
      }),
    );

    const learningLink = await screen.findByRole('link', {
      name: 'https://example.test/c/course-1',
    });
    expect(learningLink).toHaveAttribute(
      'href',
      'https://example.test/c/course-1',
    );
    expect(learningLink.getAttribute('href')).not.toContain('mode=');
  });

  test('omits the learning link when the published URL is rejected', async () => {
    (api.publishShifu as jest.Mock).mockResolvedValue('javascript:alert(1)');

    renderHeader();
    fireEvent.click(
      screen.getByRole('button', { name: 'component.header.publish' }),
    );

    await screen.findByText('component.header.publishSuccess');
    expectNoRejectedLearningLink();
  });

  test('opens the selected mode from the saved-draft approval click', async () => {
    const failure = {
      shifuId: 'course-1',
      outlineId: 'lesson-1',
      lessonName: 'Retained lesson',
      reason: 'failed' as const,
    };
    let completeSave!: () => void;
    const acceptedSave = new Promise<void>(resolve => {
      completeSave = resolve;
    });
    mockSaveMdflow
      .mockRejectedValueOnce(new UnresolvedLessonSavesError([failure]))
      .mockReturnValueOnce(acceptedSave);
    const firstWindow = { close: jest.fn() };
    const approvedWindow = {
      closed: false,
      close: jest.fn(),
      location: { href: 'about:blank' },
      opener: {} as Window | null,
    };
    const open = jest
      .spyOn(window, 'open')
      .mockReturnValueOnce(firstWindow as unknown as Window)
      .mockReturnValueOnce(approvedWindow as unknown as Window);
    (api.publishShifu as jest.Mock).mockResolvedValue(
      'https://example.test/c/course-1',
    );

    renderHeader();
    fireEvent.click(
      screen.getByRole('button', {
        name: 'component.header.publishAndOpenListenMode',
      }),
    );
    const confirm = await screen.findByRole('button', {
      name: 'module.shifu.draftRecovery.publishSaved',
    });
    expect(firstWindow.close).toHaveBeenCalledTimes(1);
    expect(open.mock.calls).toEqual([['about:blank', '_blank']]);
    fireEvent.click(confirm);
    expect(open.mock.calls).toEqual([
      ['about:blank', '_blank'],
      ['about:blank', '_blank'],
    ]);
    expect(api.publishShifu).not.toHaveBeenCalled();

    await act(async () => completeSave());
    expect(approvedWindow.location.href).toBe(
      'https://example.test/c/course-1?mode=listen',
    );
    expect(approvedWindow.opener).toBeNull();
    expect(approvedWindow.close).not.toHaveBeenCalled();
    expect(open).toHaveBeenCalledTimes(2);
  });

  test('closes the selected mode window when the editor unmounts during save', async () => {
    let completeSave!: () => void;
    mockSaveMdflow.mockReturnValueOnce(
      new Promise<void>(resolve => {
        completeSave = resolve;
      }),
    );
    const pendingWindow = { close: jest.fn() };
    jest
      .spyOn(window, 'open')
      .mockReturnValue(pendingWindow as unknown as Window);

    const { unmount } = renderHeader();
    fireEvent.click(
      screen.getByRole('button', {
        name: 'component.header.publishAndOpenListenMode',
      }),
    );
    unmount();
    await act(async () => completeSave());
    expect(pendingWindow.close).toHaveBeenCalledTimes(1);
    expect(api.publishShifu).not.toHaveBeenCalled();
    expect(
      mockTrackEvent.mock.calls.filter(
        ([event]) => event === 'creator_lesson_draft_recovery_action',
      ),
    ).toEqual([]);
  });

  test('closes the pending tab instead of navigating when the published URL is rejected', async () => {
    const pendingWindow = {
      closed: false,
      close: jest.fn(function closePendingWindow() {
        this.closed = true;
      }),
      location: { href: 'about:blank' },
      opener: {} as Window | null,
    };
    const openSpy = jest
      .spyOn(window, 'open')
      .mockReturnValue(pendingWindow as unknown as Window);
    (api.publishShifu as jest.Mock).mockResolvedValue('javascript:alert(1)');

    renderHeader();
    fireEvent.click(
      screen.getByRole('button', {
        name: 'component.header.publishAndOpenListenMode',
      }),
    );

    await waitFor(() => {
      expect(pendingWindow.close).toHaveBeenCalled();
    });
    expect(pendingWindow.location.href).toBe('about:blank');
    expect(openSpy).toHaveBeenCalledTimes(1);
    expect(openSpy).toHaveBeenCalledWith('about:blank', '_blank');
    await screen.findByText('component.header.publishSuccess');
    expectNoRejectedLearningLink();
  });

  test('does not copy a rejected published URL for a learning mode', async () => {
    mockCurrentShifu.url = 'javascript:alert(1)';

    renderHeader();
    fireEvent.click(
      screen.getByRole('button', {
        name: 'component.header.copyListenModeLink',
      }),
    );

    await waitFor(() => {
      expect(mockToast).toHaveBeenCalledWith({
        title: 'component.header.copyLinkFailed',
        variant: 'destructive',
      });
    });
    expect(navigator.clipboard.writeText).not.toHaveBeenCalled();
  });

  test('shares an unpublished read-only course without publish permission', async () => {
    mockCurrentShifu.canPublish = false;
    mockCurrentShifu.readonly = true;
    mockCurrentShifu.url = '';

    renderHeader();

    const shareButton = screen.getByRole('button', {
      name: 'common.core.shareCourse',
    });
    expect(shareButton).toBeEnabled();
    expect(
      screen.getByRole('button', { name: 'component.header.publish' }),
    ).toBeDisabled();

    fireEvent.click(shareButton);
    fireEvent.click(
      within(screen.getByRole('dialog')).getByRole('button', {
        name: 'common.core.shareCourseLink',
      }),
    );

    await waitFor(() => {
      expect(navigator.clipboard.writeText).toHaveBeenCalledWith(
        expect.stringContaining(`${window.location.origin}/c/course-1`),
      );
    });
    expect(api.publishShifu).not.toHaveBeenCalled();
    expect(mockSaveMdflow).not.toHaveBeenCalled();
  });

  test('sanitizes the teacher course URL before native sharing', async () => {
    mockCurrentShifu.url =
      'https://user:secret@courses.example.test/c/course-1?lessonid=lesson-2&mode=listen&preview=true#outline';
    const nativeShare = jest.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'share', {
      configurable: true,
      value: nativeShare,
    });

    renderHeader();
    fireEvent.click(
      screen.getByRole('button', { name: 'common.core.shareCourse' }),
    );
    fireEvent.click(
      within(screen.getByRole('dialog')).getByRole('button', {
        name: 'common.core.shareCourseLink',
      }),
    );

    await waitFor(() => {
      expect(nativeShare).toHaveBeenCalledWith(
        expect.objectContaining({
          title: 'Published Course',
          url: 'https://courses.example.test/c/course-1',
        }),
      );
    });
    expect(api.publishShifu).not.toHaveBeenCalled();
  });

  test.each([
    'javascript:alert(1)',
    'not-a-url',
    '?preview=true',
    '//evil.example.test/c/another-course',
  ])(
    'falls back to the current course path when the teacher URL is unsafe: %s',
    async unsafeUrl => {
      mockCurrentShifu.url = unsafeUrl;
      const nativeShare = jest.fn().mockResolvedValue(undefined);
      Object.defineProperty(navigator, 'share', {
        configurable: true,
        value: nativeShare,
      });

      renderHeader();
      fireEvent.click(
        screen.getByRole('button', { name: 'common.core.shareCourse' }),
      );
      fireEvent.click(
        within(screen.getByRole('dialog')).getByRole('button', {
          name: 'common.core.shareCourseLink',
        }),
      );

      await waitFor(() => {
        expect(nativeShare).toHaveBeenCalledWith(
          expect.objectContaining({
            url: `${window.location.origin}/c/course-1`,
          }),
        );
      });
      expect(api.publishShifu).not.toHaveBeenCalled();
    },
  );
});
