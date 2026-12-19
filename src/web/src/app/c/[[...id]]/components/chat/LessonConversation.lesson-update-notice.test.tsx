import React from 'react';
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { AppContext } from '../app-context';
import { LessonConversation } from './LessonConversation';
import LessonUpdateNotice from '../LessonUpdateNotice';
import { extractCustomButtonAfterContentInnerHtml } from '@/lib/custom-button-after-content';

jest.mock('@/hooks/use-lesson-reset-status', () => ({
  LESSON_RESET_LIMIT_REACHED_CODE: 4021,
  useLessonResetStatus: () => ({ phase: 'ready', setFailure: jest.fn() }),
}));

const mockUseChatLogicHook = jest.fn();
let mockCourseAvatar = '';
let mockIsCurrentUserCourseOwner = false;
let mockLearningMode = 'listen';
let mockLogoHorizontal = '';
let mockLogoWideUrl = '';
let mockOfficialSiteUrl = 'https://official.example.com';
let mockReadFeedbackElementBid = '';
let mockAttemptFollowUpMode: 'disabled' | 'live_voice' | undefined;
let mockLessonPdfReady = false;
let mockLessonPdfPreparing = false;
const mockPrintLessonPdf = jest.fn();
const mockPlaceholderTrackEvent = jest.fn();
const mockPlaceholderCallbacks = new Map<string, (() => void) | undefined>();

type MockScrollControlProps = {
  ariaLabel: string;
  bottomOffset?: number;
  contentVersion?: unknown;
  endRef: React.RefObject<HTMLElement | null>;
  followNewContent?: boolean;
  pageScrollFallback?: string;
  placement?: string;
  portalTarget?: HTMLElement | null;
  position?: string;
  scrollThreshold?: number;
  viewportRef: React.RefObject<HTMLElement | null>;
  zIndex?: number;
};

const mockScrollToBottomControl = jest.fn(
  ({ ariaLabel }: MockScrollControlProps) => (
    <button
      type='button'
      data-testid='scroll-to-bottom-control'
      aria-label={ariaLabel}
    />
  ),
);
const mockIntersectionObserver = jest.fn(
  (
    callback: IntersectionObserverCallback,
    options?: IntersectionObserverInit,
  ) => {
    void callback;
    void options;
    return {
      disconnect: jest.fn(),
      observe: jest.fn(),
      takeRecords: jest.fn(),
      unobserve: jest.fn(),
    };
  },
);

Object.defineProperty(global, 'IntersectionObserver', {
  configurable: true,
  value: mockIntersectionObserver,
  writable: true,
});

jest.mock('react-i18next', () => {
  const chat = jest.requireActual<Record<string, string>>(
    '../../../../../../../i18n/zh-CN/modules/chat.json',
  );
  const translations: Record<string, string> = {
    'common.core.cancel': '取消',
    'common.core.ok': '确认',
    'common.core.scrollToBottom': '滚动到底部',
    'module.chat.ask': '追问',
    'module.chat.lessonUpdateRecommendRetake': chat.lessonUpdateRecommendRetake,
    'module.chat.lessonFeedbackSubmit': '提交',
    'module.chat.lessonPdfCourseQrLabel': '扫码进入课程，获得一对一讲解与答疑',
    'module.chat.lessonUpdateRetakeAccessibleLabel':
      chat.lessonUpdateRetakeAccessibleLabel,
    'module.lesson.reset.confirmContent': '重修会清空本节学习数据。确定重修？',
    'module.lesson.reset.confirmTitle': '确认重修',
    'module.billing.alerts.actions.checkoutTopup': '购买积分',
  };

  return {
    Trans: ({ i18nKey, components }: any) => {
      const text = translations[i18nKey] || i18nKey;
      const match = text.match(/^(.*)<action>(.*)<\/action>(.*)$/);
      if (!match) {
        return <>{text}</>;
      }

      return (
        <>
          {match[1]}
          {React.cloneElement(components.action, {}, match[2])}
          {match[3]}
        </>
      );
    },
    useTranslation: () => ({
      t: (key: string) => translations[key] || key,
    }),
  };
});

jest.mock('markdown-flow-ui/scroll', () => ({
  ScrollToBottomControl: (props: MockScrollControlProps) =>
    mockScrollToBottomControl(props),
}));

jest.mock('next/navigation', () => ({
  useRouter: () => ({ push: jest.fn() }),
}));

jest.mock('zustand/react/shallow', () => ({
  useShallow: (selector: unknown) => selector,
}));

jest.mock('@/assets/learner/light/icon-ask.svg', () => ({
  __esModule: true,
  default: { src: '/ask.svg' },
}));

jest.mock('@/assets/logos/ai-shifu-logo-horizontal.png', () => ({
  __esModule: true,
  default: {
    src: '/ai-shifu-logo-horizontal.png',
    width: 488,
    height: 128,
  },
}));

jest.mock('@/app/c/[[...id]]/events', () => ({
  stopActiveLessonStream: jest.fn(),
}));

jest.mock('@/app/c/[[...id]]/components/chat/use-lesson-conversation', () => ({
  __esModule: true,
  default: (...args: unknown[]) => mockUseChatLogicHook(...args),
  ChatContentItemType: {
    ANSWER: 'answer',
    ASK: 'ask',
    CONTENT: 'content',
    ERROR: 'error',
    INTERACTION: 'interaction',
    LIKE_STATUS: 'like_status',
  },
}));

jest.mock(
  '@/app/c/[[...id]]/components/chat/use-lesson-conversation-scroll',
  () => ({
    useLessonConversationScroll: () => ({
      scrollToLesson: jest.fn(),
    }),
  }),
);

jest.mock('./lesson-feedback-prompt-state', () => ({
  findLastVisibleLessonFeedbackElementBid: () => mockReadFeedbackElementBid,
}));

jest.mock('./lesson-pdf-state', () => ({
  isLessonPdfContentReady: () => mockLessonPdfReady,
  shouldExcludeLessonPdfInteraction: () => false,
}));

jest.mock('./use-lesson-pdf-print', () => ({
  useLessonPdfPrint: () => ({
    isPreparing: mockLessonPdfPreparing,
    printLessonPdf: mockPrintLessonPdf,
  }),
}));

jest.mock('@/hooks/use-tracking', () => ({
  useTracking: () => ({
    trackEvent: mockPlaceholderTrackEvent,
  }),
}));

jest.mock('@/lib/shifu/shifu-runtime', () => ({
  shifu: {
    resetTools: {
      resetChapter: jest.fn(),
    },
  },
}));

jest.mock('@/store/env-store', () => ({
  useEnvStore: Object.assign(
    (selector: (state: any) => unknown) =>
      selector({
        courseId: 'shifu-1',
        logoHorizontal: mockLogoHorizontal,
        logoWideUrl: mockLogoWideUrl,
        officialSiteUrl: mockOfficialSiteUrl,
      }),
    {
      getState: () => ({
        courseId: 'shifu-1',
      }),
    },
  ),
}));

jest.mock('@/store', () => ({
  useUserStore: (selector: (state: any) => unknown) =>
    selector({
      refreshUserInfo: jest.fn(),
    }),
}));

jest.mock('@/store/use-course-store', () => ({
  useCourseStore: (selector: (state: any) => unknown) =>
    selector({
      courseAvatar: mockCourseAvatar,
      courseName: '测试课程',
      isCurrentUserCourseOwner: mockIsCurrentUserCourseOwner,
      courseTtsEnabled: true,
      openPayModal: jest.fn(),
      payModalResult: null,
      resetChapter: jest.fn(),
      resetedLessonId: null,
      resettingLessonId: null,
      updateLessonId: jest.fn(),
    }),
}));

jest.mock('@/store/use-system-store', () => ({
  useSystemStore: (selector: (state: any) => unknown) =>
    selector({
      previewMode: true,
      learningMode: mockLearningMode,
      updateLearningMode: jest.fn(),
    }),
}));

jest.mock('@/hooks/use-toast', () => ({
  fail: jest.fn(),
  toast: jest.fn(),
}));

jest.mock('@/hooks/use-exclusive-audio', () => ({
  __esModule: true,
  default: () => ({
    releaseExclusive: jest.fn(),
    requestExclusive: jest.fn(),
  }),
}));

jest.mock('@/components/ui/Dialog', () => ({
  Dialog: ({ children, open }: { children: React.ReactNode; open: boolean }) =>
    open ? <>{children}</> : null,
  DialogContent: ({ children }: { children: React.ReactNode }) => (
    <div role='dialog'>{children}</div>
  ),
  DialogDescription: ({ children }: { children: React.ReactNode }) => (
    <p>{children}</p>
  ),
  DialogFooter: ({ children }: { children: React.ReactNode }) => (
    <div>{children}</div>
  ),
  DialogHeader: ({ children }: { children: React.ReactNode }) => (
    <div>{children}</div>
  ),
  DialogTitle: ({ children }: { children: React.ReactNode }) => (
    <h2>{children}</h2>
  ),
}));

jest.mock(
  './AskBlock',
  () =>
    function MockAskBlock() {
      return <div />;
    },
);
jest.mock(
  './ContentBlock',
  () =>
    function MockContentBlock({
      item,
      answerLessonId,
      contentLanguage,
      contentRenderKey,
      enableStreamingTypewriter,
      onPlaceholderAccepted,
    }: {
      item: { content?: string; element_bid?: string };
      answerLessonId?: string;
      contentLanguage?: string;
      contentRenderKey?: string;
      enableStreamingTypewriter?: boolean;
      onPlaceholderAccepted?: () => void;
    }) {
      mockPlaceholderCallbacks.set(
        item.element_bid || '',
        onPlaceholderAccepted,
      );
      return (
        <div
          data-testid={`content-block-${item.element_bid || 'item'}`}
          data-answer-lesson={answerLessonId}
          data-content-language={contentLanguage}
          data-content-render-key={contentRenderKey}
          data-typewriter={String(Boolean(enableStreamingTypewriter))}
        >
          {item.content}
        </div>
      );
    },
);
jest.mock(
  './InteractionBlock',
  () =>
    function MockInteractionBlock() {
      return <div />;
    },
);
jest.mock(
  './MobileInteractionBlock',
  () =>
    function MockMobileInteractionBlock() {
      return <div />;
    },
);
jest.mock(
  './LessonFeedbackInteraction',
  () =>
    function MockLessonFeedbackInteraction() {
      return <div />;
    },
);
jest.mock(
  './ListenModeSlideRenderer',
  () =>
    function MockListenModeSlideRenderer({
      titleLanguage,
      contentLanguage,
      followUpMode,
    }: {
      titleLanguage?: string;
      contentLanguage?: string;
      followUpMode?: string;
    }) {
      return (
        <div
          data-testid='listen-mode-renderer'
          data-title-language={titleLanguage}
          data-content-language={contentLanguage}
          data-follow-up-mode={followUpMode}
        />
      );
    },
);
jest.mock(
  './LoadingBar',
  () =>
    function MockLoadingBar() {
      return <div />;
    },
);
jest.mock(
  '@/components/chat/StreamingLoadingDotsBar',
  () =>
    function MockStreamingLoadingDotsBar() {
      return <div />;
    },
);
jest.mock(
  './LessonPdfPreparingOverlay',
  () =>
    function MockLessonPdfPreparingOverlay() {
      return <div data-testid='lesson-pdf-preparing-overlay' />;
    },
);
jest.mock('@/components/audio/AudioPlayer', () => ({
  AudioPlayer: function MockAudioPlayer() {
    return <div />;
  },
}));

const setMockChatLogicItems = (items: Array<Record<string, unknown>>) => {
  mockUseChatLogicHook.mockReturnValue({
    attemptFollowUpMode: mockAttemptFollowUpMode,
    currentStreamingElementBid: '',
    currentTypewriterElementBid: '',
    isLoading: false,
    isOutputInProgress: false,
    items,
    lessonFeedbackPopup: {
      defaultCommentText: '',
      defaultScoreText: '',
      onClose: jest.fn(),
      onSubmit: jest.fn(),
      open: false,
      readonly: false,
    },
    onRefresh: jest.fn(),
    onSend: jest.fn(),
    reGenerateConfirm: {
      onCancel: jest.fn(),
      onConfirm: jest.fn(),
      open: false,
    },
    requestAudioForBlock: jest.fn(),
    showLessonUpdateNotice: true,
    toggleAskExpanded: jest.fn(),
  });
};

const createLessonConversationElement = (
  onLessonUpdateNoticeVisibilityChange: jest.Mock,
  onLessonPdfActionChange: jest.Mock,
  previewMode = false,
  mobileStyle = false,
  titleLanguage?: string,
  contentLanguage?: string,
) => (
  <AppContext.Provider
    value={{
      frameLayout: 1,
      isLoggedIn: true,
      mobileStyle,
      theme: 'light',
      userInfo: null,
    }}
  >
    <LessonConversation
      chapterId='chapter-1'
      chapterUpdate={jest.fn()}
      getNextLessonId={jest.fn()}
      lessonId='lesson-1'
      lessonTitle='第一课'
      titleLanguage={titleLanguage}
      contentLanguage={contentLanguage}
      lessonUpdate={jest.fn()}
      onGoChapter={jest.fn()}
      onPurchased={jest.fn()}
      updateSelectedLesson={jest.fn()}
      onLessonUpdateNoticeVisibilityChange={
        onLessonUpdateNoticeVisibilityChange
      }
      onLessonPdfActionChange={onLessonPdfActionChange}
      previewMode={previewMode}
    />
  </AppContext.Provider>
);

const renderLessonConversation = (
  onLessonUpdateNoticeVisibilityChange = jest.fn(),
  onLessonPdfActionChange = jest.fn(),
  items: Array<Record<string, unknown>> = [],
  previewMode = false,
  mobileStyle = false,
  titleLanguage?: string,
  contentLanguage?: string,
) => {
  setMockChatLogicItems(items);
  const renderElement = () =>
    createLessonConversationElement(
      onLessonUpdateNoticeVisibilityChange,
      onLessonPdfActionChange,
      previewMode,
      mobileStyle,
      titleLanguage,
      contentLanguage,
    );
  const renderResult = render(renderElement());

  return Object.assign(renderResult, {
    rerenderWithItems(nextItems: Array<Record<string, unknown>>) {
      setMockChatLogicItems(nextItems);
      renderResult.rerender(renderElement());
    },
  });
};

const getLatestScrollControlProps = () => {
  const calls = mockScrollToBottomControl.mock.calls;
  return calls[calls.length - 1]?.[0];
};

const renderTitlebarLessonUpdateNotice = () =>
  render(
    <LessonUpdateNotice
      chapterId='chapter-1'
      lessonId='lesson-1'
      lessonTitle='第一课'
    />,
  );

describe('LessonConversation', () => {
  let requestAnimationFrameSpy: jest.SpyInstance;
  let visibilityStateSpy: jest.SpyInstance;
  let documentVisibilityState: DocumentVisibilityState;

  beforeEach(() => {
    jest.clearAllMocks();
    mockPlaceholderCallbacks.clear();
    Object.assign(window.location, {
      href: 'http://localhost:3000/c/course-1?lessonid=lesson-1&mode=listen&preview=true#follow-up',
      pathname: '/c/course-1',
      search: '?lessonid=lesson-1&mode=listen&preview=true',
      hash: '#follow-up',
    });
    mockCourseAvatar = '';
    mockIsCurrentUserCourseOwner = false;
    mockLearningMode = 'listen';
    mockLogoHorizontal = '';
    mockLogoWideUrl = '';
    mockOfficialSiteUrl = 'https://official.example.com';
    mockReadFeedbackElementBid = '';
    mockAttemptFollowUpMode = undefined;
    mockLessonPdfReady = false;
    mockLessonPdfPreparing = false;
    documentVisibilityState = 'visible';
    visibilityStateSpy = jest
      .spyOn(document, 'visibilityState', 'get')
      .mockImplementation(() => documentVisibilityState);
    requestAnimationFrameSpy = jest
      .spyOn(window, 'requestAnimationFrame')
      .mockImplementation(() => 0);
  });

  afterEach(() => {
    requestAnimationFrameSpy.mockRestore();
    visibilityStateSpy.mockRestore();
  });

  it.each([false, true])(
    'tracks reading completion only outside preview=%s',
    preview => {
      mockLearningMode = 'read';
      renderLessonConversation(
        jest.fn(),
        jest.fn(),
        [
          {
            type: 'interaction',
            element_bid: 'tab-question',
            content: '?[...Hint]',
          },
        ],
        preview,
      );
      const callback = mockPlaceholderCallbacks.get('tab-question');
      expect(callback).toEqual(expect.any(Function));
      mockPlaceholderTrackEvent.mockClear();
      act(() => callback?.());
      expect(mockPlaceholderTrackEvent.mock.calls).toEqual(
        preview
          ? []
          : [
              [
                'learner_interaction_placeholder_accepted',
                { surface: 'course_read' },
              ],
            ],
      );
    },
  );

  it('renders the titlebar retake action and opens the existing confirm dialog', async () => {
    renderTitlebarLessonUpdateNotice();

    const retakeAction = screen.getByRole('button', {
      name: '重修本节课程',
    });
    expect(retakeAction.closest('span')).toHaveTextContent(
      '本节已更新，建议重修',
    );
    expect(retakeAction).toHaveTextContent('重修');

    const user = userEvent.setup();
    await act(async () => {
      await user.click(retakeAction);
    });

    expect(screen.getByRole('dialog')).toBeInTheDocument();
    expect(screen.getByText('确认重修')).toBeInTheDocument();
    expect(
      screen.getByText('重修会清空本节学习数据。确定重修？'),
    ).toBeInTheDocument();
  });

  it('reports the notice visibility without rendering it in chat content', async () => {
    const onLessonUpdateNoticeVisibilityChange = jest.fn();
    renderLessonConversation(onLessonUpdateNoticeVisibilityChange);

    await waitFor(() => {
      expect(onLessonUpdateNoticeVisibilityChange).toHaveBeenLastCalledWith(
        true,
      );
    });
    expect(
      screen.queryByRole('button', {
        name: '重修本节课程',
      }),
    ).not.toBeInTheDocument();
    expect(screen.queryByText('本节已更新，建议重修')).not.toBeInTheDocument();
  });

  it('shows the credit purchase action only to the course owner in preview mode', () => {
    mockLearningMode = 'read';
    const creditError = [
      {
        business_code: 7101,
        content: '积分不足',
        element_bid: 'credit-error',
        type: 'error',
      },
    ];

    const collaboratorView = renderLessonConversation(
      jest.fn(),
      jest.fn(),
      creditError,
      true,
    );
    expect(
      screen.queryByRole('button', { name: '购买积分' }),
    ).not.toBeInTheDocument();

    mockIsCurrentUserCourseOwner = true;
    collaboratorView.unmount();
    renderLessonConversation(jest.fn(), jest.fn(), creditError, true);

    expect(
      screen.getByRole('button', { name: '购买积分' }),
    ).toBeInTheDocument();
  });

  it('wires the library scroll control to the desktop read viewport', () => {
    mockLearningMode = 'read';

    renderLessonConversation();

    const props = getLatestScrollControlProps();
    expect(props).toEqual(
      expect.objectContaining({
        ariaLabel: '滚动到底部',
        bottomOffset: 90,
        followNewContent: false,
        pageScrollFallback: 'auto',
        placement: 'bottom-center',
        portalTarget: null,
        position: 'absolute',
        zIndex: 20,
      }),
    );
    expect(props).not.toHaveProperty('contentVersion');
    expect(props).not.toHaveProperty('scrollThreshold');
    expect(props.viewportRef.current).toHaveAttribute(
      'data-lesson-print-scroll',
      'true',
    );
    expect(props.endRef.current).toHaveAttribute('id', 'chat-box-bottom');
    expect(
      screen.getByRole('button', { name: '滚动到底部' }),
    ).toBeInTheDocument();
  });

  it('uses the mobile footer portal for the library scroll control', async () => {
    mockLearningMode = 'read';
    const portalTarget = document.createElement('div');
    portalTarget.id = 'chat-scroll-target';
    document.body.appendChild(portalTarget);

    try {
      renderLessonConversation(jest.fn(), jest.fn(), [], false, true);

      await waitFor(() => {
        expect(getLatestScrollControlProps()).toEqual(
          expect.objectContaining({
            bottomOffset: 40,
            pageScrollFallback: 'always',
            portalTarget,
            position: 'absolute',
            zIndex: 50,
          }),
        );
      });
    } finally {
      portalTarget.remove();
    }
  });

  it('uses a fixed mobile fallback until the footer portal mounts', () => {
    mockLearningMode = 'read';

    renderLessonConversation(jest.fn(), jest.fn(), [], false, true);

    expect(getLatestScrollControlProps()).toEqual(
      expect.objectContaining({
        bottomOffset: 60,
        pageScrollFallback: 'always',
        portalTarget: null,
        position: 'fixed',
        zIndex: 50,
      }),
    );
  });

  it('does not render the scroll control in slide modes', () => {
    renderLessonConversation();
    expect(mockScrollToBottomControl).not.toHaveBeenCalled();

    mockLearningMode = 'classroom';
    renderLessonConversation();
    expect(mockScrollToBottomControl).not.toHaveBeenCalled();
  });

  it.each(['viewport', 'parent', 'document'] as const)(
    'keeps the lesson-feedback observer rooted in the %s scroll container',
    async rootKind => {
      mockLearningMode = 'read';
      mockReadFeedbackElementBid = 'feedback-1';
      const scrollHeightSpy = jest
        .spyOn(HTMLElement.prototype, 'scrollHeight', 'get')
        .mockImplementation(function (this: HTMLElement) {
          if (
            rootKind === 'viewport' &&
            this.hasAttribute('data-lesson-print-scroll')
          ) {
            return 300;
          }
          if (
            rootKind === 'parent' &&
            this.hasAttribute('data-lesson-print-content')
          ) {
            return 300;
          }
          return 100;
        });
      const clientHeightSpy = jest
        .spyOn(HTMLElement.prototype, 'clientHeight', 'get')
        .mockReturnValue(100);

      const view = renderLessonConversation(jest.fn(), jest.fn(), [
        {
          content: '课程正文',
          element_bid: 'feedback-1',
          type: 'content',
        },
      ]);

      try {
        await waitFor(() =>
          expect(mockIntersectionObserver).toHaveBeenCalled(),
        );
        const calls = mockIntersectionObserver.mock.calls;
        const options = calls[calls.length - 1][1];
        const viewport = view.container.querySelector<HTMLElement>(
          '[data-lesson-print-scroll="true"]',
        );
        const expectedRoot =
          rootKind === 'viewport'
            ? viewport
            : rootKind === 'parent'
              ? viewport?.parentElement
              : null;

        expect(options).toEqual(
          expect.objectContaining({ root: expectedRoot, threshold: 0.98 }),
        );
      } finally {
        view.unmount();
        scrollHeightSpy.mockRestore();
        clientHeightSpy.mockRestore();
      }
    },
  );

  it('finishes visible read content immediately when the page becomes hidden', async () => {
    mockLearningMode = 'read';
    const initialItems: Array<Record<string, unknown>> = [
      {
        content: '正在打字的正文',
        element_bid: 'text-1',
        element_type: 'text',
        is_final: false,
        shouldUseTypewriter: true,
        type: 'content',
      },
      {
        content: '<div>已经收到的后续内容</div>',
        element_bid: 'html-1',
        element_type: 'html',
        type: 'content',
      },
    ];
    const backgroundItems: Array<Record<string, unknown>> = [
      {
        ...initialItems[0],
        content: '正在打字的正文，以及后台收到的增量',
      },
      {
        content: '后台收到的新正文块',
        element_bid: 'text-2',
        element_type: 'text',
        is_final: false,
        shouldUseTypewriter: true,
        type: 'content',
      },
      initialItems[1],
    ];
    const { rerenderWithItems } = renderLessonConversation(
      jest.fn(),
      jest.fn(),
      initialItems,
    );

    expect(screen.getByTestId('content-block-text-1')).toHaveAttribute(
      'data-typewriter',
      'true',
    );
    expect(
      screen.queryByTestId('content-block-html-1'),
    ).not.toBeInTheDocument();

    act(() => {
      documentVisibilityState = 'hidden';
      document.dispatchEvent(new Event('visibilitychange'));
    });

    await waitFor(() => {
      expect(screen.getByTestId('content-block-text-1')).toHaveAttribute(
        'data-typewriter',
        'false',
      );
      expect(screen.getByTestId('content-block-text-1')).toHaveAttribute(
        'data-content-render-key',
        'text-1:hidden',
      );
      expect(screen.getByTestId('content-block-html-1')).toBeInTheDocument();
    });

    // Make a background SSE update available to the hook without committing a
    // component render first. The foreground event must suppress this latest
    // snapshot before typewriter mode can resume.
    setMockChatLogicItems(backgroundItems);
    act(() => {
      documentVisibilityState = 'visible';
      document.dispatchEvent(new Event('visibilitychange'));
    });

    await waitFor(() => {
      expect(screen.getByTestId('content-block-text-1')).toHaveTextContent(
        '正在打字的正文，以及后台收到的增量',
      );
      expect(screen.getByTestId('content-block-text-1')).toHaveAttribute(
        'data-typewriter',
        'false',
      );
      expect(screen.getByTestId('content-block-text-1')).toHaveAttribute(
        'data-content-render-key',
        'text-1:suppressed',
      );
      expect(screen.getByTestId('content-block-text-2')).toHaveAttribute(
        'data-typewriter',
        'false',
      );
      expect(screen.getByTestId('content-block-text-2')).toHaveAttribute(
        'data-content-render-key',
        'text-2:suppressed',
      );
      expect(screen.getByTestId('content-block-html-1')).toBeInTheDocument();
    });

    act(() => {
      rerenderWithItems([
        ...backgroundItems,
        {
          content: '回到前台后收到的新正文块',
          element_bid: 'text-3',
          element_type: 'text',
          is_final: false,
          shouldUseTypewriter: true,
          type: 'content',
        },
      ]);
    });

    await waitFor(() => {
      expect(screen.getByTestId('content-block-text-3')).toHaveAttribute(
        'data-typewriter',
        'true',
      );
      expect(screen.getByTestId('content-block-text-3')).not.toHaveAttribute(
        'data-content-render-key',
      );
    });
  });

  it('exposes the PDF action while a desktop slide mode is active', async () => {
    mockLessonPdfReady = true;
    const onLessonPdfActionChange = jest.fn();

    renderLessonConversation(jest.fn(), onLessonPdfActionChange);

    await waitFor(() => {
      expect(onLessonPdfActionChange).toHaveBeenLastCalledWith({
        lessonId: 'lesson-1',
        isFollowUpStreaming: false,
        isPreparing: false,
        onDownload: mockPrintLessonPdf,
      });
    });
    expect(screen.getByTestId('listen-mode-renderer')).toBeInTheDocument();
  });

  it.each(['listen', 'classroom'] as const)(
    'passes the authored title language to the %s slide renderer',
    variant => {
      mockLearningMode = variant;
      renderLessonConversation(jest.fn(), jest.fn(), [], false, false, 'en-US');

      expect(screen.getByTestId('listen-mode-renderer')).toHaveAttribute(
        'data-title-language',
        'en-US',
      );
    },
  );

  it('passes known guide output language separately from the slide title', () => {
    mockLearningMode = 'listen';
    renderLessonConversation(
      jest.fn(),
      jest.fn(),
      [],
      false,
      false,
      'fr-FR',
      'en-US',
    );

    expect(screen.getByTestId('listen-mode-renderer')).toHaveAttribute(
      'data-title-language',
      'fr-FR',
    );
    expect(screen.getByTestId('listen-mode-renderer')).toHaveAttribute(
      'data-content-language',
      'en-US',
    );
  });

  it('passes the known English guide language to read-mode content', () => {
    mockLearningMode = 'read';
    renderLessonConversation(
      jest.fn(),
      jest.fn(),
      [
        {
          content: 'Create your first course',
          element_bid: 'guide-content',
          type: 'content',
        },
      ],
      false,
      false,
      'fr-FR',
      'en-US',
    );

    expect(screen.getByTestId('content-block-guide-content')).toHaveAttribute(
      'data-content-language',
      'en-US',
    );
  });

  it.each(['disabled', 'live_voice'] as const)(
    'prefers the attempt follow-up mode %s to the catalog default',
    mode => {
      mockAttemptFollowUpMode = mode;
      mockLearningMode = 'listen';

      renderLessonConversation(jest.fn(), jest.fn(), [], true);

      expect(screen.getByTestId('listen-mode-renderer')).toHaveAttribute(
        'data-follow-up-mode',
        mode,
      );
    },
  );

  it('keeps the slide renderer mounted while preparing the read-mode print tree', async () => {
    mockLessonPdfReady = true;
    mockLessonPdfPreparing = true;

    const { container } = renderLessonConversation();

    expect(screen.getByTestId('listen-mode-renderer')).toBeInTheDocument();
    expect(
      container.querySelector('[data-lesson-print-scroll="true"]'),
    ).toBeInTheDocument();
    expect(
      screen.getByTestId('lesson-pdf-preparing-overlay'),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(
        container.querySelector('[data-lesson-print-course-qr="true"]'),
      ).toBeInTheDocument();
    });
  });

  it('keeps the draft lesson PDF available without a public course QR code', async () => {
    mockLearningMode = 'read';
    mockLessonPdfReady = true;
    mockLessonPdfPreparing = true;
    const onLessonPdfActionChange = jest.fn();
    const { container } = renderLessonConversation(
      jest.fn(),
      onLessonPdfActionChange,
      [
        {
          content: 'Draft lesson text',
          element_bid: 'draft-content',
          type: 'content',
        },
      ],
      true,
    );

    expect(
      screen.getByTestId('content-block-draft-content'),
    ).toBeInTheDocument();
    expect(onLessonPdfActionChange).toHaveBeenLastCalledWith(
      expect.objectContaining({ onDownload: mockPrintLessonPdf }),
    );
    expect(
      container.querySelector('[data-lesson-print-course-qr="true"]'),
    ).not.toBeInTheDocument();
  });

  it('ends the print tree with a QR code for the course page only', async () => {
    mockLearningMode = 'read';

    const { container } = renderLessonConversation();
    const footer = await waitFor(() => {
      const element = container.querySelector(
        '[data-lesson-print-course-qr="true"]',
      );
      expect(element).toBeInTheDocument();
      return element as HTMLElement;
    });
    const courseUrl = `${window.location.origin}/c/course-1`;
    const link = footer.querySelector('a');
    const qrCode = footer.querySelector('svg');

    expect(footer).toHaveAttribute('data-lesson-print-only', 'true');
    expect(footer).toHaveTextContent('扫码进入课程，获得一对一讲解与答疑');
    expect(link).toHaveAttribute('href', courseUrl);
    expect(link).toHaveAttribute(
      'aria-label',
      '扫码进入课程，获得一对一讲解与答疑',
    );
    expect(qrCode).toHaveAttribute('width', '144');
    expect(qrCode).toHaveAttribute('height', '144');
    expect(qrCode?.querySelector('title')).toHaveTextContent(
      '扫码进入课程，获得一对一讲解与答疑',
    );
    expect(footer.nextElementSibling).toHaveAttribute('id', 'chat-box-bottom');
  });

  it('limits read-mode dictation to new and saved answers', async () => {
    mockLearningMode = 'read';
    const answer = { type: 'interaction', content: '?[...Your nickname]' };
    renderLessonConversation(jest.fn(), jest.fn(), [
      { ...answer, element_bid: 'legacy', isHistory: true },
      { ...answer, element_bid: 'saved', isHistory: true, run_event_seq: 0 },
      { ...answer, element_bid: 'current' },
      {
        ...answer,
        element_bid: 'from-listen',
        shouldRenderAsHistoryInReadMode: true,
      },
      {
        ...answer,
        element_bid: 'older',
        isHistory: true,
        run_event_seq: 17,
        is_dictation_anchor: false,
      },
    ]);
    const legacy = await screen.findByTestId('content-block-legacy');
    expect(legacy).toHaveTextContent('Your nickname');
    expect(legacy).not.toHaveAttribute('data-answer-lesson');
    for (const id of ['saved', 'current', 'from-listen']) {
      expect(screen.getByTestId(`content-block-${id}`)).toHaveAttribute(
        'data-answer-lesson',
        'lesson-1',
      );
    }
    expect(screen.getByTestId('content-block-older')).not.toHaveAttribute(
      'data-answer-lesson',
    );
  });

  it('names the lesson ask button once', async () => {
    mockLearningMode = 'read';

    renderLessonConversation(
      jest.fn(),
      jest.fn(),
      [
        {
          content: '课时正文',
          element_bid: 'content-1',
          isHistory: true,
          type: 'content',
        },
      ],
      false,
      true,
    );

    const block = await screen.findByTestId('content-block-content-1');
    const innerHtml = extractCustomButtonAfterContentInnerHtml(
      block.textContent,
    );
    render(
      <button
        type='button'
        dangerouslySetInnerHTML={{ __html: innerHtml }}
      />,
    );

    expect(
      screen.getByRole('button', { name: '追问', exact: true }),
    ).toBeInTheDocument();
  });

  it('groups printable lesson sections under the print page width scope', async () => {
    mockLearningMode = 'read';

    const { container } = renderLessonConversation(jest.fn(), jest.fn(), [
      {
        content: '课时正文',
        element_bid: 'content-1',
        type: 'content',
      },
      {
        ask_list: [],
        element_bid: 'ask-1',
        isAskExpanded: true,
        parent_element_bid: 'content-1',
        type: 'ask',
      },
      {
        content: '?[选择答案](answer)',
        element_bid: 'interaction-1',
        type: 'interaction',
      },
    ]);
    const printPage = container.querySelector<HTMLElement>(
      '[data-lesson-print-scroll="true"] > [data-lesson-print-content-page="true"]',
    );
    const printHeader = container
      .querySelector('[data-lesson-print-course-name="true"]')
      ?.closest('header');
    const lessonContent = screen.getByTestId('content-block-content-1');
    const followUp = container.querySelector<HTMLElement>(
      '[data-lesson-print-follow-up="true"]',
    );
    const interaction = container.querySelector<HTMLElement>(
      '[data-lesson-print-interaction="true"]',
    );
    const footer = await waitFor(() => {
      const element = container.querySelector<HTMLElement>(
        '[data-lesson-print-course-qr="true"]',
      );
      expect(element).toBeInTheDocument();
      return element as HTMLElement;
    });

    expect(printPage).toContainElement(printHeader as HTMLElement);
    expect(printHeader?.parentElement).toBe(printPage);
    expect(printPage).toContainElement(lessonContent);
    expect(lessonContent.parentElement?.parentElement).toBe(printPage);
    expect(followUp?.parentElement).toBe(printPage);
    expect(interaction?.parentElement).toBe(printPage);
    expect(printPage).toContainElement(footer);
    expect(footer.parentElement).toBe(printPage);
  });

  it('includes the course avatar, site brand, and official link in the print header', () => {
    mockCourseAvatar = '/course-avatar.png';
    mockLearningMode = 'read';
    mockLogoHorizontal = '/runtime-horizontal-logo.png';
    mockLogoWideUrl = '/configured-wide-logo.png';
    mockOfficialSiteUrl = 'https://learn.example.com';

    const { container } = renderLessonConversation();

    const courseAvatar = container.querySelector(
      '[data-lesson-print-course-avatar="true"]',
    );
    const siteBrand = container.querySelector<HTMLElement>(
      '[data-lesson-print-site-brand="true"]',
    );
    const siteLogo = container.querySelector<HTMLImageElement>(
      '[data-lesson-print-site-logo="true"]',
    );
    const siteUrl = container.querySelector<HTMLAnchorElement>(
      '[data-lesson-print-site-url="true"]',
    );
    expect(courseAvatar).toHaveAttribute('src', '/course-avatar.png');
    expect(courseAvatar).toHaveAttribute('loading', 'eager');
    expect(siteBrand).toHaveClass('ml-auto', 'items-end', 'text-right');
    expect(siteBrand).toContainElement(siteLogo);
    expect(siteBrand).toContainElement(siteUrl);
    expect(siteLogo).toHaveAttribute('src', '/configured-wide-logo.png');
    expect(siteLogo).toHaveAttribute('loading', 'eager');
    expect(siteUrl).toBeInstanceOf(HTMLAnchorElement);
    expect(siteUrl).toHaveAttribute('href', 'https://learn.example.com');
    expect(siteUrl).toHaveAttribute('target', '_blank');
    expect(siteUrl).toHaveAttribute('rel', 'noopener noreferrer');
    expect(siteUrl).toHaveTextContent('https://learn.example.com');
    expect(siteLogo?.nextElementSibling).toBe(siteUrl);
    expect(
      container.querySelector('[data-lesson-print-course-name="true"]'),
    ).toHaveTextContent('测试课程');
    expect(
      container.querySelector('[data-lesson-print-lesson-title="true"]'),
    ).toHaveTextContent('第一课');
  });

  it('marks print-only course and lesson headings with their authored language', () => {
    mockLearningMode = 'read';

    const { container } = renderLessonConversation(
      jest.fn(),
      jest.fn(),
      [],
      false,
      false,
      'en-US',
    );

    expect(
      container.querySelector('[data-lesson-print-course-name="true"]'),
    ).toHaveAttribute('lang', 'en-US');
    expect(
      container.querySelector('[data-lesson-print-lesson-title="true"]'),
    ).toHaveAttribute('lang', 'en-US');
  });

  it('keeps the configured site brand when the course has no avatar', () => {
    mockLearningMode = 'read';
    mockLogoHorizontal = '/runtime-horizontal-logo.png';

    const { container } = renderLessonConversation();

    expect(
      container.querySelector('[data-lesson-print-course-avatar="true"]'),
    ).not.toBeInTheDocument();
    expect(
      container.querySelector('[data-lesson-print-site-logo="true"]'),
    ).toHaveAttribute('src', '/runtime-horizontal-logo.png');
  });

  it('uses the default brand only when the site has no logo configuration', () => {
    mockLearningMode = 'read';

    const { container } = renderLessonConversation();

    expect(
      container.querySelector('[data-lesson-print-site-logo="true"]'),
    ).toHaveAttribute('src', '/ai-shifu-logo-horizontal.png');
  });
});
