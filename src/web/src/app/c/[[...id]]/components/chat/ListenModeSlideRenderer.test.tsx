import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import type React from 'react';
import ListenModeSlideRenderer from './ListenModeSlideRenderer';
import { mockLiveVoiceController } from '@/components/live-follow-up/live-voice-follow-up.test-support';
import {
  readListenPlaybackSpeedFromStorage,
  writeListenPlaybackSpeedToStorage,
} from './listen-playback-speed';
import {
  readListenPlaybackCheckpoint,
  writeListenPlaybackCheckpoint,
} from './listen-playback-checkpoint';
import {
  isListenLessonFeedbackPromptReady,
  shouldDelayListenFeedbackPromptForTailInteraction,
} from './lesson-feedback-prompt-state';
import type { ChatContentItem } from '@/types/chat-ui';

const mockTrackEvent = jest.fn();
const mockAttachedImages: string[] = [];
let mockImagesUploading = false;
afterEach(() => {
  mockAttachedImages.length = 0;
  mockImagesUploading = false;
});
jest.mock('@/hooks/use-learner-images', () => ({
  useLearnerImages: () => ({
    images: mockAttachedImages,
    setImages: jest.fn(),
    uploading: mockImagesUploading,
    addFiles: jest.fn(),
    imageInput: {
      images: mockAttachedImages,
      uploading: mockImagesUploading,
      onSelect: jest.fn(),
      onRemove: jest.fn(),
    },
  }),
}));

jest.mock('@/hooks/use-tracking', () => ({
  useTracking: () => ({ trackEvent: mockTrackEvent }),
}));

const mockIsLessonFeedbackInteractionContent = jest.fn(
  (content?: string) => content?.includes('lesson_feedback') ?? false,
);

jest.mock('@/components/follow-up-dictation/LessonAnswerDictation', () => ({
  LessonAnswerDictation: () => <button data-testid='answer-mic' />,
}));

it.each([undefined, 1])(
  'requires a saved anchor for restored listening answers (event %s)',
  run_event_seq => {
    render(
      <ListenModeSlideRenderer
        items={[
          {
            type: 'interaction',
            content: '?[...Your nickname]',
            element_bid: 'answer',
            isHistory: true,
            run_event_seq,
            is_marker: true,
          },
        ]}
        shifuBid='course'
        lessonId='lesson'
        mobileStyle={false}
        chatRef={createChatRef()}
      />,
    );
    const slide = getMockSlide().mock.calls.at(-1)?.[0];
    act(() => slide.onStepChange(slide.elementList[0], 0));
    expect(getMockSlide().mock.calls.at(-1)?.[0].showImageInput).toBe(true);
    expect(Boolean(screen.queryByTestId('answer-mic'))).toBe(
      run_event_seq != null,
    );
  },
);

it('adds pending images to the active listening answer and blocks sends during upload', () => {
  const url = '/api/storage/courses/learner-images/' + 'a'.repeat(32) + '.png';
  mockAttachedImages.push(url);
  const onSend = jest.fn();
  const props = {
    items: [
      {
        type: 'interaction' as const,
        content: '?[...Show your work]',
        element_bid: 'image-answer',
        is_marker: true,
      },
    ],
    mobileStyle: false,
    chatRef: createChatRef(),
    onSend,
  };
  const { rerender, unmount } = render(<ListenModeSlideRenderer {...props} />);
  const initial = getMockSlide().mock.calls.at(-1)?.[0];
  const element = initial.elementList.find(
    (item: { blockBid?: string }) => item.blockBid === 'image-answer',
  );
  act(() => initial.onStepChange(element, 0));
  const active = getMockSlide().mock.calls.at(-1)?.[0];
  expect(active.showImageInput).toBe(true);
  expect(active.imageInput.images).toEqual([url]);
  act(() =>
    active.onSend({ inputText: 'Here is my answer', images: [url] }, element),
  );
  expect(onSend).toHaveBeenCalledWith(
    { inputText: `Here is my answer\n\n![learner-image](${url})` },
    'image-answer',
  );
  onSend.mockClear();
  mockImagesUploading = true;
  rerender(
    <ListenModeSlideRenderer
      {...props}
      sectionTitle='Upload in progress'
    />,
  );
  expect(getMockSlide().mock.calls.at(-1)?.[0].imageInput.uploading).toBe(true);
  act(() =>
    getMockSlide()
      .mock.calls.at(-1)?.[0]
      .onSend({ inputText: 'Wait' }, element),
  );
  expect(onSend).not.toHaveBeenCalled();
  unmount();
  mockAttachedImages.length = 0;
  mockImagesUploading = false;
});
const mockAskBlock = jest.fn(
  ({
    element_bid,
    isExpanded,
  }: {
    element_bid?: string;
    isExpanded?: boolean;
  }) => (
    <div
      data-element-bid={element_bid ?? ''}
      data-expanded={isExpanded ? 'true' : 'false'}
      data-testid='ask-block'
    />
  ),
);
let mockSlideMountId = 0;
let mockSlideCurrentElement = { blockBid: 'content-1', type: 'content' };
let mockLanguage = 'zh-CN';

jest.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string, options?: { speed: number }) => {
      if (key === 'module.chat.listenPlaybackSpeedValue') {
        return `${options?.speed}x`;
      }
      return key;
    },
    i18n: {
      language: mockLanguage,
      resolvedLanguage: mockLanguage,
    },
  }),
}));

jest.mock('next/image', () => ({
  __esModule: true,
  default: (props: React.ImgHTMLAttributes<HTMLImageElement>) => (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      {...props}
      alt={props.alt ?? ''}
    />
  ),
}));

jest.mock('markdown-flow-ui/slide', () => {
  const ReactRuntime = jest.requireActual('react') as typeof React;
  const slideBuiltInActionClick = jest.fn();
  type SlideCustomActionContext = {
    currentElement: typeof mockSlideCurrentElement;
    currentIndex: number;
    isActive: boolean;
    setActive: (active: boolean) => void;
    toggleActive: () => void;
  };

  return {
    mockSlideBuiltInActionClick: slideBuiltInActionClick,
    Slide: jest.fn(
      (props: {
        playerClassName?: string;
        fullscreenHeader?: { content?: React.ReactNode };
        onPlayerVisibilityChange?: (visible: boolean) => void;
        onSlideProgressNavigate?: (
          element: unknown,
          targetStepIndex: number,
        ) => void;
        playerCustomActions?:
          | React.ReactNode
          | ((context: SlideCustomActionContext) => React.ReactNode);
      }) => {
        const [isActive, setIsActive] = ReactRuntime.useState(false);
        const currentElement = mockSlideCurrentElement;
        const toggleActive = ReactRuntime.useCallback(() => {
          setIsActive(currentActive => !currentActive);
        }, []);
        const slideCustomActionContext = ReactRuntime.useMemo(
          () => ({
            currentElement,
            currentIndex: 0,
            isActive,
            setActive: setIsActive,
            toggleActive,
          }),
          [currentElement, isActive, toggleActive],
        );
        const mountId = ReactRuntime.useMemo(() => {
          mockSlideMountId += 1;
          return mockSlideMountId;
        }, []);

        return (
          <div
            data-testid='mock-slide'
            data-mount-id={mountId}
          >
            <audio data-testid='slide-audio' />
            <button
              aria-hidden='true'
              aria-label='Notes'
              className='slide-player__action slide-player__action--active'
              onClick={slideBuiltInActionClick}
              tabIndex={-1}
              type='button'
            />
            <div data-testid='slide-custom-actions'>
              {typeof props.playerCustomActions === 'function'
                ? props.playerCustomActions(slideCustomActionContext)
                : props.playerCustomActions}
            </div>
          </div>
        );
      },
    ),
  };
});

const getClassTokens = (className?: string) =>
  (className ?? '').split(/\s+/).filter(Boolean);

jest.mock('./use-lesson-conversation', () => ({
  ChatContentItemType: {
    ASK: 'ask',
    CONTENT: 'content',
    ERROR: 'error',
    INTERACTION: 'interaction',
    LIKE_STATUS: 'likeStatus',
  },
}));

jest.mock('./AskBlock', () => ({
  __esModule: true,
  default: (props: { element_bid?: string; isExpanded?: boolean }) =>
    mockAskBlock(props),
}));

jest.mock('@/lib/lesson-feedback-interaction-defaults', () => ({
  lessonFeedbackInteractionDefaultValueOptions: {},
}));

jest.mock('@/lib/lesson-feedback-interaction', () => ({
  isLessonFeedbackInteractionContent: (content?: string) =>
    mockIsLessonFeedbackInteractionContent(content),
}));

jest.mock('@/lib/system-interaction', () => ({
  isSystemInteractionContent: (content?: string) =>
    content?.includes('_sys_') ?? false,
  localizeSystemInteractionContent: (
    content: string,
    translate: (key: string) => string,
  ) =>
    content.replace(
      '?[' + 'Next//_sys_next_chapter]',
      `?[${translate('server.learn.nextChapterButton')}//_sys_next_chapter]`,
    ),
}));

jest.mock('@/api/learning', () => ({
  SYS_INTERACTION_TYPE: {},
}));

jest.mock('../LearnerCourseShareButton', () => ({
  __esModule: true,
  default: ({ surface }: { surface: string }) => (
    <button
      type='button'
      data-testid='course-share-button'
      data-surface={surface}
    />
  ),
}));

const createChatRef = () =>
  ({
    current: document.createElement('div'),
  }) as React.RefObject<HTMLDivElement>;

const getMockSlide = () =>
  jest.requireMock('markdown-flow-ui/slide').Slide as jest.Mock;

const getMockSlideBuiltInActionClick = () =>
  jest.requireMock('markdown-flow-ui/slide')
    .mockSlideBuiltInActionClick as jest.Mock;

const originalRequestFullscreen = HTMLElement.prototype.requestFullscreen;

describe('ListenModeSlideRenderer', () => {
  it.each([
    { variant: 'listen' as const, previewMode: false, shouldTrack: true },
    { variant: 'listen' as const, previewMode: true, shouldTrack: false },
    { variant: 'classroom' as const, previewMode: false, shouldTrack: false },
    { variant: 'classroom' as const, previewMode: true, shouldTrack: false },
  ])(
    'tracks completion for variant=$variant preview=$previewMode only when eligible',
    ({ variant, previewMode, shouldTrack }) => {
      render(
        <ListenModeSlideRenderer
          items={[]}
          mobileStyle={false}
          chatRef={createChatRef()}
          previewMode={previewMode}
          variant={variant}
        />,
      );
      const calls = getMockSlide().mock.calls;
      const props = calls[calls.length - 1][0] as {
        onPlaceholderAccepted?: () => void;
      };
      expect(props.onPlaceholderAccepted).toEqual(expect.any(Function));
      mockTrackEvent.mockClear();
      act(() => props.onPlaceholderAccepted?.());
      expect(mockTrackEvent.mock.calls).toEqual(
        shouldTrack
          ? [
              [
                'learner_interaction_placeholder_accepted',
                { surface: 'course_listen' },
              ],
            ]
          : [],
      );
    },
  );

  it('updates completion tracking when switching between listening and classroom', () => {
    const props = { items: [], mobileStyle: false, chatRef: createChatRef() };
    const view = render(
      <ListenModeSlideRenderer
        {...props}
        variant='listen'
      />,
    );
    const acceptHint = () => {
      const calls = getMockSlide().mock.calls;
      const current = calls[calls.length - 1][0] as {
        onPlaceholderAccepted?: () => void;
      };
      expect(current.onPlaceholderAccepted).toEqual(expect.any(Function));
      act(() => current.onPlaceholderAccepted?.());
    };

    mockTrackEvent.mockClear();
    acceptHint();
    view.rerender(
      <ListenModeSlideRenderer
        {...props}
        variant='classroom'
      />,
    );
    acceptHint();
    expect(mockTrackEvent).toHaveBeenCalledTimes(1);
    view.rerender(
      <ListenModeSlideRenderer
        {...props}
        variant='listen'
      />,
    );
    acceptHint();
    expect(mockTrackEvent.mock.calls).toEqual([
      [
        'learner_interaction_placeholder_accepted',
        { surface: 'course_listen' },
      ],
      [
        'learner_interaction_placeholder_accepted',
        { surface: 'course_listen' },
      ],
    ]);
  });
  beforeEach(() => {
    window.localStorage.clear();
    mockSlideMountId = 0;
    mockSlideCurrentElement = { blockBid: 'content-1', type: 'content' };
    mockLanguage = 'zh-CN';
    getMockSlide().mockClear();
    getMockSlideBuiltInActionClick().mockClear();
    mockAskBlock.mockClear();
    mockIsLessonFeedbackInteractionContent.mockClear();
    mockTrackEvent.mockClear();
  });

  afterEach(() => {
    jest.restoreAllMocks();
    if (originalRequestFullscreen) {
      Object.defineProperty(HTMLElement.prototype, 'requestFullscreen', {
        configurable: true,
        value: originalRequestFullscreen,
      });
    } else {
      delete (HTMLElement.prototype as Partial<HTMLElement>).requestFullscreen;
    }
  });

  it('shows slide navigation and its generating state only in listen mode', () => {
    const { rerender } = render(
      <ListenModeSlideRenderer
        items={[]}
        mobileStyle={false}
        chatRef={createChatRef()}
        isGenerating
        variant='listen'
      />,
    );

    expect(getMockSlide().mock.calls.at(-1)?.[0]).toEqual(
      expect.objectContaining({
        isSlideProgressGenerating: true,
        showSlideProgress: true,
      }),
    );

    rerender(
      <ListenModeSlideRenderer
        items={[]}
        mobileStyle={false}
        chatRef={createChatRef()}
        variant='classroom'
      />,
    );

    expect(getMockSlide().mock.calls.at(-1)?.[0]).toEqual(
      expect.objectContaining({ showSlideProgress: false }),
    );
  });

  it('tracks timeline exposure and repeated navigation without sensitive fields', () => {
    mockTrackEvent.mockRejectedValueOnce(new Error('tracking unavailable'));
    render(
      <ListenModeSlideRenderer
        items={Array.from({ length: 3 }, (_, index) => ({
          type: 'content',
          content: `Slide ${index + 1}`,
          element_bid: `slide-${index + 1}`,
        }))}
        mobileStyle={false}
        chatRef={createChatRef()}
        shifuBid='course-1'
        lessonId='lesson-1'
        variant='listen'
      />,
    );

    const slideProps = getMockSlide().mock.calls.at(-1)?.[0] as {
      onSlideProgressNavigate?: (
        element: unknown,
        targetStepIndex: number,
      ) => void;
    };
    expect(mockTrackEvent).toHaveBeenCalledWith(
      'learner_listen_slide_timeline_exposed',
      {
        generated_step_count: 3,
        shifu_bid: 'course-1',
        surface: 'learner_listen',
      },
    );
    expect(() => {
      slideProps.onSlideProgressNavigate?.({}, 2);
      slideProps.onSlideProgressNavigate?.({}, 2);
    }).not.toThrow();
    expect(mockTrackEvent).toHaveBeenNthCalledWith(
      2,
      'learner_listen_slide_navigate',
      {
        generated_step_count: 3,
        shifu_bid: 'course-1',
        surface: 'learner_listen',
        target_step_index: 2,
      },
    );
    expect(mockTrackEvent).toHaveBeenNthCalledWith(
      3,
      'learner_listen_slide_navigate',
      {
        generated_step_count: 3,
        shifu_bid: 'course-1',
        surface: 'learner_listen',
        target_step_index: 2,
      },
    );
    for (const [, payload] of mockTrackEvent.mock.calls) {
      expect(payload).not.toHaveProperty('content');
      expect(payload).not.toHaveProperty('email');
      expect(payload).not.toHaveProperty('url');
      expect(payload).not.toHaveProperty('user_bid');
    }

    mockTrackEvent.mockClear();
    render(
      <ListenModeSlideRenderer
        items={[]}
        mobileStyle={false}
        chatRef={createChatRef()}
        previewMode
        shifuBid='preview-course'
        lessonId='preview-lesson'
        variant='listen'
      />,
    );
    const previewSlideProps = getMockSlide().mock.calls.at(-1)?.[0] as {
      onSlideProgressNavigate?: (
        element: unknown,
        targetStepIndex: number,
      ) => void;
    };
    previewSlideProps.onSlideProgressNavigate?.({}, 1);
    expect(mockTrackEvent).not.toHaveBeenCalled();

    render(
      <ListenModeSlideRenderer
        items={[
          {
            type: 'content',
            content: 'Only generated slide',
            element_bid: 'only-slide',
          },
        ]}
        mobileStyle={false}
        chatRef={createChatRef()}
        shifuBid='single-slide-course'
        lessonId='single-slide-lesson'
        variant='listen'
      />,
    );
    expect(mockTrackEvent).not.toHaveBeenCalled();

    render(
      <ListenModeSlideRenderer
        items={Array.from({ length: 2 }, (_, index) => ({
          type: 'content',
          content: `Unscoped slide ${index + 1}`,
          element_bid: `unscoped-slide-${index + 1}`,
        }))}
        mobileStyle={false}
        chatRef={createChatRef()}
        lessonId='unscoped-lesson'
        variant='listen'
      />,
    );
    const unscopedSlideProps = getMockSlide().mock.calls.at(-1)?.[0] as {
      onSlideProgressNavigate?: (
        element: unknown,
        targetStepIndex: number,
      ) => void;
    };
    unscopedSlideProps.onSlideProgressNavigate?.({}, 1);
    expect(mockTrackEvent).not.toHaveBeenCalled();
  });

  const renderKeyboardNavigation = (
    options: { previewMode?: boolean; variant?: 'listen' | 'classroom' } = {},
  ) => {
    render(
      <ListenModeSlideRenderer
        items={Array.from({ length: 3 }, (_, index) => ({
          type: 'content',
          content: `Slide ${index + 1}`,
          element_bid: `keyboard-slide-${index}`,
        }))}
        mobileStyle={false}
        chatRef={createChatRef()}
        shifuBid='keyboard-course'
        lessonId='keyboard-lesson'
        {...options}
      />,
    );

    const slideProps = getMockSlide().mock.calls.at(-1)?.[0] as {
      onStepChange: (element: unknown, index: number) => void;
    };
    const changeStep = (index: number) => {
      slideProps.onStepChange(
        { blockBid: `keyboard-slide-${index}`, is_marker: true },
        index,
      );
    };
    act(() => changeStep(0));
    mockTrackEvent.mockClear();
    return changeStep;
  };

  const dispatchSlideArrow = (
    key: 'ArrowUp' | 'ArrowDown',
    options: {
      consumed?: boolean;
      shiftKey?: boolean;
      target?: HTMLElement;
    } = {},
  ) => {
    const {
      consumed = true,
      shiftKey = false,
      target = document.body,
    } = options;
    const preventDefault = (event: KeyboardEvent) => event.preventDefault();
    if (consumed) {
      document.addEventListener('keydown', preventDefault);
    }
    try {
      fireEvent.keyDown(target, { key, shiftKey });
    } finally {
      document.removeEventListener('keydown', preventDefault);
    }
  };

  it('tracks each consumed vertical key that turns an adjacent generated slide', () => {
    const changeStep = renderKeyboardNavigation();

    act(() => {
      dispatchSlideArrow('ArrowDown', { consumed: false });
      changeStep(1);
    });
    expect(mockTrackEvent).not.toHaveBeenCalled();

    render(<input aria-label='Slide note' />);
    const input = screen.getByRole('textbox', { name: 'Slide note' });
    act(() => {
      dispatchSlideArrow('ArrowUp', { target: input });
      changeStep(0);
      changeStep(1);
    });
    expect(mockTrackEvent).not.toHaveBeenCalled();

    act(() => {
      dispatchSlideArrow('ArrowDown');
      changeStep(2);
      changeStep(2);
      dispatchSlideArrow('ArrowDown');
      dispatchSlideArrow('ArrowUp', { shiftKey: true });
      changeStep(1);
      dispatchSlideArrow('ArrowUp');
      changeStep(0);
    });
    expect(mockTrackEvent.mock.calls).toEqual([
      [
        'learner_listen_slide_keyboard_navigate',
        {
          shifu_bid: 'keyboard-course',
          surface: 'learner_listen',
          direction: 'next',
        },
      ],
      [
        'learner_listen_slide_keyboard_navigate',
        {
          shifu_bid: 'keyboard-course',
          surface: 'learner_listen',
          direction: 'previous',
        },
      ],
    ]);
  });

  it('discards a consumed key before a later slide change and keeps tracking fail-open', async () => {
    const changeStep = renderKeyboardNavigation();

    dispatchSlideArrow('ArrowDown');
    await act(async () => {
      await new Promise(resolve => window.setTimeout(resolve, 0));
      changeStep(1);
    });
    expect(mockTrackEvent).not.toHaveBeenCalled();

    mockTrackEvent.mockImplementationOnce(() => {
      throw new Error('tracking unavailable');
    });
    expect(() => {
      act(() => {
        dispatchSlideArrow('ArrowDown');
        changeStep(2);
      });
    }).not.toThrow();

    mockTrackEvent.mockRejectedValueOnce(new Error('tracking unavailable'));
    await act(async () => {
      dispatchSlideArrow('ArrowUp');
      changeStep(1);
    });
    expect(mockTrackEvent).toHaveBeenCalledTimes(2);
  });

  it.each([{ previewMode: true }, { variant: 'classroom' as const }])(
    'excludes keyboard navigation outside learner listen mode (%o)',
    options => {
      const changeStep = renderKeyboardNavigation(options);

      act(() => {
        dispatchSlideArrow('ArrowDown');
        changeStep(1);
      });
      expect(mockTrackEvent).not.toHaveBeenCalled();
    },
  );

  it('does not show the audio preparation text for normal loading', () => {
    render(
      <ListenModeSlideRenderer
        items={[]}
        mobileStyle={false}
        chatRef={createChatRef()}
        isLoading
      />,
    );

    expect(screen.queryByText('module.chat.thinking')).not.toBeInTheDocument();
    expect(
      screen.getByRole('status', {
        name: 'module.chat.audioLoading',
      }),
    ).toBeInTheDocument();
  });

  it('defers player startup until it has supplied the saved audio checkpoint', async () => {
    writeListenPlaybackCheckpoint(
      { courseId: 'course-1', lessonId: 'lesson-1' },
      { audioKey: 'later-stream', timeMs: 12_000 },
    );
    expect(
      readListenPlaybackCheckpoint({
        courseId: 'course-1',
        lessonId: 'lesson-1',
      }),
    ).toEqual({ audioKey: 'later-stream', timeMs: 12_000 });

    render(
      <ListenModeSlideRenderer
        items={[
          {
            type: 'content',
            content: 'Later stream',
            element_bid: 'later-stream',
            is_speakable: true,
            audioTracks: [
              {
                position: 0,
                audioUrl: '/audio/later-stream.mp3',
                isAudioStreaming: false,
              },
            ],
          },
        ]}
        mobileStyle={false}
        chatRef={createChatRef()}
        shifuBid='course-1'
        lessonId='lesson-1'
        variant='listen'
      />,
    );

    const initialSlideProps = getMockSlide().mock.calls[0]?.[0] as
      | { playerEnabled?: boolean }
      | undefined;
    expect(initialSlideProps?.playerEnabled).toBe(false);

    await waitFor(() => {
      const slideProps = getMockSlide().mock.calls.at(-1)?.[0] as
        | {
            playbackRestoreRequest?: {
              audioKey: string;
              id: number;
              timeMs: number;
            } | null;
            playerEnabled?: boolean;
          }
        | undefined;

      expect(slideProps?.playerEnabled).toBe(true);
      expect(slideProps?.playbackRestoreRequest).toEqual({
        audioKey: 'later-stream',
        id: 1,
        timeMs: 12_000,
      });
    });

    expect(mockTrackEvent).toHaveBeenCalledWith(
      'learner_listen_resume_requested',
      {
        shifu_bid: 'course-1',
        surface: 'learner_listen',
      },
    );
  });

  it('discards a checkpoint that no longer matches settled lesson audio', async () => {
    writeListenPlaybackCheckpoint(
      { courseId: 'course-1', lessonId: 'lesson-1' },
      { audioKey: 'removed-stream', timeMs: 12_000 },
    );

    const { rerender } = render(
      <ListenModeSlideRenderer
        items={[]}
        mobileStyle={false}
        chatRef={createChatRef()}
        isLoading
        shifuBid='course-1'
        lessonId='lesson-1'
        variant='listen'
      />,
    );

    await waitFor(() => {
      const slideProps = getMockSlide().mock.calls.at(-1)?.[0] as
        | { playbackRestoreRequest?: { audioKey: string } | null }
        | undefined;
      expect(slideProps?.playbackRestoreRequest?.audioKey).toBe(
        'removed-stream',
      );
    });

    rerender(
      <ListenModeSlideRenderer
        items={[
          {
            type: 'content',
            content: 'Regenerated stream',
            element_bid: 'regenerated-stream',
            is_speakable: true,
            audioTracks: [
              {
                position: 0,
                audioUrl: '/audio/regenerated-stream.mp3',
                isAudioStreaming: false,
              },
            ],
          },
        ]}
        mobileStyle={false}
        chatRef={createChatRef()}
        isLoading={false}
        shifuBid='course-1'
        lessonId='lesson-1'
        variant='listen'
      />,
    );

    await waitFor(() => {
      const slideProps = getMockSlide().mock.calls.at(-1)?.[0] as
        | {
            playbackRestoreRequest?: { audioKey: string } | null;
            playerEnabled?: boolean;
          }
        | undefined;
      expect(slideProps?.playbackRestoreRequest).toBeNull();
      expect(slideProps?.playerEnabled).toBe(true);
    });
    expect(
      readListenPlaybackCheckpoint({
        courseId: 'course-1',
        lessonId: 'lesson-1',
      }),
    ).toBeNull();
  });

  it('keeps a checkpoint while its restored history audio is being backfilled', async () => {
    writeListenPlaybackCheckpoint(
      { courseId: 'course-1', lessonId: 'lesson-1' },
      { audioKey: 'later-stream', timeMs: 12_000 },
    );

    const { rerender } = render(
      <ListenModeSlideRenderer
        items={[
          {
            type: 'content',
            content: 'Later stream',
            element_bid: 'later-stream',
            is_speakable: true,
          },
        ]}
        mobileStyle={false}
        chatRef={createChatRef()}
        isLoading={false}
        shifuBid='course-1'
        lessonId='lesson-1'
        variant='listen'
        pendingAudioBackfillElementBids={new Set(['later-stream'])}
      />,
    );

    await waitFor(() => {
      const slideProps = getMockSlide().mock.calls.at(-1)?.[0] as
        | {
            playbackRestoreRequest?: { audioKey: string } | null;
            playerEnabled?: boolean;
          }
        | undefined;
      expect(slideProps?.playbackRestoreRequest?.audioKey).toBe('later-stream');
      expect(slideProps?.playerEnabled).toBe(false);
    });
    expect(
      readListenPlaybackCheckpoint({
        courseId: 'course-1',
        lessonId: 'lesson-1',
      }),
    ).toEqual({ audioKey: 'later-stream', timeMs: 12_000 });

    rerender(
      <ListenModeSlideRenderer
        items={[
          {
            type: 'content',
            content: 'Later stream',
            element_bid: 'later-stream',
            is_speakable: true,
            audioTracks: [
              {
                position: 0,
                audioUrl: '/audio/later-stream.mp3',
                isAudioStreaming: false,
              },
            ],
          },
        ]}
        mobileStyle={false}
        chatRef={createChatRef()}
        isLoading={false}
        shifuBid='course-1'
        lessonId='lesson-1'
        variant='listen'
        pendingAudioBackfillElementBids={new Set(['later-stream'])}
      />,
    );

    await waitFor(() => {
      const slideProps = getMockSlide().mock.calls.at(-1)?.[0] as
        | {
            playbackRestoreRequest?: { audioKey: string } | null;
            playerEnabled?: boolean;
          }
        | undefined;
      expect(slideProps?.playbackRestoreRequest?.audioKey).toBe('later-stream');
      expect(slideProps?.playerEnabled).toBe(true);
    });
  });

  it('clears a checkpoint when its matching element cannot be backfilled', async () => {
    writeListenPlaybackCheckpoint(
      { courseId: 'course-1', lessonId: 'lesson-1' },
      { audioKey: 'failed-stream', timeMs: 12_000 },
    );

    render(
      <ListenModeSlideRenderer
        items={[
          {
            type: 'content',
            content: 'Failed stream',
            element_bid: 'failed-stream',
            is_speakable: true,
          },
        ]}
        mobileStyle={false}
        chatRef={createChatRef()}
        isLoading={false}
        shifuBid='course-1'
        lessonId='lesson-1'
        variant='listen'
        pendingAudioBackfillElementBids={new Set()}
      />,
    );

    await waitFor(() => {
      const slideProps = getMockSlide().mock.calls.at(-1)?.[0] as
        | {
            playbackRestoreRequest?: { audioKey: string } | null;
            playerEnabled?: boolean;
          }
        | undefined;
      expect(slideProps?.playbackRestoreRequest).toBeNull();
      expect(slideProps?.playerEnabled).toBe(true);
    });
    expect(
      readListenPlaybackCheckpoint({
        courseId: 'course-1',
        lessonId: 'lesson-1',
      }),
    ).toBeNull();
  });

  it('clears the saved checkpoint when its logical audio item completes', () => {
    writeListenPlaybackCheckpoint(
      { courseId: 'course-1', lessonId: 'lesson-1' },
      { audioKey: 'later-stream', timeMs: 12_000 },
    );

    render(
      <ListenModeSlideRenderer
        items={[]}
        mobileStyle={false}
        chatRef={createChatRef()}
        shifuBid='course-1'
        lessonId='lesson-1'
        variant='listen'
      />,
    );

    const slideProps = getMockSlide().mock.calls.at(-1)?.[0] as
      | {
          onPlaybackCheckpoint?: (checkpoint: {
            audioKey: string;
            isComplete: boolean;
            timeMs: number;
          }) => void;
        }
      | undefined;
    slideProps?.onPlaybackCheckpoint?.({
      audioKey: 'later-stream',
      isComplete: true,
      timeMs: 20_000,
    });

    expect(
      readListenPlaybackCheckpoint({
        courseId: 'course-1',
        lessonId: 'lesson-1',
      }),
    ).toBeNull();
  });

  it('does not track checkpoint restoration in preview mode', async () => {
    writeListenPlaybackCheckpoint(
      { courseId: 'course-1', lessonId: 'lesson-1' },
      { audioKey: 'later-stream', timeMs: 12_000 },
    );

    render(
      <ListenModeSlideRenderer
        items={[
          {
            type: 'content',
            content: 'Later stream',
            element_bid: 'later-stream',
            is_speakable: true,
            audioTracks: [
              {
                position: 0,
                audioUrl: '/audio/later-stream.mp3',
                isAudioStreaming: false,
              },
            ],
          },
        ]}
        mobileStyle={false}
        chatRef={createChatRef()}
        shifuBid='course-1'
        lessonId='lesson-1'
        variant='listen'
        previewMode
      />,
    );

    await waitFor(() => {
      const slideProps = getMockSlide().mock.calls.at(-1)?.[0] as
        | { playbackRestoreRequest?: { audioKey: string } | null }
        | undefined;
      expect(slideProps?.playbackRestoreRequest?.audioKey).toBe('later-stream');
    });

    expect(mockTrackEvent).not.toHaveBeenCalled();
  });

  it('relies on slide locale defaults for matching built-in copy', () => {
    render(
      <ListenModeSlideRenderer
        items={[]}
        mobileStyle={false}
        chatRef={createChatRef()}
      />,
    );

    const slideProps = getMockSlide().mock.calls[0]?.[0] as
      | {
          bufferingText?: Record<string, string>;
          fullscreenHeader?: { backAriaLabel?: string };
          interactionTexts?: Record<string, string>;
          locale?: string;
          playerTexts?: Record<string, string>;
        }
      | undefined;

    expect(slideProps?.locale).toBe('zh-CN');
    expect(slideProps?.bufferingText).toEqual({
      waitingForAudio: 'module.chat.thinking',
    });
    expect(slideProps?.interactionTexts).toEqual({
      title: 'module.chat.listenInteractionHint',
    });
    expect(slideProps?.fullscreenHeader).not.toHaveProperty('backAriaLabel');
    expect(slideProps).not.toHaveProperty('playerTexts');
  });

  it.each([
    ['listen', false],
    ['classroom', false],
    ['listen', true],
    ['classroom', true],
  ] as const)(
    'uses each interaction question as its title in %s with history %s',
    (variant, isHistory) => {
      const items: ChatContentItem[] = [
        {
          element_bid: 'first-question',
          type: 'interaction',
          content: '?[A | B]',
          isHistory,
          payload: { interaction_question: 'Q?' },
        },
        {
          element_bid: 'second-question',
          type: 'interaction',
          content: '?[C | D]',
          isHistory,
          payload: { interaction_question: 'Which example comes second?' },
        },
        {
          element_bid: 'legacy-question',
          type: 'interaction',
          content: '?[E | F]',
          isHistory,
        },
      ];
      render(
        <ListenModeSlideRenderer
          items={items}
          mobileStyle={false}
          chatRef={createChatRef()}
          variant={variant}
        />,
      );

      const getProps = () =>
        getMockSlide().mock.calls.at(-1)?.[0] as {
          elementList: Array<{
            blockBid: string;
            type: string;
            content: string;
          }>;
          interactionTexts: { title: string };
          onStepChange: (element: unknown, index: number) => void;
        };
      expect(
        getProps().elementList.every(item => item.type === 'interaction'),
      ).toBe(true);
      expect(getProps().elementList.map(item => item.content)).toEqual([
        '?[A | B]',
        '?[C | D]',
        '?[E | F]',
      ]);

      for (const [index, expectedTitle] of [
        'Q?',
        'Which example comes second?',
        'module.chat.listenInteractionHint',
        'Q?',
      ].entries()) {
        const targetIndex = index === 3 ? 0 : index;
        act(() => {
          const props = getProps();
          props.onStepChange(props.elementList[targetIndex], targetIndex);
        });
        expect(getProps().interactionTexts.title).toBe(expectedTitle);
      }
    },
  );

  it.each([
    ['Updated question', 'Updated question'],
    ['sys_user_nickname', 'module.chat.listenInteractionHint'],
    [' sys_user_language ', 'module.chat.listenInteractionHint'],
    ['sys_user_background', 'module.chat.listenInteractionHint'],
    ['sys_user_style', 'sys_user_style'],
    [
      'sys_user_language is your setting. Which language do you prefer?',
      'sys_user_language is your setting. Which language do you prefer?',
    ],
  ])(
    'updates the streamed title for question %s with the same interaction identity',
    (question, expectedTitle) => {
      const firstItem: ChatContentItem = {
        element_bid: 'streamed-question',
        type: 'interaction',
        content: '?[A | B]',
        payload: { interaction_question: 'First question' },
      };
      const chatRef = createChatRef();
      const view = render(
        <ListenModeSlideRenderer
          items={[firstItem]}
          mobileStyle={false}
          chatRef={chatRef}
        />,
      );
      const getProps = () =>
        getMockSlide().mock.calls.at(-1)?.[0] as {
          elementList: Array<{
            blockBid: string;
            interaction_question?: string;
          }>;
          interactionTexts: { title: string };
          onStepChange: (element: unknown, index: number) => void;
        };
      act(() => getProps().onStepChange(getProps().elementList[0], 0));
      expect(getProps().interactionTexts.title).toBe('First question');
      const firstElement = getProps().elementList[0];

      view.rerender(
        <ListenModeSlideRenderer
          items={[
            {
              ...firstItem,
              payload: { interaction_question: question },
            },
          ]}
          mobileStyle={false}
          chatRef={chatRef}
        />,
      );

      expect(getProps().elementList[0]).not.toBe(firstElement);
      expect(getProps().interactionTexts.title).toBe(expectedTitle);
    },
  );

  it.each(['es-ES', 'ur-PK'])(
    'marks the English guide slide as English under a %s UI',
    language => {
      mockLanguage = language;
      render(
        <ListenModeSlideRenderer
          items={[]}
          mobileStyle={false}
          chatRef={createChatRef()}
          titleLanguage='fr-FR'
          contentLanguage='en-US'
        />,
      );

      expect(getMockSlide().mock.calls[0]?.[0]).toEqual(
        expect.objectContaining({ locale: language, lang: 'en-US' }),
      );
    },
  );

  it('marks explicitly known Spanish slide content as Spanish', () => {
    mockLanguage = 'es-ES';
    render(
      <ListenModeSlideRenderer
        items={[]}
        mobileStyle={false}
        chatRef={createChatRef()}
        contentLanguage='es-ES'
      />,
    );

    expect(getMockSlide().mock.calls[0]?.[0]).toEqual(
      expect.objectContaining({ locale: 'es-ES', lang: 'es-ES' }),
    );
  });

  it('does not infer an unknown slide language from the Spanish UI', () => {
    mockLanguage = 'es-ES';
    render(
      <ListenModeSlideRenderer
        items={[]}
        mobileStyle={false}
        chatRef={createChatRef()}
      />,
    );

    expect(getMockSlide().mock.calls[0]?.[0]).toEqual(
      expect.objectContaining({ locale: 'es-ES', lang: '' }),
    );
  });

  it.each(['listen', 'classroom'] as const)(
    'keeps the course summary left and share action right in the mobile fullscreen %s header',
    variant => {
      render(
        <ListenModeSlideRenderer
          items={[]}
          mobileStyle
          chatRef={createChatRef()}
          courseName='Course one'
          sectionTitle='Lesson one'
          variant={variant}
        />,
      );

      const slideProps = getMockSlide().mock.calls[0]?.[0] as
        | { fullscreenHeader?: { content?: React.ReactNode } }
        | undefined;
      render(<>{slideProps?.fullscreenHeader?.content}</>);

      const share = screen.getByTestId('course-share-button');
      const headerRow = share.parentElement;

      expect(screen.getByText('Course one')).toBeInTheDocument();
      expect(screen.getByText('Lesson one')).toBeInTheDocument();
      expect(share).toHaveAttribute(
        'data-surface',
        'learner_mobile_fullscreen',
      );
      expect(headerRow?.lastElementChild).toBe(share);
      expect(headerRow?.firstElementChild).toContainElement(
        screen.getByText('Course one'),
      );
    },
  );

  it.each(['listen', 'classroom'] as const)(
    'marks both English guide headings in the mobile fullscreen %s header',
    variant => {
      mockLanguage = 'es-ES';
      render(
        <ListenModeSlideRenderer
          items={[]}
          mobileStyle
          chatRef={createChatRef()}
          courseName='English guide'
          sectionTitle='First lesson'
          titleLanguage='en-US'
          variant={variant}
        />,
      );

      const slideProps = getMockSlide().mock.calls[0]?.[0] as
        | { fullscreenHeader?: { content?: React.ReactNode } }
        | undefined;
      render(<div lang='es-ES'>{slideProps?.fullscreenHeader?.content}</div>);

      expect(screen.getByText('English guide')).toHaveAttribute(
        'lang',
        'en-US',
      );
      expect(screen.getByText('First lesson')).toHaveAttribute('lang', 'en-US');
    },
  );

  it.each(['listen', 'classroom'] as const)(
    'inherits the Spanish page language when the mobile fullscreen %s header has no title override',
    variant => {
      mockLanguage = 'es-ES';
      render(
        <ListenModeSlideRenderer
          items={[]}
          mobileStyle
          chatRef={createChatRef()}
          courseName='Curso de IA'
          sectionTitle='Primera lección'
          variant={variant}
        />,
      );

      const slideProps = getMockSlide().mock.calls[0]?.[0] as
        | { fullscreenHeader?: { content?: React.ReactNode } }
        | undefined;
      render(<div lang='es-ES'>{slideProps?.fullscreenHeader?.content}</div>);

      for (const heading of ['Curso de IA', 'Primera lección']) {
        const element = screen.getByText(heading);
        expect(element).not.toHaveAttribute('lang');
        expect(element.closest('[lang]')).toHaveAttribute('lang', 'es-ES');
      }
    },
  );

  it('hides the mobile fullscreen share action in preview mode', () => {
    render(
      <ListenModeSlideRenderer
        items={[]}
        mobileStyle
        chatRef={createChatRef()}
        courseName='Course preview'
        sectionTitle='Lesson preview'
        previewMode
      />,
    );

    const slideProps = getMockSlide().mock.calls[0]?.[0] as
      | { fullscreenHeader?: { content?: React.ReactNode } }
      | undefined;
    render(<>{slideProps?.fullscreenHeader?.content}</>);

    expect(screen.getByText('Course preview')).toBeInTheDocument();
    expect(screen.queryByTestId('course-share-button')).not.toBeInTheDocument();
  });

  it('passes finalized stream segments to slide with the complete url', () => {
    render(
      <ListenModeSlideRenderer
        items={[
          {
            type: 'content',
            content: 'Hello',
            element_bid: 'content-1',
            is_speakable: true,
            audioTracks: [
              {
                position: 0,
                audioUrl: '/api/storage/default/tts-audio/complete.mp3',
                isAudioStreaming: false,
                audioSegments: [
                  {
                    segmentIndex: 0,
                    audioData: 'streamed-audio',
                    durationMs: 100,
                    isFinal: true,
                    position: 0,
                  },
                ],
              },
            ],
          },
        ]}
        mobileStyle={false}
        chatRef={createChatRef()}
      />,
    );

    const slideProps = getMockSlide().mock.calls[0]?.[0] as
      | { elementList?: Array<Record<string, unknown>> }
      | undefined;
    const contentElement = slideProps?.elementList?.find(
      element => element.blockBid === 'content-1',
    );
    expect(contentElement?.audio_url).toBe(
      '/api/storage/default/tts-audio/complete.mp3',
    );
    expect(contentElement?.audio_segments).toEqual([
      expect.objectContaining({
        segment_index: 0,
        audio_data: 'streamed-audio',
        duration_ms: 100,
        is_final: true,
        position: 0,
      }),
    ]);
  });

  it('passes a stable listen player class for footer-safe positioning', () => {
    render(
      <ListenModeSlideRenderer
        items={[
          {
            type: 'content',
            content: 'Hello',
            element_bid: 'content-1',
            is_speakable: true,
          },
        ]}
        mobileStyle={false}
        chatRef={createChatRef()}
      />,
    );

    const slideProps = getMockSlide().mock.calls[0]?.[0] as
      | { playerClassName?: string }
      | undefined;

    const playerClassTokens = getClassTokens(slideProps?.playerClassName);

    expect(playerClassTokens).toContain('listen-slide-player');
    expect(playerClassTokens).not.toContain('classroom-slide-player');
  });

  it('keeps the desktop ask overlay above reserved player space when controls hide', async () => {
    const onPlayerVisibilityChange = jest.fn();
    const { container } = render(
      <ListenModeSlideRenderer
        items={[
          {
            type: 'content',
            content: 'Hello',
            element_bid: 'content-1',
            is_speakable: true,
          },
        ]}
        mobileStyle={false}
        chatRef={createChatRef()}
        onPlayerVisibilityChange={onPlayerVisibilityChange}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: 'module.chat.ask' }));

    await waitFor(() => {
      expect(screen.getByTestId('ask-block')).toHaveAttribute(
        'data-expanded',
        'true',
      );
    });

    const askOverlay = container.querySelector('.slide-ask-overlay');
    expect(askOverlay).toHaveClass('slide-ask-overlay--with-player');
    expect(askOverlay).not.toHaveClass('slide-ask-overlay--standalone');

    const slideCalls = getMockSlide().mock.calls;
    const slideProps = slideCalls[slideCalls.length - 1]?.[0] as
      | { onPlayerVisibilityChange?: (visible: boolean) => void }
      | undefined;

    act(() => {
      slideProps?.onPlayerVisibilityChange?.(false);
    });

    expect(onPlayerVisibilityChange).toHaveBeenLastCalledWith(false);
    expect(askOverlay).toHaveClass('slide-ask-overlay--with-player');
    expect(askOverlay).not.toHaveClass('slide-ask-overlay--standalone');
  });

  it('gives the mobile ask button a single accessible name', () => {
    render(
      <ListenModeSlideRenderer
        items={[
          {
            type: 'content',
            content: 'Hello',
            element_bid: 'content-1',
            is_speakable: true,
          },
        ]}
        mobileStyle={true}
        chatRef={createChatRef()}
      />,
    );

    expect(
      screen.getByRole('button', {
        name: 'module.chat.ask',
        exact: true,
      }),
    ).toBeInTheDocument();
  });

  it('keeps the mobile slide layout reserved when controls hide', () => {
    const onPlayerVisibilityChange = jest.fn();
    const { container } = render(
      <ListenModeSlideRenderer
        items={[
          {
            type: 'content',
            content: 'Hello',
            element_bid: 'content-1',
            is_speakable: true,
          },
        ]}
        mobileStyle={true}
        chatRef={createChatRef()}
        onPlayerVisibilityChange={onPlayerVisibilityChange}
      />,
    );

    const revealWrapper = container.querySelector('.listen-reveal-wrapper');
    expect(revealWrapper).toHaveClass('listen-reveal-wrapper--with-player');

    const slideCalls = getMockSlide().mock.calls;
    const slideProps = slideCalls[slideCalls.length - 1]?.[0] as
      | { onPlayerVisibilityChange?: (visible: boolean) => void }
      | undefined;

    act(() => {
      slideProps?.onPlayerVisibilityChange?.(false);
    });

    expect(onPlayerVisibilityChange).toHaveBeenLastCalledWith(false);
    expect(revealWrapper).toHaveClass('listen-reveal-wrapper--with-player');
  });

  it('does not reserve player layout for an empty disabled slide', () => {
    const { container } = render(
      <ListenModeSlideRenderer
        items={[]}
        mobileStyle={false}
        chatRef={createChatRef()}
      />,
    );

    expect(container.querySelector('.listen-reveal-wrapper')).not.toHaveClass(
      'listen-reveal-wrapper--with-player',
    );

    const slideProps = getMockSlide().mock.calls[0]?.[0] as
      | { playerEnabled?: boolean }
      | undefined;
    expect(slideProps?.playerEnabled).toBe(false);
  });

  it('delegates desktop ask activation without clicking built-in player actions', async () => {
    render(
      <ListenModeSlideRenderer
        items={[
          {
            type: 'content',
            content: 'Hello',
            element_bid: 'content-1',
            is_speakable: true,
          },
        ]}
        mobileStyle={false}
        chatRef={createChatRef()}
      />,
    );

    const askButton = screen.getByRole('button', {
      name: 'module.chat.ask',
    });
    fireEvent.click(askButton);

    await waitFor(() => {
      expect(askButton).toHaveAttribute('aria-pressed', 'true');
    });
    expect(getMockSlideBuiltInActionClick()).not.toHaveBeenCalled();
  });

  it('passes selected interaction user input to the slide during playback', () => {
    render(
      <ListenModeSlideRenderer
        items={[
          {
            type: 'content',
            content: 'Hello',
            element_bid: 'content-1',
            is_speakable: true,
          },
          {
            type: 'interaction',
            content: '?[%{{knowledge_level}} 完全不了解 | 略知一二 | 比较熟悉]',
            element_bid: 'interaction-1',
            is_renderable: false,
            user_input: '比较熟悉',
            readonly: true,
          },
        ]}
        mobileStyle={false}
        chatRef={createChatRef()}
      />,
    );

    const slideProps = getMockSlide().mock.calls[0]?.[0] as
      | { elementList?: Array<Record<string, unknown>> }
      | undefined;
    const interactionElement = slideProps?.elementList?.find(
      element => element.blockBid === 'interaction-1',
    );

    expect(interactionElement).toEqual(
      expect.objectContaining({
        type: 'interaction',
        user_input: '比较熟悉',
        readonly: false,
      }),
    );
  });

  it('keeps a resolved interaction stable when feedback narration is appended', () => {
    const chatRef = createChatRef();
    const baseItems: ChatContentItem[] = [
      {
        type: 'content',
        content: 'Hello',
        element_bid: 'content-1',
        is_speakable: true,
      },
      {
        type: 'interaction',
        content: '?[1945 年 | 1946 年 | 1947 年]',
        element_bid: 'interaction-1',
        is_renderable: false,
      },
    ];

    const { rerender } = render(
      <ListenModeSlideRenderer
        items={baseItems}
        mobileStyle={false}
        chatRef={chatRef}
      />,
    );

    rerender(
      <ListenModeSlideRenderer
        items={[
          baseItems[0],
          {
            ...baseItems[1],
            user_input: '1946 年',
          },
        ]}
        mobileStyle={false}
        chatRef={chatRef}
      />,
    );

    const resolvedSlideProps = getMockSlide().mock.calls.at(-1)?.[0] as
      | { elementList?: Array<Record<string, unknown>> }
      | undefined;
    const resolvedInteraction = resolvedSlideProps?.elementList?.find(
      element => element.blockBid === 'interaction-1',
    );

    rerender(
      <ListenModeSlideRenderer
        items={[
          baseItems[0],
          {
            ...baseItems[1],
            user_input: '1946 年',
          },
          {
            type: 'content',
            content: '答对了，继续看下一个坑。',
            element_bid: 'feedback-answer-1',
            generated_block_bid: 'feedback-generated-1',
            is_speakable: true,
            audioUrl: '/feedback.mp3',
          },
        ]}
        mobileStyle={false}
        chatRef={chatRef}
      />,
    );

    const appendedSlideProps = getMockSlide().mock.calls.at(-1)?.[0] as
      | { elementList?: Array<Record<string, unknown>> }
      | undefined;
    const appendedInteraction = appendedSlideProps?.elementList?.find(
      element => element.blockBid === 'interaction-1',
    );
    const feedbackElement = appendedSlideProps?.elementList?.find(
      element => element.blockBid === 'feedback-answer-1',
    );

    expect(appendedInteraction).toBe(resolvedInteraction);
    expect(feedbackElement).toEqual(
      expect.objectContaining({
        type: 'text',
        audio_url: '/feedback.mp3',
      }),
    );
  });

  it('keeps resolved button-and-input interactions editable and forwards reselection', () => {
    const onSend = jest.fn();
    render(
      <ListenModeSlideRenderer
        items={[
          {
            type: 'content',
            content: 'Hello',
            element_bid: 'content-1',
            is_speakable: true,
          },
          {
            type: 'interaction',
            content: '?[%{{nickname}} 老师 || 同学 || ...怎么称呼你？]',
            element_bid: 'nickname-1',
            user_input: '老师, 小王',
          },
        ]}
        mobileStyle={false}
        chatRef={createChatRef()}
        onSend={onSend}
      />,
    );

    const slideProps = getMockSlide().mock.calls[0]?.[0] as
      | {
          elementList?: Array<Record<string, unknown>>;
          onSend?: (
            content: Record<string, unknown>,
            element?: Record<string, unknown>,
          ) => void;
        }
      | undefined;
    const interactionElement = slideProps?.elementList?.find(
      element => element.blockBid === 'nickname-1',
    );

    expect(interactionElement).toEqual(
      expect.objectContaining({
        type: 'interaction',
        user_input: '老师, 小王',
        readonly: false,
      }),
    );

    act(() => {
      slideProps?.onSend?.(
        {
          variableName: 'nickname',
          selectedValues: ['同学'],
          inputText: '小李',
        },
        interactionElement,
      );
    });

    expect(onSend).toHaveBeenCalledWith(
      {
        variableName: 'nickname',
        selectedValues: ['同学'],
        inputText: '小李',
      },
      'nickname-1',
    );
  });

  it('keeps resolved interactions visually locked while output is in progress', () => {
    const onSend = jest.fn();
    render(
      <ListenModeSlideRenderer
        items={[
          {
            type: 'content',
            content: 'Hello',
            element_bid: 'content-1',
            is_speakable: true,
          },
          {
            type: 'interaction',
            content: '?[%{{nickname}} 老师 || 同学 || ...怎么称呼你？]',
            element_bid: 'nickname-1',
            user_input: '老师, 小王',
          },
        ]}
        mobileStyle={false}
        chatRef={createChatRef()}
        onSend={onSend}
        disableInteractionEdits={true}
      />,
    );

    const slideProps = getMockSlide().mock.calls[0]?.[0] as
      | {
          elementList?: Array<Record<string, unknown>>;
          onSend?: (
            content: Record<string, unknown>,
            element?: Record<string, unknown>,
          ) => void;
        }
      | undefined;
    const interactionElement = slideProps?.elementList?.find(
      element => element.blockBid === 'nickname-1',
    );

    expect(interactionElement).toEqual(
      expect.objectContaining({
        type: 'interaction',
        user_input: '老师, 小王',
        readonly: true,
      }),
    );

    act(() => {
      slideProps?.onSend?.(
        {
          variableName: 'nickname',
          selectedValues: ['同学'],
          inputText: '小李',
        },
        interactionElement,
      );
    });

    expect(onSend).not.toHaveBeenCalled();
  });

  it('passes a variable-free ellipsis interaction through to the slide unchanged', () => {
    // markdown-flow-ui >= 0.2.8 (remark-flow >= 1.2.0) parses variable-free
    // text-input interactions natively; no host-side rewrite is needed.
    const onSend = jest.fn();
    render(
      <ListenModeSlideRenderer
        items={[
          {
            type: 'content',
            content: 'Hello',
            element_bid: 'content-1',
            is_speakable: true,
          },
          {
            type: 'interaction',
            content: '?[...你叫什么名字]',
            element_bid: 'anonymous-input',
            user_input: '小明',
          },
        ]}
        mobileStyle={false}
        chatRef={createChatRef()}
        onSend={onSend}
      />,
    );

    const slideProps = getMockSlide().mock.calls[0]?.[0] as
      | {
          elementList?: Array<Record<string, unknown>>;
          onSend?: (
            content: Record<string, unknown>,
            element?: Record<string, unknown>,
          ) => void;
        }
      | undefined;
    const interactionElement = slideProps?.elementList?.find(
      element => element.blockBid === 'anonymous-input',
    );

    expect(interactionElement).toEqual(
      expect.objectContaining({
        content: '?[...你叫什么名字]',
        user_input: '小明',
      }),
    );

    act(() => {
      slideProps?.onSend?.(
        { variableName: '', inputText: '小红' },
        interactionElement,
      );
    });

    expect(onSend).toHaveBeenCalledWith(
      { variableName: '', inputText: '小红' },
      'anonymous-input',
    );
  });

  it('keeps the next lesson system interaction clickable when lesson feedback follows', () => {
    render(
      <ListenModeSlideRenderer
        items={[
          {
            type: 'content',
            content: 'Finished lesson',
            element_bid: 'content-1',
            is_speakable: true,
          },
          {
            type: 'interaction',
            content: '?[下一节//_sys_next_chapter]',
            element_bid: 'next-lesson',
            is_renderable: false,
            user_input: 'stale-system-value',
          },
          {
            type: 'interaction',
            content: '?[%{{lesson_feedback}} lesson_feedback]',
            element_bid: 'lesson-feedback',
            is_renderable: false,
          },
        ]}
        mobileStyle={false}
        chatRef={createChatRef()}
      />,
    );

    const slideProps = getMockSlide().mock.calls[0]?.[0] as
      | { elementList?: Array<Record<string, unknown>> }
      | undefined;
    const nextLessonElement = slideProps?.elementList?.find(
      element => element.blockBid === 'next-lesson',
    );

    expect(nextLessonElement).toEqual(
      expect.objectContaining({
        type: 'interaction',
        readonly: false,
        user_input: '',
      }),
    );
  });

  it('pauses listen playback when the regenerate confirm dialog is open', () => {
    const container = document.createElement('div');
    const audio = document.createElement('audio');
    const pauseSpy = jest.spyOn(audio, 'pause').mockImplementation(() => {});
    Object.defineProperty(audio, 'paused', {
      configurable: true,
      get: () => false,
    });
    container.append(audio);

    render(
      <ListenModeSlideRenderer
        items={[]}
        mobileStyle={false}
        chatRef={{ current: container }}
        pausePlaybackWhen={true}
      />,
    );

    expect(pauseSpy).toHaveBeenCalled();
  });

  it('refreshes the empty title placeholder when the section title changes', () => {
    // The placeholder renders its title inside a React node and always carries
    // the same blockBid, so the slide reuse cache used to hand back the previous
    // lesson's placeholder after switching lessons.
    const { rerender } = render(
      <ListenModeSlideRenderer
        items={[]}
        mobileStyle={false}
        chatRef={createChatRef()}
        sectionTitle='First lesson'
      />,
    );

    rerender(
      <ListenModeSlideRenderer
        items={[]}
        mobileStyle={false}
        chatRef={createChatRef()}
        sectionTitle='Second lesson'
      />,
    );

    const slideCalls = getMockSlide().mock.calls;
    const latestSlideProps = slideCalls[slideCalls.length - 1]?.[0] as
      | { elementList?: Array<Record<string, unknown>> }
      | undefined;

    const { unmount } = render(
      latestSlideProps?.elementList?.[0]?.content as React.ReactElement,
    );
    expect(screen.getByText('Second lesson')).toBeInTheDocument();
    expect(screen.queryByText('First lesson')).not.toBeInTheDocument();
    unmount();
  });

  it('shows classroom paging tips on the empty title placeholder', () => {
    render(
      <ListenModeSlideRenderer
        variant='classroom'
        items={[]}
        mobileStyle={false}
        chatRef={createChatRef()}
        sectionTitle='Section title'
      />,
    );

    const classroomSlideProps = getMockSlide().mock.calls[0]?.[0] as
      | {
          elementList?: Array<Record<string, unknown>>;
          playerEnabled?: boolean;
        }
      | undefined;
    expect(classroomSlideProps?.elementList?.[0]?.blockBid).toBe('empty-ppt');
    expect(classroomSlideProps?.playerEnabled).toBe(false);

    const { unmount: unmountClassroomPlaceholder } = render(
      classroomSlideProps?.elementList?.[0]?.content as React.ReactElement,
    );
    expect(screen.getByText('Section title')).toBeInTheDocument();
    expect(
      screen.getByText('module.chat.classroomTitlePlaceholderTips'),
    ).toBeInTheDocument();
    unmountClassroomPlaceholder();
  });

  it('does not prepend the classroom title placeholder once a slide is available', () => {
    render(
      <ListenModeSlideRenderer
        variant='classroom'
        items={[
          {
            type: 'content',
            content: '<section>First slide</section>',
            element_bid: 'first-slide',
            element_type: 'html',
            is_speakable: true,
          },
        ]}
        mobileStyle={false}
        chatRef={createChatRef()}
        sectionTitle='Section title'
      />,
    );

    const classroomSlideProps = getMockSlide().mock.calls[0]?.[0] as
      | { elementList?: Array<Record<string, unknown>> }
      | undefined;
    expect(classroomSlideProps?.elementList).toHaveLength(1);
    expect(classroomSlideProps?.elementList?.[0]?.blockBid).toBe('first-slide');
  });

  it('keeps listen leading text placeholder without classroom tips', () => {
    const items: ChatContentItem[] = [
      {
        type: 'content',
        content: 'Opening narration',
        element_bid: 'intro-text',
        element_type: 'text',
        is_speakable: true,
      },
      {
        type: 'content',
        content: '<section>First slide</section>',
        element_bid: 'first-slide',
        element_type: 'html',
        is_speakable: true,
      },
    ];

    render(
      <ListenModeSlideRenderer
        items={items}
        mobileStyle={false}
        chatRef={createChatRef()}
        sectionTitle='Section title'
      />,
    );

    const listenSlideProps = getMockSlide().mock.calls[0]?.[0] as
      | { elementList?: Array<Record<string, unknown>> }
      | undefined;
    expect(listenSlideProps?.elementList?.[0]?.blockBid).toBe('empty-ppt');
    const { unmount: unmountListenPlaceholder } = render(
      listenSlideProps?.elementList?.[0]?.content as React.ReactElement,
    );
    expect(
      screen.queryByText('module.chat.classroomTitlePlaceholderTips'),
    ).not.toBeInTheDocument();
    unmountListenPlaceholder();
  });

  it('omits audio data and disables loading overlay in classroom mode', async () => {
    const requestFullscreen = jest
      .fn()
      .mockRejectedValue(new Error('fullscreen blocked'));
    Object.defineProperty(HTMLElement.prototype, 'requestFullscreen', {
      configurable: true,
      value: requestFullscreen,
    });
    const liveVoice = mockLiveVoiceController();

    render(
      <ListenModeSlideRenderer
        variant='classroom'
        followUpMode='disabled'
        liveVoice={liveVoice}
        items={[
          {
            type: 'content',
            content: 'Slide',
            element_bid: 'content-1',
            element_type: 'html',
            is_speakable: true,
            audio_url: '/tts.mp3',
            audio_segments: [
              {
                segment_index: 0,
                audio_data: 'abc',
                duration_ms: 100,
                is_final: true,
              },
            ],
            payload: {
              audio: {
                subtitle_cues: [
                  {
                    text: 'caption',
                    start_ms: 0,
                    end_ms: 100,
                  },
                ],
              },
            },
            ask_list: [
              {
                type: 'ask',
                content: '',
                element_bid: 'ask-1',
                anchor_element_bid: 'content-1',
              } as ChatContentItem & { anchor_element_bid: string },
            ],
          },
        ]}
        mobileStyle={false}
        chatRef={createChatRef()}
      />,
    );

    const slideProps = getMockSlide().mock.calls[0]?.[0] as
      | {
          elementList?: Array<Record<string, unknown>>;
          playerCustomActions?: unknown;
          playerClassName?: string;
          className?: string;
          disableLoadingOverlay?: boolean;
          playerEnabled?: boolean;
          locale?: string;
        }
      | undefined;
    const contentElement = slideProps?.elementList?.find(
      element => element.blockBid === 'content-1',
    );

    expect(contentElement).toEqual(
      expect.objectContaining({
        is_speakable: true,
        ask_list: expect.arrayContaining([
          expect.objectContaining({
            element_bid: 'ask-1',
          }),
        ]),
      }),
    );
    expect(contentElement).not.toHaveProperty('audio_url');
    expect(contentElement).not.toHaveProperty('audio_segments');
    expect(contentElement).not.toHaveProperty('subtitle_cues');
    expect(contentElement).not.toHaveProperty('is_audio_streaming');
    expect(contentElement).not.toHaveProperty('isAudioStreaming');
    expect(slideProps?.playerCustomActions).toBeNull();
    expect(slideProps?.disableLoadingOverlay).toBe(true);
    expect(slideProps?.playerEnabled).toBe(true);
    expect(slideProps?.locale).toBe('zh-CN');
    const playerClassTokens = getClassTokens(slideProps?.playerClassName);

    expect(playerClassTokens).toContain('classroom-slide-player');
    expect(playerClassTokens).not.toContain('listen-slide-player');
    expect(slideProps?.className ?? '').toContain('listen-slide-root');
    expect(slideProps?.className ?? '').not.toContain('classroom-slide-root');
    expect(
      screen.getByTestId('mock-slide').closest('.listen-reveal-wrapper'),
    ).toHaveClass('listen-reveal-wrapper--classroom');
    expect(
      screen.queryByRole('button', {
        name: 'module.chat.listenPlaybackSpeedAriaLabel',
      }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: 'module.chat.ask' }),
    ).not.toBeInTheDocument();
    expect(screen.queryByTestId('ask-block')).not.toBeInTheDocument();
    expect(liveVoice.start).not.toHaveBeenCalled();

    const fullscreenButton = await screen.findByRole('button', {
      name: 'module.chat.classroomEnterFullscreen',
    });
    expect(requestFullscreen).not.toHaveBeenCalled();

    fireEvent.click(fullscreenButton);

    await waitFor(() => {
      expect(requestFullscreen).toHaveBeenCalledTimes(1);
    });
  });

  it('maps classroom vertical page shortcuts to slide player navigation shortcuts', () => {
    const forwardedKeys: string[] = [];
    const handleForwardedShortcut = (event: KeyboardEvent) => {
      if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
        forwardedKeys.push(event.key);
      }
    };
    document.addEventListener('keydown', handleForwardedShortcut);

    try {
      render(
        <ListenModeSlideRenderer
          variant='classroom'
          items={[
            {
              type: 'content',
              content: 'Slide',
              element_bid: 'content-1',
              is_speakable: true,
            },
          ]}
          mobileStyle={false}
          chatRef={createChatRef()}
        />,
      );

      fireEvent.keyDown(document, { key: 'ArrowDown' });
      fireEvent.keyDown(document, { key: 'PageUp' });

      expect(forwardedKeys).toEqual(['ArrowRight', 'ArrowLeft']);
    } finally {
      document.removeEventListener('keydown', handleForwardedShortcut);
    }
  });

  it('lets page keys scroll the compact classroom catalog and restores slide shortcuts after it closes', () => {
    const observedKeys: string[] = [];
    const handleKeyDown = (event: KeyboardEvent) => {
      observedKeys.push(event.key);
    };
    document.addEventListener('keydown', handleKeyDown);

    const dispatchPageKey = (key: 'PageUp' | 'PageDown') => {
      const event = new KeyboardEvent('keydown', {
        bubbles: true,
        cancelable: true,
        key,
      });
      document.dispatchEvent(event);
      return event;
    };
    const items = [
      {
        type: 'content' as const,
        content: 'Slide',
        element_bid: 'content-1',
        is_speakable: true,
      },
    ];
    const chatRef = createChatRef();

    try {
      const { rerender } = render(
        <ListenModeSlideRenderer
          variant='classroom'
          items={items}
          mobileStyle={true}
          isNavOpen={true}
          chatRef={chatRef}
        />,
      );

      const pageDownWhileOpen = dispatchPageKey('PageDown');
      const pageUpWhileOpen = dispatchPageKey('PageUp');

      expect({
        pageDownCanceled: pageDownWhileOpen.defaultPrevented,
        pageUpCanceled: pageUpWhileOpen.defaultPrevented,
        observedKeys: [...observedKeys],
      }).toEqual({
        pageDownCanceled: false,
        pageUpCanceled: false,
        observedKeys: ['PageDown', 'PageUp'],
      });

      observedKeys.length = 0;
      rerender(
        <ListenModeSlideRenderer
          variant='classroom'
          items={items}
          mobileStyle={true}
          isNavOpen={false}
          chatRef={chatRef}
        />,
      );

      const pageDownAfterClose = dispatchPageKey('PageDown');
      const pageUpAfterClose = dispatchPageKey('PageUp');

      expect({
        pageDownCanceled: pageDownAfterClose.defaultPrevented,
        pageUpCanceled: pageUpAfterClose.defaultPrevented,
        observedKeys: [...observedKeys],
      }).toEqual({
        pageDownCanceled: true,
        pageUpCanceled: true,
        observedKeys: ['ArrowRight', 'ArrowLeft'],
      });

      observedKeys.length = 0;
      rerender(
        <ListenModeSlideRenderer
          variant='classroom'
          items={items}
          mobileStyle={false}
          isNavOpen={true}
          chatRef={chatRef}
        />,
      );

      const desktopPageDown = dispatchPageKey('PageDown');

      expect({
        canceled: desktopPageDown.defaultPrevented,
        observedKeys: [...observedKeys],
      }).toEqual({
        canceled: true,
        observedKeys: ['ArrowRight'],
      });
    } finally {
      document.removeEventListener('keydown', handleKeyDown);
    }
  });

  it('keeps the classroom fullscreen entry aligned to the slide corner in preview', async () => {
    render(
      <ListenModeSlideRenderer
        variant='classroom'
        previewMode={true}
        items={[
          {
            type: 'content',
            content: 'Slide',
            element_bid: 'content-1',
            is_speakable: true,
          },
        ]}
        mobileStyle={false}
        chatRef={createChatRef()}
      />,
    );

    expect(
      await screen.findByRole('button', {
        name: 'module.chat.classroomEnterFullscreen',
      }),
    ).not.toHaveClass('classroom-fullscreen-button--preview');
  });

  it('maps classroom space shortcuts to next slide without bubbling the original space key', () => {
    const observedKeys: string[] = [];
    const handleKeyDown = (event: KeyboardEvent) => {
      observedKeys.push(event.key);
    };
    document.addEventListener('keydown', handleKeyDown);

    try {
      render(
        <ListenModeSlideRenderer
          variant='classroom'
          items={[
            {
              type: 'content',
              content: 'Slide',
              element_bid: 'content-1',
              is_speakable: true,
            },
          ]}
          mobileStyle={false}
          chatRef={createChatRef()}
        />,
      );

      fireEvent.keyDown(document, { code: 'Space', key: ' ' });

      expect(observedKeys).toEqual(['ArrowRight']);
    } finally {
      document.removeEventListener('keydown', handleKeyDown);
    }
  });

  it('does not map space shortcuts outside classroom mode', () => {
    const forwardedKeys: string[] = [];
    const handleForwardedShortcut = (event: KeyboardEvent) => {
      if (event.key === 'ArrowRight') {
        forwardedKeys.push(event.key);
      }
    };
    document.addEventListener('keydown', handleForwardedShortcut);

    try {
      render(
        <ListenModeSlideRenderer
          variant='listen'
          items={[
            {
              type: 'content',
              content: 'Slide',
              element_bid: 'content-1',
              is_speakable: true,
            },
          ]}
          mobileStyle={false}
          chatRef={createChatRef()}
        />,
      );

      fireEvent.keyDown(document, { code: 'Space', key: ' ' });

      expect(forwardedKeys).toEqual([]);
    } finally {
      document.removeEventListener('keydown', handleForwardedShortcut);
    }
  });

  it('does not map classroom space shortcuts from native interactive targets', async () => {
    const forwardedKeys: string[] = [];
    const handleForwardedShortcut = (event: KeyboardEvent) => {
      if (event.key === 'ArrowRight') {
        forwardedKeys.push(event.key);
      }
    };
    document.addEventListener('keydown', handleForwardedShortcut);

    try {
      render(
        <ListenModeSlideRenderer
          variant='classroom'
          items={[
            {
              type: 'content',
              content: 'Slide',
              element_bid: 'content-1',
              is_speakable: true,
            },
          ]}
          mobileStyle={false}
          chatRef={createChatRef()}
        />,
      );

      fireEvent.keyDown(
        await screen.findByRole('button', {
          name: 'module.chat.classroomEnterFullscreen',
        }),
        { code: 'Space', key: ' ' },
      );

      const input = document.createElement('input');
      document.body.append(input);
      try {
        fireEvent.keyDown(input, { code: 'Space', key: ' ' });
      } finally {
        input.remove();
      }

      expect(forwardedKeys).toEqual([]);
    } finally {
      document.removeEventListener('keydown', handleForwardedShortcut);
    }
  });

  it('keeps the mobile ask block mounted and collapsed after closing the listen panel', async () => {
    render(
      <ListenModeSlideRenderer
        items={[
          {
            type: 'content',
            content: 'Hello',
            element_bid: 'content-1',
            is_speakable: true,
          },
        ]}
        mobileStyle={true}
        chatRef={createChatRef()}
      />,
    );

    const askButton = screen.getByText('module.chat.ask').closest('button');

    expect(askButton).toBeTruthy();
    await act(async () => {
      fireEvent.click(askButton as HTMLButtonElement);
    });
    expect(askButton).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByTestId('ask-block')).toHaveAttribute(
      'data-expanded',
      'true',
    );

    await act(async () => {
      fireEvent.click(askButton as HTMLButtonElement);
    });
    expect(askButton).toHaveAttribute('aria-pressed', 'false');
    expect(screen.getByTestId('ask-block')).toHaveAttribute(
      'data-expanded',
      'false',
    );
    expect(screen.getByTestId('ask-block')).toHaveAttribute(
      'data-element-bid',
      'content-1',
    );
  });

  it('hides listen-mode follow-up entries when configured Live is unavailable', () => {
    const liveVoice = mockLiveVoiceController();
    const items = [
      {
        type: 'content' as const,
        content: 'Hello',
        element_bid: 'content-1',
        is_speakable: true,
      },
    ];
    const { rerender } = render(
      <ListenModeSlideRenderer
        items={items}
        mobileStyle={false}
        chatRef={createChatRef()}
        followUpMode='disabled'
        liveVoice={liveVoice}
      />,
    );

    expect(
      screen.queryByRole('button', { name: 'module.chat.ask' }),
    ).not.toBeInTheDocument();
    expect(screen.queryByTestId('ask-block')).not.toBeInTheDocument();

    rerender(
      <ListenModeSlideRenderer
        items={items}
        mobileStyle={true}
        chatRef={createChatRef()}
        followUpMode='disabled'
        liveVoice={liveVoice}
      />,
    );

    expect(
      screen.queryByRole('button', { name: 'module.chat.ask' }),
    ).not.toBeInTheDocument();
    expect(screen.queryByTestId('ask-block')).not.toBeInTheDocument();
    expect(liveVoice.start).not.toHaveBeenCalled();
  });

  it.each([
    [0, true],
    [undefined, false],
  ] as const)(
    'opens Ask with dictation only for saved feedback (event %s)',
    async (sequence, available) => {
      mockSlideCurrentElement = { blockBid: 'feedback', type: 'text' };
      render(
        <ListenModeSlideRenderer
          items={[
            {
              type: 'content',
              element_type: 'text',
              content: 'Review your answer.',
              element_bid: 'feedback',
              parent_element_bid: 'exercise',
              isHistory: true,
              run_event_seq: sequence,
              is_speakable: true,
              is_marker: true,
            },
          ]}
          mobileStyle={false}
          chatRef={createChatRef()}
        />,
      );
      fireEvent.click(
        await screen.findByRole('button', { name: 'module.chat.ask' }),
      );
      await waitFor(() =>
        expect(mockAskBlock).toHaveBeenLastCalledWith(
          expect.objectContaining({
            element_bid: 'feedback',
            isExpanded: true,
            hasDictationAnchor: available,
          }),
        ),
      );
    },
  );

  it.each([false, true])(
    'opens the original AskBlock for Live without connecting (mobile=%s)',
    async mobileStyle => {
      const liveVoice = mockLiveVoiceController();
      render(
        <ListenModeSlideRenderer
          items={[
            {
              type: 'content',
              content: 'Hello',
              element_bid: 'content-1',
              is_speakable: true,
            },
          ]}
          mobileStyle={mobileStyle}
          chatRef={createChatRef()}
          followUpMode='live_voice'
          liveVoice={liveVoice}
        />,
      );
      const askButton = mobileStyle
        ? (await screen.findByText('module.chat.ask')).closest('button')!
        : await screen.findByRole('button', { name: 'module.chat.ask' });
      fireEvent.click(askButton);
      await waitFor(() =>
        expect(screen.getByTestId('ask-block')).toHaveAttribute(
          'data-expanded',
          'true',
        ),
      );
      expect(screen.getAllByTestId('ask-block')).toHaveLength(1);
      expect(mockAskBlock).toHaveBeenLastCalledWith(
        expect.objectContaining({
          followUpMode: 'live_voice',
          liveVoice,
          liveVoiceSurface: 'listen_player',
          element_bid: 'content-1',
        }),
      );
      expect(liveVoice.start).not.toHaveBeenCalled();
      expect(liveVoice.startMicrophone).not.toHaveBeenCalled();
      // The original slide custom-action contract owns audio intent, not the
      // Live transport state. Ending Live must not disable this pause policy.
      expect(getMockSlide().mock.calls.at(-1)?.[0]).toMatchObject({
        playerCustomActionPauseOnActive: true,
      });
      fireEvent.click(askButton);
      await waitFor(() =>
        expect(screen.getByTestId('ask-block')).toHaveAttribute(
          'data-expanded',
          'false',
        ),
      );
    },
  );

  it.each([
    [false, false],
    [false, true],
    [true, false],
    [true, true],
  ])(
    'ends the previous Live anchor when a different slide is shown (mobile=%s, collapsed=%s)',
    async (mobileStyle, collapseBeforeChange) => {
      const liveVoice = mockLiveVoiceController({
        anchorElementBid: 'content-1',
        open: !collapseBeforeChange,
        paused: collapseBeforeChange,
        state: 'listening',
      });
      const items: ChatContentItem[] = [
        {
          type: 'content',
          content: 'First slide',
          element_bid: 'content-1',
          is_speakable: true,
        },
        {
          type: 'content',
          content: 'Second slide',
          element_bid: 'content-2',
          is_speakable: true,
        },
      ];
      const chatRef = createChatRef();
      const renderSlide = () => (
        <ListenModeSlideRenderer
          items={[...items]}
          mobileStyle={mobileStyle}
          chatRef={chatRef}
          followUpMode='live_voice'
          liveVoice={liveVoice}
        />
      );
      const { rerender } = render(renderSlide());
      const askButton = mobileStyle
        ? (await screen.findByText('module.chat.ask')).closest('button')!
        : await screen.findByRole('button', { name: 'module.chat.ask' });
      fireEvent.click(askButton);
      await waitFor(() =>
        expect(screen.getByTestId('ask-block')).toHaveAttribute(
          'data-element-bid',
          'content-1',
        ),
      );
      expect(liveVoice.close).not.toHaveBeenCalled();
      if (collapseBeforeChange) {
        fireEvent.click(askButton);
        await waitFor(() =>
          expect(screen.getByTestId('ask-block')).toHaveAttribute(
            'data-expanded',
            'false',
          ),
        );
        expect(liveVoice.close).not.toHaveBeenCalled();
      }

      mockSlideCurrentElement = { blockBid: 'content-2', type: 'content' };
      rerender(renderSlide());
      if (collapseBeforeChange) {
        // Advancing while collapsed keeps the hidden panel on its old anchor.
        expect(screen.getByTestId('ask-block')).toHaveAttribute(
          'data-element-bid',
          'content-1',
        );
        expect(liveVoice.close).not.toHaveBeenCalled();
        fireEvent.click(askButton);
      }
      await waitFor(() =>
        expect(screen.getByTestId('ask-block')).toHaveAttribute(
          'data-element-bid',
          'content-2',
        ),
      );
      expect(liveVoice.close).toHaveBeenCalledTimes(1);
      expect(liveVoice.start).not.toHaveBeenCalled();
      expect(liveVoice.startMicrophone).not.toHaveBeenCalled();
      expect(liveVoice.sendText).not.toHaveBeenCalled();
    },
  );

  it('applies the stored course playback speed to slide audio', async () => {
    writeListenPlaybackSpeedToStorage('course-1', 1.5);

    render(
      <ListenModeSlideRenderer
        items={[
          {
            type: 'content',
            content: 'Hello',
            element_bid: 'content-1',
            is_speakable: true,
          },
        ]}
        mobileStyle={false}
        chatRef={createChatRef()}
        shifuBid='course-1'
      />,
    );

    const audioElement = screen.getByTestId('slide-audio') as HTMLAudioElement;

    await waitFor(() => {
      expect(audioElement.defaultPlaybackRate).toBe(1.5);
      expect(audioElement.playbackRate).toBe(1.5);
    });
  });

  it('renders the current playback speed as text in the trigger control', () => {
    writeListenPlaybackSpeedToStorage('course-1', 2);

    render(
      <ListenModeSlideRenderer
        items={[
          {
            type: 'content',
            content: 'Hello',
            element_bid: 'content-1',
            is_speakable: true,
          },
        ]}
        mobileStyle={false}
        chatRef={createChatRef()}
        shifuBid='course-1'
      />,
    );

    const speedButton = screen.getByRole('button', {
      name: 'module.chat.listenPlaybackSpeedAriaLabel',
    });

    expect(speedButton).toHaveTextContent('2x');
    expect(speedButton.querySelector('img')).not.toBeInTheDocument();
  });

  it('renders playback speed options as text labels', async () => {
    render(
      <ListenModeSlideRenderer
        items={[
          {
            type: 'content',
            content: 'Hello',
            element_bid: 'content-1',
            is_speakable: true,
          },
        ]}
        mobileStyle={false}
        chatRef={createChatRef()}
        shifuBid='course-1'
      />,
    );

    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.chat.listenPlaybackSpeedAriaLabel',
      }),
    );

    for (const label of ['0.75x', '1x', '1.25x', '1.5x', '2x']) {
      const option = await screen.findByRole('radio', { name: label });

      expect(option).toHaveTextContent(label);
      expect(option.querySelector('img')).not.toBeInTheDocument();
    }
  });

  it('updates current audio and local storage when selecting another playback speed', async () => {
    render(
      <ListenModeSlideRenderer
        items={[
          {
            type: 'content',
            content: 'Hello',
            element_bid: 'content-1',
            is_speakable: true,
          },
        ]}
        mobileStyle={false}
        chatRef={createChatRef()}
        shifuBid='course-1'
      />,
    );

    const audioElement = screen.getByTestId('slide-audio') as HTMLAudioElement;

    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.chat.listenPlaybackSpeedAriaLabel',
      }),
    );
    fireEvent.click(await screen.findByRole('radio', { name: '2x' }));

    await waitFor(() => {
      expect(audioElement.defaultPlaybackRate).toBe(2);
      expect(audioElement.playbackRate).toBe(2);
      expect(readListenPlaybackSpeedFromStorage('course-1')).toBe(2);
    });
  });

  it('keeps the current course playback speed for audio created after slide changes', async () => {
    writeListenPlaybackSpeedToStorage('course-1', 1.25);

    render(
      <ListenModeSlideRenderer
        items={[
          {
            type: 'content',
            content: 'Hello',
            element_bid: 'content-1',
            is_speakable: true,
          },
        ]}
        mobileStyle={false}
        chatRef={createChatRef()}
        shifuBid='course-1'
      />,
    );

    const newAudioElement = document.createElement('audio');
    await act(async () => {
      screen.getByTestId('mock-slide').appendChild(newAudioElement);
    });

    await waitFor(() => {
      expect(newAudioElement.defaultPlaybackRate).toBe(1.25);
      expect(newAudioElement.playbackRate).toBe(1.25);
    });
  });

  it('refreshes mobile interaction elements on viewport orientation changes without remounting the slide', async () => {
    Object.defineProperty(window, 'innerWidth', {
      configurable: true,
      value: 390,
    });
    Object.defineProperty(window, 'innerHeight', {
      configurable: true,
      value: 844,
    });

    render(
      <ListenModeSlideRenderer
        items={[
          {
            type: 'content',
            content: 'Slide',
            element_bid: 'content-1',
            element_type: 'html',
          },
          {
            type: 'interaction',
            content: '?[A | B]',
            element_bid: 'interaction-1',
          },
        ]}
        mobileStyle={true}
        chatRef={createChatRef()}
        lessonId='lesson-1'
      />,
    );

    const initialSlideProps = getMockSlide().mock.calls.at(-1)?.[0] as
      | {
          elementList?: Array<{ type?: string; content?: unknown }>;
        }
      | undefined;
    const initialInteractionElement = initialSlideProps?.elementList?.find(
      element => element.type === 'interaction',
    );
    const initialMountId = screen
      .getByTestId('mock-slide')
      .getAttribute('data-mount-id');

    Object.defineProperty(window, 'innerWidth', {
      configurable: true,
      value: 844,
    });
    Object.defineProperty(window, 'innerHeight', {
      configurable: true,
      value: 390,
    });

    act(() => {
      window.dispatchEvent(new Event('orientationchange'));
    });

    await waitFor(() => {
      const nextSlideProps = getMockSlide().mock.calls.at(-1)?.[0] as
        | {
            elementList?: Array<{ type?: string; content?: unknown }>;
          }
        | undefined;
      const nextInteractionElement = nextSlideProps?.elementList?.find(
        element => element.type === 'interaction',
      );

      expect(screen.getByTestId('mock-slide')).toHaveAttribute(
        'data-mount-id',
        initialMountId ?? '',
      );
      expect(nextInteractionElement).not.toBe(initialInteractionElement);
      expect(nextInteractionElement?.content).toBe('?[A | B]');
    });
  });

  it('refreshes mobile interaction elements when orientation events fire before viewport dimensions settle', async () => {
    Object.defineProperty(window, 'innerWidth', {
      configurable: true,
      value: 390,
    });
    Object.defineProperty(window, 'innerHeight', {
      configurable: true,
      value: 844,
    });

    render(
      <ListenModeSlideRenderer
        items={[
          {
            type: 'content',
            content: 'Slide',
            element_bid: 'content-1',
            element_type: 'html',
          },
          {
            type: 'interaction',
            content: '?[A | B]',
            element_bid: 'interaction-1',
          },
        ]}
        mobileStyle={true}
        chatRef={createChatRef()}
        lessonId='lesson-1'
      />,
    );

    const initialSlideProps = getMockSlide().mock.calls.at(-1)?.[0] as
      | {
          elementList?: Array<{ type?: string; content?: unknown }>;
        }
      | undefined;
    const initialInteractionElement = initialSlideProps?.elementList?.find(
      element => element.type === 'interaction',
    );
    const initialMountId = screen
      .getByTestId('mock-slide')
      .getAttribute('data-mount-id');

    act(() => {
      window.dispatchEvent(new Event('orientationchange'));
    });

    await waitFor(() => {
      const nextSlideProps = getMockSlide().mock.calls.at(-1)?.[0] as
        | {
            elementList?: Array<{ type?: string; content?: unknown }>;
          }
        | undefined;
      const nextInteractionElement = nextSlideProps?.elementList?.find(
        element => element.type === 'interaction',
      );

      expect(screen.getByTestId('mock-slide')).toHaveAttribute(
        'data-mount-id',
        initialMountId ?? '',
      );
      expect(nextInteractionElement).not.toBe(initialInteractionElement);
      expect(nextInteractionElement?.content).toBe('?[A | B]');
    });
  });

  it('refreshes mobile interaction elements without remounting the slide for manual view mode changes', async () => {
    render(
      <ListenModeSlideRenderer
        items={[
          {
            type: 'content',
            content: 'Slide',
            element_bid: 'content-1',
            element_type: 'html',
          },
          {
            type: 'interaction',
            content: '?[A | B]',
            element_bid: 'interaction-1',
          },
        ]}
        mobileStyle={true}
        chatRef={createChatRef()}
        lessonId='lesson-1'
      />,
    );

    const initialMountId = screen
      .getByTestId('mock-slide')
      .getAttribute('data-mount-id');
    const initialSlideProps = getMockSlide().mock.calls.at(-1)?.[0] as
      | {
          elementList?: Array<{ type?: string; content?: unknown }>;
        }
      | undefined;
    const initialInteractionElement = initialSlideProps?.elementList?.find(
      element => element.type === 'interaction',
    );
    const slideProps = getMockSlide().mock.calls.at(-1)?.[0] as
      | {
          onMobileViewModeChange?: (viewMode: 'fullscreen') => void;
        }
      | undefined;

    act(() => {
      slideProps?.onMobileViewModeChange?.('fullscreen');
    });

    await waitFor(() => {
      const nextSlideProps = getMockSlide().mock.calls.at(-1)?.[0] as
        | {
            elementList?: Array<{ type?: string; content?: unknown }>;
          }
        | undefined;
      const nextInteractionElement = nextSlideProps?.elementList?.find(
        element => element.type === 'interaction',
      );

      expect(screen.getByTestId('mock-slide')).toHaveAttribute(
        'data-mount-id',
        initialMountId ?? '',
      );
      expect(nextInteractionElement).not.toBe(initialInteractionElement);
      expect(nextInteractionElement?.content).toBe('?[A | B]');
    });
  });

  it('keeps lesson feedback pending until the trailing visible interaction settles', () => {
    expect(
      shouldDelayListenFeedbackPromptForTailInteraction({
        lastItemIsLessonFeedbackInteraction: true,
        markerStepCount: 3,
        currentStepIndex: 2,
        currentStepHasAudio: false,
        currentStepHasBlockingInteraction: false,
        currentStepElementType: 'interaction',
      }),
    ).toBe(true);

    expect(
      isListenLessonFeedbackPromptReady({
        lastItemIsLessonFeedbackInteraction: true,
        markerStepCount: 3,
        currentStepIndex: 2,
        isPlaybackSequenceActive: false,
        hasSettledTailInteraction: false,
      }),
    ).toBe(false);

    expect(
      isListenLessonFeedbackPromptReady({
        lastItemIsLessonFeedbackInteraction: true,
        markerStepCount: 3,
        currentStepIndex: 2,
        isPlaybackSequenceActive: false,
        hasSettledTailInteraction: true,
      }),
    ).toBe(true);
  });
});
