import React from 'react';
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import { PROFILE_ONBOARDING_ELIGIBILITY_TIMEOUT_MS } from './hooks/use-course-profile-onboarding-gate';
import { WECHAT_OPENID_BINDING_TIMEOUT_MS } from './hooks/use-wechat-open-id-binding';
import ChatPage from './page';
import { EVENT_NAMES, events } from './events';
import type { LessonPdfDownloadAction } from './components/chat/LessonPdfDownloadButton';

let mockRouteCourseId = 'course-1';
let mockLanguage = 'zh-CN';
const mockGetProfileOnboarding = jest.fn();
const mockSkipProfileOnboarding = jest.fn();
const mockUpdateWxcode = jest.fn();
const mockWechatLogin = jest.fn();
let mockInWechat = false;
let mockInMiniProgram = false;
const mockRefreshUserInfo = jest.fn();
const mockUpdateCourseId = jest.fn();
const mockLoadTree = jest.fn();
let mockOutlineAvailable = true;
const mockReloadTree = jest.fn();
const mockUpdateLesson = jest.fn();
const mockUpdateSelectedLesson = jest.fn();
const mockUpdateLessonId = jest.fn();
const mockUpdateChapterId = jest.fn();
const mockTrackEvent = jest.fn();
const mockToast = jest.fn();
let mockTitleLanguage: string | undefined;
const openLearnerProfileLabel = 'open learner profile';
const saveLearnerProfileLabel = 'save learner profile';
const laterLabel = 'later';
const completeOnboardingLabel = 'complete onboarding';
const skipOnboardingLabel = 'skip onboarding';
const dismissOnboardingLabel = 'dismiss onboarding';

interface MockChatMobileHeaderProps {
  children?: React.ReactNode;
  onSettingClick?: () => void;
  lessonId?: string;
  lessonTitle?: string;
  titleLanguage?: string;
}

interface MockChatUiProps {
  onLessonPdfActionChange?: (action: LessonPdfDownloadAction) => void;
  lessonId?: string;
  titleLanguage?: string;
  followUpMode?: 'text' | 'live_voice' | 'disabled';
  runtimeReady?: boolean;
  frameLayout?: string;
  isNavOpen?: boolean;
  onRetryOutline?: () => void;
  onPurchased?: () => void;
  lessonUpdate?: (value: {
    id: string;
    status: string;
    status_value: string;
  }) => void;
}

interface MockNavDrawerProps {
  onLessonSelect?: (lesson: { id: string }) => void;
  onPersonalInfoClick?: () => void;
}

interface MockLearnerProfileDialogProps {
  autoStartCollection?: boolean;
  draftStorageScope: string;
  exitPolicy: 'blocking' | 'dismissible';
  externalErrorMessage?: string;
  externalSubmitting?: boolean;
  initialOnboardingStatus?: { presentation?: string };
  onClose: (reason: 'dismiss' | 'saved') => void | Promise<void>;
  onDefer?: (sessionId?: string) => boolean | void | Promise<boolean | void>;
  onSaved?: () => void | Promise<void>;
  open: boolean;
  presentation?: 'blocking' | 'hidden';
}

type ResetChapterEventHandler = (
  event: CustomEvent<{
    chapter_id: string;
    lesson_id: string;
  }>,
) => Promise<void>;

const getResetChapterEventHandler = () => {
  const { shifu: mockedShifu } = jest.requireMock(
    '@/lib/shifu/shifu-runtime',
  ) as {
    shifu: {
      events: {
        addEventListener: jest.Mock;
      };
    };
  };
  return mockedShifu.events.addEventListener.mock.calls.find(
    ([eventType]) => eventType === 'RESET_CHAPTER',
  )?.[1] as ResetChapterEventHandler | undefined;
};

const mockChatMobileHeader = jest.fn(
  ({
    lessonId,
    lessonTitle,
    titleLanguage,
    onSettingClick,
    children,
  }: MockChatMobileHeaderProps) => (
    <div
      data-testid='mobile-header'
      data-lesson-id={lessonId}
      data-lesson-title={lessonTitle}
      data-title-language={titleLanguage}
    >
      {children}
      <button onClick={onSettingClick}>Catalog</button>
    </div>
  ),
);
const mockChatUi = jest.fn(
  ({
    lessonId,
    followUpMode,
    runtimeReady,
    titleLanguage,
    frameLayout,
    isNavOpen,
    onRetryOutline,
  }: MockChatUiProps) => {
    // Mirror ChatUi: classroom hides the whole slide while the compact catalog is open.
    const slideHidden =
      mockSystemStoreState.learningMode === 'classroom' &&
      frameLayout === 'mobile' &&
      Boolean(isNavOpen);
    return (
      <div
        data-testid='chat-ui'
        className={slideHidden ? 'invisible' : undefined}
        data-lesson-id={lessonId}
        data-follow-up-mode={followUpMode}
        data-runtime-ready={String(runtimeReady)}
        data-title-language={titleLanguage}
      >
        {onRetryOutline ? (
          <button
            type='button'
            onClick={onRetryOutline}
          >
            retry outline
          </button>
        ) : null}
      </div>
    );
  },
);
const mockNavDrawer = jest.fn(({ onPersonalInfoClick }: MockNavDrawerProps) => (
  <button
    type='button'
    onClick={onPersonalInfoClick}
  >
    {openLearnerProfileLabel}
  </button>
));
const mockLearnerProfileDialog = jest.fn(
  ({
    autoStartCollection,
    draftStorageScope,
    exitPolicy,
    externalErrorMessage,
    externalSubmitting,
    initialOnboardingStatus,
    onClose,
    onDefer,
    onSaved,
    open,
    presentation,
  }: MockLearnerProfileDialogProps) => {
    const [error, setError] = React.useState('');
    const [draft, setDraft] = React.useState('');
    if (!open) {
      return null;
    }
    return (
      <div
        data-testid='learner-profile-dialog'
        data-auto-start-collection={String(Boolean(autoStartCollection))}
        data-exit-policy={exitPolicy}
        data-presentation={presentation}
        data-scope={draftStorageScope}
        data-status-presentation={initialOnboardingStatus?.presentation}
        data-submitting={String(Boolean(externalSubmitting))}
      >
        <input
          aria-label='mock learner draft'
          value={draft}
          onChange={event => setDraft(event.target.value)}
        />
        <button
          type='button'
          onClick={() => {
            void (async () => {
              await onSaved?.();
              await onClose('saved');
            })();
          }}
        >
          {initialOnboardingStatus
            ? completeOnboardingLabel
            : saveLearnerProfileLabel}
        </button>
        {exitPolicy === 'blocking' ? (
          <>
            <button
              type='button'
              onClick={() => {
                void (async () => {
                  const deferred = await onDefer?.('session-1');
                  if (deferred !== false) {
                    await onClose('dismiss');
                  }
                })();
              }}
            >
              {skipOnboardingLabel}
            </button>
            <button
              type='button'
              onClick={() => {
                void onClose('dismiss');
              }}
            >
              {dismissOnboardingLabel}
            </button>
          </>
        ) : (
          <button
            type='button'
            onClick={() => {
              setError('');
              void Promise.resolve(onClose('dismiss')).catch(caughtError => {
                setError(
                  caughtError instanceof Error
                    ? caughtError.message
                    : 'dismiss failed',
                );
              });
            }}
          >
            {laterLabel}
          </button>
        )}
        {error || externalErrorMessage ? (
          <div role='alert'>{error || externalErrorMessage}</div>
        ) : null}
      </div>
    );
  },
);
const profileOnboardingStatus = (overrides: Record<string, unknown> = {}) => ({
  enabled: true,
  should_show: false,
  presentation: 'hidden',
  guided_available: true,
  handled: false,
  has_learner_profile: false,
  learner_profile: '',
  learner_profile_updated_at: null,
  max_length: 1000,
  config_revision: 1,
  ...overrides,
});
let mockSelectedLessonId = 'lesson-1';
let mockLessonTreeLessons: Array<{
  id: string;
  name: string;
  status: string;
  follow_up_mode?: 'text' | 'live_voice' | 'disabled';
}> = [
  {
    id: 'lesson-1',
    name: 'Lesson title',
    status: 'not_started',
  },
];

type MockUserInfo = {
  user_id: string;
  name: string;
  email: string;
  language: string;
  openid?: string;
};

type MockUserStoreState = {
  userInfo: MockUserInfo | null;
  isLoggedIn: boolean;
  isInitialized: boolean;
  refreshUserInfo: typeof mockRefreshUserInfo;
  getToken: () => string;
};

const defaultMockUserInfo: MockUserInfo = {
  user_id: 'user-1',
  name: 'Old name',
  email: 'user@example.com',
  language: 'zh-CN',
};

const mockUserStoreState: MockUserStoreState = {
  userInfo: { ...defaultMockUserInfo },
  isLoggedIn: true,
  isInitialized: true,
  refreshUserInfo: mockRefreshUserInfo,
  getToken: () => 'token-1',
};

const mockCourseStoreState = {
  courseName: 'Course name',
  courseAvatar: '',
  lessonId: 'lesson-1',
  chapterId: 'chapter-1',
  payModalOpen: false,
  payModalState: {},
  openPayModal: jest.fn(),
  closePayModal: jest.fn(),
  setPayModalResult: jest.fn(),
  updateLessonId: mockUpdateLessonId,
  updateChapterId: mockUpdateChapterId,
};

const mockSystemStoreState = {
  wechatCode: '',
  previewMode: false,
  learningMode: 'read',
  showLearningModeToggle: false,
};

const mockUiLayoutStoreState = {
  frameLayout: 'desktop',
  updateFrameLayout: jest.fn(),
};

const mockEnvStoreState = {
  updateCourseId: mockUpdateCourseId,
  enableWxcode: 'true',
  appId: 'wx-app-id',
};

jest.mock('next/dynamic', () => ({
  __esModule: true,
  default: () =>
    function MockDynamicComponent() {
      return null;
    },
}));

jest.mock('next/navigation', () => ({
  useParams: () => ({ id: [mockRouteCourseId] }),
  useSearchParams: () => new URLSearchParams(),
}));

jest.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string) => key,
    i18n: {
      language: mockLanguage,
    },
  }),
}));

jest.mock('@/hooks/use-toast', () => ({
  toast: (...args: unknown[]) => mockToast(...args),
}));

jest.mock('zustand/react/shallow', () => ({
  useShallow: (selector: unknown) => selector,
}));

jest.mock('@/constants/ui-constants', () => ({
  FRAME_LAYOUT_MOBILE: 'mobile',
  FRAME_LAYOUT_PC: 'desktop',
  LISTEN_MODE_VH_FALLBACK_CLASSNAME: 'listen-mode-vh-fallback',
  calcFrameLayout: () => 'desktop',
  inWechat: () => mockInWechat,
  inMiniProgram: () => mockInMiniProgram,
  wechatLogin: (...args: unknown[]) => mockWechatLogin(...args),
}));

jest.mock('@/store', () => ({
  useEnvStore: Object.assign(
    (selector?: (state: typeof mockEnvStoreState) => unknown) =>
      selector ? selector(mockEnvStoreState) : undefined,
    {
      getState: () => mockEnvStoreState,
    },
  ),
  useCourseStore: Object.assign(
    (selector: (state: typeof mockCourseStoreState) => unknown) =>
      selector(mockCourseStoreState),
    {
      getState: () => mockCourseStoreState,
    },
  ),
  useUiLayoutStore: Object.assign(
    (selector: (state: typeof mockUiLayoutStoreState) => unknown) =>
      selector(mockUiLayoutStoreState),
    {
      getState: () => mockUiLayoutStoreState,
    },
  ),
  useSystemStore: (selector: (state: typeof mockSystemStoreState) => unknown) =>
    selector(mockSystemStoreState),
  useUserStore: Object.assign(
    (selector: (state: typeof mockUserStoreState) => unknown) =>
      selector(mockUserStoreState),
    {
      getState: () => mockUserStoreState,
    },
  ),
}));

jest.mock('@/hooks/use-tracking', () => ({
  EVENT_NAMES: jest.requireActual('@/lib/tracking').EVENT_NAMES,
  useTracking: () => ({
    trackEvent: mockTrackEvent,
  }),
}));

jest.mock('@/api/user', () => ({
  getProfileOnboarding: (...args: unknown[]) =>
    mockGetProfileOnboarding(...args),
  isProfileOnboardingStatus: (value: unknown) =>
    typeof value === 'object' &&
    value !== null &&
    'guided_available' in value &&
    'presentation' in value &&
    (value.presentation === 'blocking' || value.presentation === 'hidden'),
  skipProfileOnboarding: (...args: unknown[]) =>
    mockSkipProfileOnboarding(...args),
  updateWxcode: (...args: unknown[]) => mockUpdateWxcode(...args),
}));

jest.mock('@/lib/shifu/shifu-runtime', () => ({
  shifu: {
    EventTypes: {
      OPEN_LOGIN_MODAL: 'OPEN_LOGIN_MODAL',
      RESET_CHAPTER: 'RESET_CHAPTER',
    },
    events: {
      addEventListener: jest.fn(),
      removeEventListener: jest.fn(),
    },
  },
}));

jest.mock('./hooks/use-lesson-tree', () => ({
  useLessonTree: () => ({
    tree: mockOutlineAvailable
      ? {
          bannerInfo: null,
          titleLanguage: mockTitleLanguage,
          catalogs: [
            {
              id: 'chapter-1',
              lessons: mockLessonTreeLessons,
            },
          ],
        }
      : null,
    selectedLessonId: mockSelectedLessonId,
    loadTree: mockLoadTree,
    reloadTree: mockReloadTree,
    updateSelectedLesson: mockUpdateSelectedLesson,
    toggleCollapse: jest.fn(),
    getCurrElement: jest.fn().mockResolvedValue(null),
    updateLesson: mockUpdateLesson,
    updateChapterStatus: jest.fn(),
    getChapterByLesson: jest.fn(() => ({
      id: 'chapter-1',
    })),
    onTryLessonSelect: jest.fn(),
    getNextLessonId: jest.fn(),
  }),
}));

jest.mock('./components/navigation/NavDrawer', () => ({
  __esModule: true,
  default: (props: MockNavDrawerProps) => mockNavDrawer(props),
}));

jest.mock('./components/ChatMobileHeader', () => ({
  __esModule: true,
  default: (props: MockChatMobileHeaderProps) => mockChatMobileHeader(props),
}));

jest.mock('./components/chat/ChatUi', () => ({
  __esModule: true,
  default: (props: MockChatUiProps) => mockChatUi(props),
}));

jest.mock('./components/feedback/FeedbackModal', () => ({
  __esModule: true,
  default: () => null,
}));

jest.mock('@/components/debug/DebugConsoleOverlay', () => ({
  __esModule: true,
  default: () => null,
}));

jest.mock('@/components/profile-onboarding/LearnerProfileDialog', () => ({
  __esModule: true,
  default: (props: MockLearnerProfileDialogProps) =>
    mockLearnerProfileDialog(props),
}));

describe('ChatPage profile onboarding gate', () => {
  afterEach(() => {
    jest.useRealTimers();
  });

  beforeEach(() => {
    jest.clearAllMocks();
    mockRouteCourseId = 'course-1';
    mockLanguage = 'zh-CN';
    mockUserStoreState.userInfo = { ...defaultMockUserInfo };
    mockUserStoreState.isLoggedIn = true;
    mockUserStoreState.isInitialized = true;
    mockUserStoreState.getToken = () => 'token-1';
    mockCourseStoreState.lessonId = 'lesson-1';
    mockCourseStoreState.chapterId = 'chapter-1';
    mockUserStoreState.userInfo = {
      user_id: 'user-1',
      name: 'Old name',
      email: 'user@example.com',
      language: 'zh-CN',
    };
    mockSystemStoreState.previewMode = false;
    mockSystemStoreState.learningMode = 'read';
    mockSystemStoreState.wechatCode = '';
    mockEnvStoreState.enableWxcode = 'true';
    mockEnvStoreState.appId = 'wx-app-id';
    mockInWechat = false;
    mockInMiniProgram = false;
    sessionStorage.clear();
    mockUiLayoutStoreState.frameLayout = 'desktop';
    mockTitleLanguage = undefined;
    mockSelectedLessonId = 'lesson-1';
    mockToast.mockReset();
    mockTrackEvent.mockReset();
    mockLoadTree.mockReset().mockResolvedValue({ catalogs: [] });
    mockOutlineAvailable = true;
    mockLessonTreeLessons = [
      {
        id: 'lesson-1',
        name: 'Lesson title',
        status: 'not_started',
      },
    ];
    window.matchMedia = jest.fn().mockReturnValue({
      matches: false,
      addEventListener: jest.fn(),
      removeEventListener: jest.fn(),
      addListener: jest.fn(),
      removeListener: jest.fn(),
    });
    mockGetProfileOnboarding.mockResolvedValue(profileOnboardingStatus());
    mockSkipProfileOnboarding.mockResolvedValue({ skipped: true });
    mockReloadTree.mockResolvedValue(null);
    mockRefreshUserInfo.mockResolvedValue(undefined);
  });

  test.each([
    { previewMode: false, surface: 'published_learning', failure: 'throws' },
    { previewMode: true, surface: 'teacher_preview', failure: 'rejects' },
  ])(
    'recovers an outline failure on $surface when analytics $failure',
    async ({ previewMode, surface, failure }) => {
      mockSystemStoreState.previewMode = previewMode;
      mockOutlineAvailable = false;
      mockSelectedLessonId = '';
      mockLoadTree
        .mockRejectedValueOnce(new Error('Private outline error'))
        .mockRejectedValueOnce(new Error('Private retry error'));
      mockTrackEvent.mockImplementation(() => {
        const error = new Error('Analytics unavailable');
        if (failure === 'throws') throw error;
        return Promise.reject(error);
      });
      const view = render(<ChatPage />);
      const retry = await screen.findByRole('button', {
        name: 'retry outline',
      });
      expect(mockTrackEvent).not.toHaveBeenCalled();
      if (previewMode) {
        expect(mockGetProfileOnboarding).not.toHaveBeenCalled();
      }
      expect(screen.getByTestId('chat-ui')).toHaveAttribute(
        'data-runtime-ready',
        'false',
      );

      fireEvent.click(retry);
      await waitFor(() => {
        expect(mockTrackEvent.mock.calls).toEqual([
          ['learner_lesson_catalog_retry_attempt', { surface }],
          [
            'learner_lesson_catalog_retry_result',
            { surface, outcome: 'failed' },
          ],
        ]);
      });

      let finish!: (value: unknown) => void;
      mockLoadTree.mockReturnValueOnce(
        new Promise(resolve => {
          finish = resolve;
        }),
      );
      const retryAction = mockChatUi.mock.calls.at(-1)?.[0].onRetryOutline;
      act(() => {
        retryAction?.();
        retryAction?.();
      });
      expect(mockLoadTree).toHaveBeenCalledTimes(3);
      expect(
        screen.queryByRole('button', { name: 'retry outline' }),
      ).not.toBeInTheDocument();
      await act(async () => {
        mockOutlineAvailable = true;
        mockSelectedLessonId = 'lesson-1';
        finish({ catalogs: [] });
      });
      view.rerender(<ChatPage />);
      await waitFor(() => {
        expect(mockTrackEvent.mock.calls.slice(2)).toEqual([
          ['learner_lesson_catalog_retry_attempt', { surface }],
          [
            'learner_lesson_catalog_retry_result',
            { surface, outcome: 'success' },
          ],
        ]);
      });
      expect(
        screen.queryByRole('button', { name: 'retry outline' }),
      ).not.toBeInTheDocument();
      expect(screen.getByTestId('chat-ui')).toHaveAttribute(
        'data-lesson-id',
        'lesson-1',
      );
    },
  );

  test('records a published outline retry for a guest', async () => {
    mockUserStoreState.isLoggedIn = false;
    mockOutlineAvailable = false;
    mockLoadTree
      .mockResolvedValueOnce(null)
      .mockImplementationOnce(async () => {
        mockOutlineAvailable = true;
        return { catalogs: [] };
      });

    render(<ChatPage />);
    const retry = await screen.findByRole('button', { name: 'retry outline' });
    expect(mockTrackEvent).not.toHaveBeenCalled();
    fireEvent.click(retry);

    await waitFor(() =>
      expect(mockTrackEvent.mock.calls).toEqual([
        [
          'learner_lesson_catalog_retry_attempt',
          { surface: 'published_learning' },
        ],
        [
          'learner_lesson_catalog_retry_result',
          { surface: 'published_learning', outcome: 'success' },
        ],
      ]),
    );
    expect(mockGetProfileOnboarding).not.toHaveBeenCalled();
    expect(screen.getByTestId('chat-ui')).toHaveAttribute(
      'data-runtime-ready',
      'true',
    );
  });

  test.each(['language change', 'purchase'])(
    'keeps the classroom usable when the outline refresh after %s is rejected',
    async trigger => {
      mockReloadTree.mockRejectedValueOnce(new Error('Private outline error'));
      const view = render(<ChatPage />);
      const chat = await screen.findByTestId('chat-ui');
      await waitFor(() =>
        expect(chat).toHaveAttribute('data-runtime-ready', 'true'),
      );

      if (trigger === 'language change') {
        mockLanguage = 'en-US';
        view.rerender(<ChatPage />);
      } else {
        act(() => mockChatUi.mock.calls.at(-1)?.[0].onPurchased?.());
      }

      await waitFor(() => expect(mockReloadTree).toHaveBeenCalledTimes(1));
      expect(chat).toHaveAttribute('data-runtime-ready', 'true');
      expect(chat).toHaveAttribute('data-lesson-id', 'lesson-1');
      expect(
        screen.queryByRole('button', { name: 'retry outline' }),
      ).not.toBeInTheDocument();
      expect(mockTrackEvent).not.toHaveBeenCalled();
    },
  );

  test.each(['empty response', 'rejection'])(
    'shows recovery after a reset refresh %s supersedes the initial load',
    async failure => {
      mockOutlineAvailable = false;
      let finishInitial!: (value: unknown) => void;
      mockLoadTree.mockReturnValueOnce(
        new Promise(resolve => {
          finishInitial = resolve;
        }),
      );
      if (failure === 'rejection') {
        mockReloadTree.mockRejectedValueOnce(new Error('Private reset error'));
      } else {
        mockReloadTree.mockResolvedValueOnce(null);
      }

      render(<ChatPage />);
      await screen.findByTestId('chat-ui');
      const reset = getResetChapterEventHandler();
      expect(reset).toBeDefined();
      await act(async () => {
        await reset?.(
          new CustomEvent('RESET_CHAPTER', {
            detail: { chapter_id: 'chapter-1', lesson_id: 'lesson-1' },
          }),
        );
        finishInitial(undefined);
      });

      expect(
        screen.getByRole('button', { name: 'retry outline' }),
      ).toBeVisible();
      expect(mockTrackEvent).not.toHaveBeenCalled();
    },
  );

  test('does not emit a retry outcome after leaving the classroom', async () => {
    mockSystemStoreState.previewMode = true;
    mockOutlineAvailable = false;
    mockLoadTree.mockResolvedValueOnce(null);
    let finish!: (value: unknown) => void;
    mockLoadTree.mockReturnValueOnce(
      new Promise(resolve => {
        finish = resolve;
      }),
    );
    const view = render(<ChatPage />);
    fireEvent.click(
      await screen.findByRole('button', { name: 'retry outline' }),
    );
    view.unmount();
    await act(async () => finish({ catalogs: [] }));
    expect(mockTrackEvent.mock.calls).toEqual([
      ['learner_lesson_catalog_retry_attempt', { surface: 'teacher_preview' }],
    ]);
  });

  test('keeps the lesson shell visible without starting runtime while eligibility loads', async () => {
    let resolveStatus: (value: unknown) => void = () => {};
    mockGetProfileOnboarding.mockReturnValue(
      new Promise(resolve => {
        resolveStatus = resolve;
      }),
    );

    render(<ChatPage />);

    await waitFor(() => expect(mockGetProfileOnboarding).toHaveBeenCalled());
    expect(screen.getByTestId('chat-ui')).toHaveAttribute(
      'data-runtime-ready',
      'false',
    );

    resolveStatus(profileOnboardingStatus());

    await waitFor(() => {
      expect(screen.getByTestId('chat-ui')).toHaveAttribute(
        'data-runtime-ready',
        'true',
      );
    });
  });

  test('keeps the chat runtime blocked until onboarding completion refreshes user info', async () => {
    mockGetProfileOnboarding.mockResolvedValue(
      profileOnboardingStatus({
        should_show: true,
        presentation: 'blocking',
      }),
    );

    render(<ChatPage />);

    const dialog = await screen.findByTestId('learner-profile-dialog');
    expect(dialog).toHaveAttribute('data-auto-start-collection', 'true');
    expect(dialog).toHaveAttribute('data-exit-policy', 'blocking');
    expect(dialog).toHaveAttribute('data-presentation', 'blocking');
    expect(dialog).toHaveAttribute('data-status-presentation', 'blocking');
    expect(screen.getByTestId('chat-ui')).toHaveAttribute(
      'data-runtime-ready',
      'false',
    );

    fireEvent.click(
      screen.getByRole('button', { name: completeOnboardingLabel }),
    );

    await waitFor(() => expect(mockRefreshUserInfo).toHaveBeenCalled());
    await waitFor(() => {
      expect(screen.getByTestId('chat-ui')).toHaveAttribute(
        'data-runtime-ready',
        'true',
      );
    });
    expect(screen.queryByTestId('learner-profile-dialog')).toBeNull();

    fireEvent.click(
      screen.getByRole('button', { name: openLearnerProfileLabel }),
    );
    expect(screen.getByTestId('learner-profile-dialog')).toHaveAttribute(
      'data-auto-start-collection',
      'false',
    );
    expect(screen.getByTestId('learner-profile-dialog')).toHaveAttribute(
      'data-exit-policy',
      'dismissible',
    );
    fireEvent.click(screen.getByRole('button', { name: laterLabel }));
    await waitFor(() => {
      expect(screen.queryByTestId('learner-profile-dialog')).toBeNull();
    });
  });

  test('ignores a direct dismiss while blocking onboarding is still eligible', async () => {
    mockGetProfileOnboarding.mockResolvedValue(
      profileOnboardingStatus({
        should_show: true,
        presentation: 'blocking',
      }),
    );

    render(<ChatPage />);

    await screen.findByTestId('learner-profile-dialog');
    fireEvent.click(
      screen.getByRole('button', { name: dismissOnboardingLabel }),
    );

    expect(screen.getByTestId('learner-profile-dialog')).toHaveAttribute(
      'data-exit-policy',
      'blocking',
    );
    expect(screen.getByTestId('chat-ui')).toHaveAttribute(
      'data-runtime-ready',
      'false',
    );
    expect(mockSkipProfileOnboarding).not.toHaveBeenCalled();
  });

  test('fails open for a retired non-blocking status response', async () => {
    mockGetProfileOnboarding.mockResolvedValue(
      profileOnboardingStatus({
        should_show: true,
        presentation: 'non_blocking',
      }),
    );

    render(<ChatPage />);

    await waitFor(() => {
      expect(screen.getByTestId('chat-ui')).toHaveAttribute(
        'data-runtime-ready',
        'true',
      );
    });
    expect(screen.queryByTestId('learner-profile-dialog')).toBeNull();

    fireEvent.click(
      screen.getByRole('button', { name: openLearnerProfileLabel }),
    );
    expect(screen.getByTestId('learner-profile-dialog')).toHaveAttribute(
      'data-auto-start-collection',
      'false',
    );
    expect(screen.getByTestId('learner-profile-dialog')).toHaveAttribute(
      'data-exit-policy',
      'dismissible',
    );
  });

  test('releases blocking runtime only after defer succeeds and the dialog closes itself', async () => {
    let resolveSkip: (value: { skipped: boolean }) => void = () => {};
    mockSkipProfileOnboarding.mockReturnValue(
      new Promise(resolve => {
        resolveSkip = resolve;
      }),
    );
    mockGetProfileOnboarding.mockResolvedValue(
      profileOnboardingStatus({
        should_show: true,
        presentation: 'blocking',
      }),
    );

    render(<ChatPage />);
    await screen.findByTestId('learner-profile-dialog');
    expect(screen.getByTestId('chat-ui')).toHaveAttribute(
      'data-runtime-ready',
      'false',
    );

    fireEvent.click(screen.getByRole('button', { name: skipOnboardingLabel }));

    expect(mockSkipProfileOnboarding).toHaveBeenCalledWith('session-1');
    expect(screen.getByTestId('learner-profile-dialog')).toBeInTheDocument();
    expect(screen.getByTestId('chat-ui')).toHaveAttribute(
      'data-runtime-ready',
      'false',
    );

    await act(async () => {
      resolveSkip({ skipped: true });
    });

    await waitFor(() => {
      expect(screen.queryByTestId('learner-profile-dialog')).toBeNull();
    });
    expect(screen.getByTestId('chat-ui')).toHaveAttribute(
      'data-runtime-ready',
      'true',
    );
  });

  test.each([
    ['old backend', { enabled: true, should_show: true, markdownflow: '?[Q]' }],
    ['hidden presentation', profileOnboardingStatus({ should_show: true })],
    [
      'disabled guided config',
      profileOnboardingStatus({
        enabled: false,
        should_show: true,
        presentation: 'blocking',
      }),
    ],
    [
      'guided unavailable',
      profileOnboardingStatus({
        should_show: true,
        presentation: 'blocking',
        guided_available: false,
      }),
    ],
  ])('fails open without a modal for %s', async (_caseName, status) => {
    mockGetProfileOnboarding.mockResolvedValue(status);

    render(<ChatPage />);

    expect(await screen.findByTestId('chat-ui')).toBeInTheDocument();
    expect(
      screen.queryByTestId('learner-profile-dialog'),
    ).not.toBeInTheDocument();
  });

  test('resets the gate and ignores a stale status after the account changes', async () => {
    let resolveFirstStatus: (value: unknown) => void = () => undefined;
    mockGetProfileOnboarding
      .mockImplementationOnce(
        () =>
          new Promise(resolve => {
            resolveFirstStatus = resolve;
          }),
      )
      .mockResolvedValueOnce(profileOnboardingStatus());

    const { rerender } = render(<ChatPage />);
    await waitFor(() =>
      expect(mockGetProfileOnboarding).toHaveBeenCalledTimes(1),
    );

    mockUserStoreState.userInfo = {
      ...defaultMockUserInfo,
      user_id: 'user-2',
      email: 'second@example.com',
    };
    mockUserStoreState.getToken = () => 'token-2';
    rerender(<ChatPage />);

    await waitFor(() =>
      expect(mockGetProfileOnboarding).toHaveBeenCalledTimes(2),
    );
    expect(await screen.findByTestId('chat-ui')).toBeInTheDocument();

    await act(async () => {
      resolveFirstStatus(
        profileOnboardingStatus({
          should_show: true,
          presentation: 'blocking',
        }),
      );
    });
    expect(
      screen.queryByTestId('learner-profile-dialog'),
    ).not.toBeInTheDocument();
  });

  test('uses the classroom drawer on a narrow desktop and restores the sidebar on resize', async () => {
    mockSystemStoreState.learningMode = 'classroom';
    mockUiLayoutStoreState.frameLayout = 'tablet';
    const { rerender } = render(<ChatPage />);
    const catalog = await screen.findByRole('button', { name: 'Catalog' });
    expect(screen.queryByText(openLearnerProfileLabel)).toBeNull();
    expect(
      screen.getByRole('button', { name: /lessonPdfDownload/ }),
    ).toBeVisible();
    expect(mockTrackEvent).not.toHaveBeenCalled();
    const current = mockChatUi.mock.lastCall![0];
    const onDownload = jest.fn();
    act(() =>
      current.onLessonPdfActionChange?.({
        lessonId: current.lessonId!,
        onDownload,
        isFollowUpStreaming: false,
        isPreparing: false,
      }),
    );
    fireEvent.click(screen.getByRole('button', { name: /lessonPdfDownload/ }));
    expect(onDownload).toHaveBeenCalledTimes(1);
    mockTrackEvent
      .mockImplementationOnce(() => {
        throw new Error('tracking unavailable');
      })
      .mockRejectedValueOnce(new Error('tracking unavailable'));
    fireEvent.click(catalog);
    expect(screen.getByText(openLearnerProfileLabel)).toBeVisible();
    fireEvent.click(catalog);
    expect(screen.queryByText(openLearnerProfileLabel)).toBeNull();
    fireEvent.click(catalog);
    act(() =>
      mockNavDrawer.mock.lastCall?.[0].onLessonSelect?.({ id: 'lesson-2' }),
    );
    expect(screen.queryByText(openLearnerProfileLabel)).toBeNull();
    mockUiLayoutStoreState.frameLayout = 'desktop';
    rerender(<ChatPage />);
    expect(screen.getByText(openLearnerProfileLabel)).toBeVisible();
    expect(screen.queryByTestId('mobile-header')).toBeNull();
    expect(mockTrackEvent.mock.calls).toEqual([
      ['learner_lesson_pdf_download', {}],
      ['nav_top_expand', {}],
      ['nav_top_collapse', {}],
      ['nav_top_expand', {}],
    ]);
  });

  test.each([
    { audience: 'guest', previewMode: false, isLoggedIn: false },
    { audience: 'teacher preview', previewMode: true, isLoggedIn: true },
  ])(
    'records compact catalog toggles for a loaded $audience course',
    async ({ previewMode, isLoggedIn }) => {
      mockSystemStoreState.learningMode = 'classroom';
      mockSystemStoreState.previewMode = previewMode;
      mockUserStoreState.isLoggedIn = isLoggedIn;
      mockUiLayoutStoreState.frameLayout = 'tablet';

      render(<ChatPage />);
      fireEvent.click(await screen.findByRole('button', { name: 'Catalog' }));

      expect(screen.getByText(openLearnerProfileLabel)).toBeVisible();
      expect(mockTrackEvent.mock.calls).toEqual([['nav_top_expand', {}]]);
    },
  );

  test('records compact catalog toggles while the outline request is still pending', async () => {
    mockSystemStoreState.learningMode = 'classroom';
    mockUiLayoutStoreState.frameLayout = 'tablet';
    mockOutlineAvailable = false;
    mockSelectedLessonId = '';
    let finishOutline: (value: unknown) => void = () => {};
    mockLoadTree.mockReturnValue(
      new Promise(resolve => {
        finishOutline = resolve;
      }),
    );

    try {
      render(<ChatPage />);
      const catalog = await screen.findByRole('button', { name: 'Catalog' });
      expect(
        screen.queryByRole('button', { name: 'retry outline' }),
      ).not.toBeInTheDocument();

      fireEvent.click(catalog);

      expect(screen.getByText(openLearnerProfileLabel)).toBeVisible();
      expect(mockTrackEvent.mock.calls).toEqual([['nav_top_expand', {}]]);
    } finally {
      await act(async () => {
        finishOutline({ catalogs: [] });
      });
    }
  });

  test('does not record compact catalog toggles after the outline request fails', async () => {
    mockSystemStoreState.learningMode = 'classroom';
    mockUiLayoutStoreState.frameLayout = 'tablet';
    mockOutlineAvailable = false;
    mockSelectedLessonId = '';
    mockLoadTree.mockRejectedValueOnce(new Error('Private outline error'));

    render(<ChatPage />);
    const catalog = await screen.findByRole('button', { name: 'Catalog' });
    await screen.findByRole('button', { name: 'retry outline' });

    fireEvent.click(catalog);
    expect(screen.getByText(openLearnerProfileLabel)).toBeVisible();
    expect(mockTrackEvent).not.toHaveBeenCalled();

    fireEvent.click(catalog);
    expect(screen.queryByText(openLearnerProfileLabel)).toBeNull();
    expect(mockTrackEvent).not.toHaveBeenCalled();
  });

  test('closes the compact classroom catalog and shows the slide when the open lesson is selected again', async () => {
    mockSystemStoreState.learningMode = 'classroom';
    mockUiLayoutStoreState.frameLayout = 'tablet';
    const navigationEvents: Event[] = [];
    const recordNavigation = (event: Event) => {
      navigationEvents.push(event);
    };
    events.addEventListener(
      EVENT_NAMES.GO_TO_NAVIGATION_NODE,
      recordNavigation,
    );

    try {
      render(<ChatPage />);
      const catalog = await screen.findByRole('button', { name: 'Catalog' });
      fireEvent.click(catalog);

      expect(screen.getByText(openLearnerProfileLabel)).toBeVisible();
      expect(screen.getByTestId('chat-ui')).toHaveClass('invisible');

      act(() => {
        mockNavDrawer.mock.lastCall?.[0].onLessonSelect?.({ id: 'lesson-1' });
      });

      expect({
        catalogOpen: screen.queryByText(openLearnerProfileLabel) !== null,
        slideHidden: screen
          .getByTestId('chat-ui')
          .classList.contains('invisible'),
        navigationEvents,
      }).toEqual({
        catalogOpen: false,
        slideHidden: false,
        navigationEvents: [],
      });
    } finally {
      events.removeEventListener(
        EVENT_NAMES.GO_TO_NAVIGATION_NODE,
        recordNavigation,
      );
    }
  });

  test('keeps phone classroom catalog toggles outside desktop navigation counts', async () => {
    mockSystemStoreState.learningMode = 'classroom';
    mockUiLayoutStoreState.frameLayout = 'mobile';
    render(<ChatPage />);
    const catalog = await screen.findByRole('button', { name: 'Catalog' });
    expect(
      screen.queryByRole('button', { name: /lessonPdfDownload/ }),
    ).toBeNull();
    fireEvent.click(catalog);
    fireEvent.click(catalog);
    expect(mockTrackEvent).not.toHaveBeenCalled();
  });

  test('starts with a closed catalog when resizing a classroom from desktop to tablet', async () => {
    mockSystemStoreState.learningMode = 'classroom';
    mockUiLayoutStoreState.frameLayout = 'desktop';
    const { rerender } = render(<ChatPage />);
    expect(await screen.findByText(openLearnerProfileLabel)).toBeVisible();

    mockUiLayoutStoreState.frameLayout = 'tablet';
    rerender(<ChatPage />);
    const catalog = screen.getByRole('button', { name: 'Catalog' });
    expect(screen.queryByText(openLearnerProfileLabel)).toBeNull();
    expect(mockTrackEvent).not.toHaveBeenCalled();

    fireEvent.click(catalog);
    expect(screen.getByText(openLearnerProfileLabel)).toBeVisible();

    mockUiLayoutStoreState.frameLayout = 'desktop';
    rerender(<ChatPage />);
    expect(screen.getByText(openLearnerProfileLabel)).toBeVisible();

    mockUiLayoutStoreState.frameLayout = 'tablet';
    rerender(<ChatPage />);
    expect(screen.queryByText(openLearnerProfileLabel)).toBeNull();
    expect(mockTrackEvent.mock.calls).toEqual([['nav_top_expand', {}]]);
  });

  test('passes the resolved selected lesson id to chat headers when the store id is stale', async () => {
    mockUiLayoutStoreState.frameLayout = 'mobile';
    mockCourseStoreState.lessonId = 'lesson-old';
    mockSelectedLessonId = 'lesson-new';
    mockLessonTreeLessons = [
      {
        id: 'lesson-new',
        name: 'New lesson title',
        status: 'not_started',
      },
    ];

    render(<ChatPage />);

    const mobileHeader = await screen.findByTestId('mobile-header');
    expect(mobileHeader).toHaveAttribute('data-lesson-id', 'lesson-new');
    expect(mobileHeader).toHaveAttribute(
      'data-lesson-title',
      'New lesson title',
    );

    const chatUi = await screen.findByTestId('chat-ui');
    expect(chatUi).toHaveAttribute('data-lesson-id', 'lesson-new');
  });

  test('passes the guide title language to both learner header components', async () => {
    mockUiLayoutStoreState.frameLayout = 'mobile';
    mockTitleLanguage = 'en-US';

    render(<ChatPage />);

    expect(await screen.findByTestId('mobile-header')).toHaveAttribute(
      'data-title-language',
      'en-US',
    );
    expect(screen.getByTestId('chat-ui')).toHaveAttribute(
      'data-title-language',
      'en-US',
    );
  });

  test('preserves an unavailable Live follow-up mode without a text fallback', async () => {
    mockLessonTreeLessons = [
      {
        id: 'lesson-1',
        name: 'Live lesson',
        status: 'not_started',
        follow_up_mode: 'disabled',
      },
    ];

    render(<ChatPage />);

    expect(await screen.findByTestId('chat-ui')).toHaveAttribute(
      'data-follow-up-mode',
      'disabled',
    );
  });

  test.each([
    { result: { catalogs: [] }, retryVisible: false },
    { result: null, retryVisible: true },
  ])(
    'sets outline recovery visibility to $retryVisible after a reset reload',
    async ({ result, retryVisible }) => {
      mockOutlineAvailable = false;
      mockLoadTree.mockResolvedValueOnce(null);
      mockReloadTree.mockImplementationOnce(async () => {
        mockOutlineAvailable = result !== null;
        return result;
      });

      render(<ChatPage />);
      await screen.findByRole('button', { name: 'retry outline' });

      const reset = getResetChapterEventHandler();
      expect(reset).toBeDefined();
      await act(async () => {
        await reset?.(
          new CustomEvent('RESET_CHAPTER', {
            detail: { chapter_id: 'chapter-1', lesson_id: 'lesson-1' },
          }),
        );
      });

      const retry = screen.queryByRole('button', { name: 'retry outline' });
      expect(Boolean(retry)).toBe(retryVisible);
      expect(mockLoadTree).toHaveBeenCalledTimes(1);
      expect(mockTrackEvent).not.toHaveBeenCalled();
    },
  );

  test('lets a newer explicit outline retry report its result after a reset reload', async () => {
    mockOutlineAvailable = false;
    let finishRetry!: (value: unknown) => void;
    mockLoadTree.mockResolvedValueOnce(null).mockReturnValueOnce(
      new Promise(resolve => {
        finishRetry = resolve;
      }),
    );
    let finishReload!: (value: unknown) => void;
    mockReloadTree.mockReturnValueOnce(
      new Promise(resolve => {
        finishReload = resolve;
      }),
    );

    render(<ChatPage />);
    const retry = await screen.findByRole('button', { name: 'retry outline' });
    const reset = getResetChapterEventHandler();
    expect(reset).toBeDefined();
    const resetResult = reset?.(
      new CustomEvent('RESET_CHAPTER', {
        detail: { chapter_id: 'chapter-1', lesson_id: 'lesson-1' },
      }),
    );

    fireEvent.click(retry);
    await act(async () => {
      finishReload({ catalogs: [] });
      await resetResult;
    });
    await act(async () => finishRetry(null));

    expect(screen.getByRole('button', { name: 'retry outline' })).toBeVisible();
    expect(mockTrackEvent.mock.calls).toEqual([
      [
        'learner_lesson_catalog_retry_attempt',
        { surface: 'published_learning' },
      ],
      [
        'learner_lesson_catalog_retry_result',
        { surface: 'published_learning', outcome: 'failed' },
      ],
    ]);
  });

  test('reloads a retaken lesson and selects it after the reset request', async () => {
    let resolveReloadTree: (value: unknown) => void = () => {};
    mockReloadTree.mockReturnValueOnce(
      new Promise(resolve => {
        resolveReloadTree = resolve;
      }),
    );

    render(<ChatPage />);

    await screen.findByTestId('chat-ui');

    const resetChapterEventHandler = getResetChapterEventHandler();

    expect(resetChapterEventHandler).toBeDefined();

    const resetPromise = resetChapterEventHandler?.(
      new CustomEvent('RESET_CHAPTER', {
        detail: {
          chapter_id: 'chapter-1',
          lesson_id: 'lesson-1',
        },
      }),
    );

    expect(mockReloadTree).toHaveBeenCalledWith('chapter-1', 'lesson-1');
    expect(mockUpdateLesson).not.toHaveBeenCalled();

    resolveReloadTree(null);
    await resetPromise;

    expect(mockUpdateSelectedLesson).toHaveBeenCalledWith('lesson-1', true);
  });

  test('keeps the completed retake reported by the server after a reset retry', async () => {
    mockReloadTree.mockResolvedValueOnce({
      catalogs: [
        {
          id: 'chapter-1',
          lessons: [
            { id: 'lesson-1', status: 'completed', status_value: 'completed' },
          ],
        },
      ],
    });
    render(<ChatPage />);
    await screen.findByTestId('chat-ui');

    const reset = getResetChapterEventHandler();
    expect(reset).toBeDefined();
    await act(async () => {
      await reset?.(
        new CustomEvent('RESET_CHAPTER', {
          detail: { chapter_id: 'chapter-1', lesson_id: 'lesson-1' },
        }),
      );
    });
    expect(mockUpdateLesson).not.toHaveBeenCalled();
    expect(mockUpdateSelectedLesson).toHaveBeenCalledWith('lesson-1', true);
  });

  test.each(['course change', 'unmount', 'superseded'])(
    'ignores a reset reload continuation after %s',
    async reason => {
      let finishReload!: (value: unknown) => void;
      mockReloadTree.mockReturnValueOnce(
        new Promise(resolve => {
          finishReload = resolve;
        }),
      );
      const view = render(<ChatPage />);
      await screen.findByTestId('chat-ui');

      const reset = getResetChapterEventHandler();
      expect(reset).toBeDefined();
      const resetResult = reset?.(
        new CustomEvent('RESET_CHAPTER', {
          detail: { chapter_id: 'chapter-1', lesson_id: 'lesson-old' },
        }),
      );
      if (reason === 'course change') {
        mockRouteCourseId = 'course-2';
        view.rerender(<ChatPage />);
      } else if (reason === 'unmount') {
        view.unmount();
      }
      await act(async () => {
        finishReload(reason === 'superseded' ? undefined : { catalogs: [] });
        await resetResult;
      });

      expect(mockUpdateSelectedLesson).not.toHaveBeenCalledWith(
        'lesson-old',
        true,
      );
      expect(mockUpdateLessonId).not.toHaveBeenCalledWith('lesson-old');
    },
  );

  test('keeps blocking and surfaces the backend error when defer fails', async () => {
    mockGetProfileOnboarding.mockResolvedValue(
      profileOnboardingStatus({
        should_show: true,
        presentation: 'blocking',
      }),
    );
    mockSkipProfileOnboarding.mockRejectedValue(new Error('暂时无法延后'));

    render(<ChatPage />);

    await screen.findByTestId('learner-profile-dialog');
    fireEvent.click(screen.getByRole('button', { name: skipOnboardingLabel }));

    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent('暂时无法延后');
    });
    expect(screen.getByTestId('learner-profile-dialog')).toHaveAttribute(
      'data-exit-policy',
      'blocking',
    );
    expect(screen.getByTestId('chat-ui')).toHaveAttribute(
      'data-runtime-ready',
      'false',
    );
  });

  test('starts runtime and reports delayed user refresh after guided submission', async () => {
    mockGetProfileOnboarding.mockResolvedValue(
      profileOnboardingStatus({
        should_show: true,
        presentation: 'blocking',
      }),
    );
    mockRefreshUserInfo.mockRejectedValue(new Error('refresh delayed'));

    render(<ChatPage />);

    await screen.findByTestId('learner-profile-dialog');
    fireEvent.click(
      screen.getByRole('button', { name: completeOnboardingLabel }),
    );

    await waitFor(() => {
      expect(mockToast).toHaveBeenCalledWith({
        title: 'module.profileOnboarding.refreshPending',
      });
    });
    expect(screen.queryByTestId('learner-profile-dialog')).toBeNull();
    expect(screen.getByTestId('chat-ui')).toHaveAttribute(
      'data-runtime-ready',
      'true',
    );
  });

  test('shows a toast and unblocks chat when onboarding status load fails', async () => {
    mockGetProfileOnboarding.mockRejectedValue(new Error('画像配置暂时不可用'));

    render(<ChatPage />);

    await waitFor(() => {
      expect(mockToast).toHaveBeenCalledWith({
        title: '画像配置暂时不可用',
        variant: 'destructive',
      });
    });
    expect(screen.getByTestId('chat-ui')).toHaveAttribute(
      'data-runtime-ready',
      'true',
    );
    expect(
      screen.queryByTestId('learner-profile-dialog'),
    ).not.toBeInTheDocument();
  });

  test('fails open when onboarding eligibility never settles', async () => {
    jest.useFakeTimers();
    mockGetProfileOnboarding.mockReturnValue(new Promise(() => undefined));

    render(<ChatPage />);

    expect(mockGetProfileOnboarding).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId('chat-ui')).toHaveAttribute(
      'data-runtime-ready',
      'false',
    );

    await act(async () => {
      jest.advanceTimersByTime(PROFILE_ONBOARDING_ELIGIBILITY_TIMEOUT_MS);
      await Promise.resolve();
    });

    expect(screen.getByTestId('chat-ui')).toHaveAttribute(
      'data-runtime-ready',
      'true',
    );
    expect(screen.queryByTestId('learner-profile-dialog')).toBeNull();
    expect(mockToast).toHaveBeenCalledWith({
      title: 'module.profileOnboarding.loadFailed',
      variant: 'destructive',
    });
  });

  test('opens settings as a dialog without replacing the lesson runtime', async () => {
    render(<ChatPage />);

    await waitFor(() => {
      expect(screen.getByTestId('chat-ui')).toHaveAttribute(
        'data-runtime-ready',
        'true',
      );
    });
    fireEvent.click(
      screen.getByRole('button', { name: openLearnerProfileLabel }),
    );

    const dialog = screen.getByTestId('learner-profile-dialog');
    expect(dialog).toHaveAttribute('data-exit-policy', 'dismissible');
    expect(screen.getByTestId('chat-ui')).toHaveAttribute(
      'data-runtime-ready',
      'true',
    );
    fireEvent.click(screen.getByRole('button', { name: laterLabel }));
    await waitFor(() => {
      expect(screen.queryByTestId('learner-profile-dialog')).toBeNull();
    });
  });

  test('keeps the active onboarding dialog mounted when the menu entry is used', async () => {
    mockGetProfileOnboarding.mockResolvedValue(
      profileOnboardingStatus({
        should_show: true,
        presentation: 'blocking',
      }),
    );

    render(<ChatPage />);

    expect(await screen.findByTestId('learner-profile-dialog')).toHaveAttribute(
      'data-exit-policy',
      'blocking',
    );
    fireEvent.change(screen.getByLabelText('mock learner draft'), {
      target: { value: 'answer already in progress' },
    });
    fireEvent.click(
      screen.getByRole('button', { name: openLearnerProfileLabel }),
    );
    expect(screen.getByTestId('learner-profile-dialog')).toHaveAttribute(
      'data-exit-policy',
      'blocking',
    );
    expect(screen.getByLabelText('mock learner draft')).toHaveValue(
      'answer already in progress',
    );

    fireEvent.click(
      screen.getByRole('button', { name: completeOnboardingLabel }),
    );

    await waitFor(() => {
      expect(screen.queryByTestId('learner-profile-dialog')).toBeNull();
      expect(screen.getByTestId('chat-ui')).toHaveAttribute(
        'data-runtime-ready',
        'true',
      );
    });
    expect(mockRefreshUserInfo).toHaveBeenCalledTimes(1);
  });

  test('keeps runtime paused after settings dismiss until pending eligibility completes', async () => {
    let resolveStatus: (value: unknown) => void = () => undefined;
    mockGetProfileOnboarding.mockReturnValue(
      new Promise(resolve => {
        resolveStatus = resolve;
      }),
    );

    render(<ChatPage />);

    await waitFor(() => expect(mockGetProfileOnboarding).toHaveBeenCalled());
    expect(screen.getByTestId('chat-ui')).toHaveAttribute(
      'data-runtime-ready',
      'false',
    );
    fireEvent.click(
      screen.getByRole('button', { name: openLearnerProfileLabel }),
    );
    expect(screen.getByTestId('learner-profile-dialog')).toHaveAttribute(
      'data-exit-policy',
      'dismissible',
    );
    expect(screen.getByTestId('chat-ui')).toHaveAttribute(
      'data-runtime-ready',
      'false',
    );

    fireEvent.click(screen.getByRole('button', { name: laterLabel }));
    await waitFor(() => {
      expect(screen.queryByTestId('learner-profile-dialog')).toBeNull();
    });
    expect(screen.getByTestId('chat-ui')).toHaveAttribute(
      'data-runtime-ready',
      'false',
    );

    await act(async () => {
      resolveStatus(profileOnboardingStatus());
    });

    expect(screen.queryByTestId('learner-profile-dialog')).toBeNull();
    expect(screen.getByTestId('chat-ui')).toHaveAttribute(
      'data-runtime-ready',
      'true',
    );
  });

  test('releases runtime when negative eligibility arrives with settings still open', async () => {
    let resolveStatus: (value: unknown) => void = () => undefined;
    mockGetProfileOnboarding.mockReturnValue(
      new Promise(resolve => {
        resolveStatus = resolve;
      }),
    );

    render(<ChatPage />);

    await waitFor(() => expect(mockGetProfileOnboarding).toHaveBeenCalled());
    fireEvent.click(
      screen.getByRole('button', { name: openLearnerProfileLabel }),
    );
    await act(async () => {
      resolveStatus(profileOnboardingStatus());
    });

    expect(screen.getByTestId('learner-profile-dialog')).toHaveAttribute(
      'data-exit-policy',
      'dismissible',
    );
    expect(screen.getByTestId('chat-ui')).toHaveAttribute(
      'data-runtime-ready',
      'true',
    );
  });

  test('opens guided onboarding when positive eligibility arrives after settings dismiss', async () => {
    let resolveStatus: (value: unknown) => void = () => undefined;
    mockGetProfileOnboarding.mockReturnValue(
      new Promise(resolve => {
        resolveStatus = resolve;
      }),
    );

    render(<ChatPage />);

    await waitFor(() => expect(mockGetProfileOnboarding).toHaveBeenCalled());
    fireEvent.click(
      screen.getByRole('button', { name: openLearnerProfileLabel }),
    );
    fireEvent.click(screen.getByRole('button', { name: laterLabel }));
    await waitFor(() => {
      expect(screen.queryByTestId('learner-profile-dialog')).toBeNull();
    });

    await act(async () => {
      resolveStatus(
        profileOnboardingStatus({
          should_show: true,
          presentation: 'blocking',
        }),
      );
    });

    expect(screen.getByTestId('learner-profile-dialog')).toHaveAttribute(
      'data-exit-policy',
      'blocking',
    );
    expect(screen.getByTestId('chat-ui')).toHaveAttribute(
      'data-runtime-ready',
      'false',
    );
  });

  test('upgrades an open menu dialog in place when blocking eligibility arrives', async () => {
    let resolveStatus: (value: unknown) => void = () => undefined;
    mockGetProfileOnboarding.mockReturnValue(
      new Promise(resolve => {
        resolveStatus = resolve;
      }),
    );

    render(<ChatPage />);

    await waitFor(() => expect(mockGetProfileOnboarding).toHaveBeenCalled());
    fireEvent.click(
      screen.getByRole('button', { name: openLearnerProfileLabel }),
    );
    fireEvent.change(screen.getByLabelText('mock learner draft'), {
      target: { value: 'keep this settings draft' },
    });

    await act(async () => {
      resolveStatus(
        profileOnboardingStatus({
          should_show: true,
          presentation: 'blocking',
        }),
      );
    });

    expect(screen.getByTestId('learner-profile-dialog')).toHaveAttribute(
      'data-exit-policy',
      'blocking',
    );
    expect(screen.getByTestId('chat-ui')).toHaveAttribute(
      'data-runtime-ready',
      'false',
    );
    expect(screen.getByLabelText('mock learner draft')).toHaveValue(
      'keep this settings draft',
    );
    expect(
      screen.queryByRole('button', { name: laterLabel }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: skipOnboardingLabel }),
    ).toBeInTheDocument();
    expect(screen.getByTestId('chat-ui')).toHaveAttribute(
      'data-runtime-ready',
      'false',
    );
  });

  test('canonical save resolves the gate and ignores late eligibility', async () => {
    let resolveStatus: (value: unknown) => void = () => undefined;
    mockGetProfileOnboarding.mockReturnValue(
      new Promise(resolve => {
        resolveStatus = resolve;
      }),
    );

    render(<ChatPage />);

    await waitFor(() => expect(mockGetProfileOnboarding).toHaveBeenCalled());
    fireEvent.click(
      screen.getByRole('button', { name: openLearnerProfileLabel }),
    );
    expect(screen.getByTestId('chat-ui')).toHaveAttribute(
      'data-runtime-ready',
      'false',
    );
    fireEvent.click(
      screen.getByRole('button', { name: saveLearnerProfileLabel }),
    );

    await waitFor(() => {
      expect(screen.queryByTestId('learner-profile-dialog')).toBeNull();
      expect(screen.getByTestId('chat-ui')).toHaveAttribute(
        'data-runtime-ready',
        'true',
      );
    });

    await act(async () => {
      resolveStatus(
        profileOnboardingStatus({
          should_show: true,
          presentation: 'blocking',
        }),
      );
    });

    expect(screen.queryByTestId('learner-profile-dialog')).toBeNull();
    expect(screen.getByTestId('chat-ui')).toHaveAttribute(
      'data-runtime-ready',
      'true',
    );
  });

  test('closes stale profile UI and reloads eligibility after account switch', async () => {
    mockGetProfileOnboarding.mockResolvedValue(
      profileOnboardingStatus({
        should_show: true,
        presentation: 'blocking',
      }),
    );

    const { rerender } = render(<ChatPage />);

    expect(
      await screen.findByTestId('learner-profile-dialog'),
    ).toBeInTheDocument();
    mockGetProfileOnboarding.mockResolvedValue(profileOnboardingStatus());
    mockUserStoreState.userInfo = {
      ...defaultMockUserInfo,
      user_id: 'user-2',
    };

    rerender(<ChatPage />);

    await waitFor(() => {
      expect(mockGetProfileOnboarding).toHaveBeenCalledTimes(2);
      expect(screen.queryByTestId('learner-profile-dialog')).toBeNull();
      expect(screen.getByTestId('chat-ui')).toHaveAttribute(
        'data-runtime-ready',
        'true',
      );
    });
  });

  test('pauses runtime immediately when a ready account switches to a pending account', async () => {
    const { rerender } = render(<ChatPage />);

    await waitFor(() => {
      expect(screen.getByTestId('chat-ui')).toHaveAttribute(
        'data-runtime-ready',
        'true',
      );
    });

    let resolveUserB: (value: unknown) => void = () => undefined;
    mockGetProfileOnboarding.mockReturnValueOnce(
      new Promise(resolve => {
        resolveUserB = resolve;
      }),
    );
    mockUserStoreState.userInfo = {
      ...defaultMockUserInfo,
      user_id: 'user-2',
    };

    rerender(<ChatPage />);

    expect(screen.getByTestId('chat-ui')).toHaveAttribute(
      'data-runtime-ready',
      'false',
    );
    await act(async () => {
      resolveUserB(profileOnboardingStatus());
    });

    await waitFor(() => {
      expect(screen.getByTestId('chat-ui')).toHaveAttribute(
        'data-runtime-ready',
        'true',
      );
    });
  });

  test('ignores a late eligibility result from the previous account', async () => {
    let resolveUserA: (value: unknown) => void = () => undefined;
    mockGetProfileOnboarding.mockReturnValueOnce(
      new Promise(resolve => {
        resolveUserA = resolve;
      }),
    );
    const { rerender } = render(<ChatPage />);
    await waitFor(() => expect(mockGetProfileOnboarding).toHaveBeenCalled());

    mockGetProfileOnboarding.mockResolvedValueOnce(profileOnboardingStatus());
    mockUserStoreState.userInfo = {
      ...defaultMockUserInfo,
      user_id: 'user-2',
    };
    rerender(<ChatPage />);

    await waitFor(() => {
      expect(mockGetProfileOnboarding).toHaveBeenCalledTimes(2);
      expect(screen.getByTestId('chat-ui')).toHaveAttribute(
        'data-runtime-ready',
        'true',
      );
    });
    await act(async () => {
      resolveUserA(
        profileOnboardingStatus({
          should_show: true,
          presentation: 'blocking',
        }),
      );
    });

    expect(screen.queryByTestId('learner-profile-dialog')).toBeNull();
    expect(screen.getByTestId('chat-ui')).toHaveAttribute(
      'data-runtime-ready',
      'true',
    );
  });

  describe('WeChat openid rebinding', () => {
    const renderInWechat = () => {
      mockInWechat = true;
      mockUserStoreState.userInfo = {
        ...defaultMockUserInfo,
        openid: '',
      };
      return render(<ChatPage />);
    };

    test('binds the openid and refreshes the account when one is missing', async () => {
      mockSystemStoreState.wechatCode = 'code-1';
      mockUpdateWxcode.mockResolvedValue('o_new_openid');

      renderInWechat();

      await waitFor(() =>
        expect(mockUpdateWxcode).toHaveBeenCalledWith({ wxcode: 'code-1' }),
      );
      await waitFor(() => expect(mockRefreshUserInfo).toHaveBeenCalled());
      expect(mockWechatLogin).not.toHaveBeenCalled();
    });

    test('leaves a bound account alone when no code is left to spend', async () => {
      mockSystemStoreState.wechatCode = '';
      mockInWechat = true;
      mockUserStoreState.userInfo = {
        ...defaultMockUserInfo,
        openid: 'o_existing',
      };

      render(<ChatPage />);

      await waitFor(() => expect(mockGetProfileOnboarding).toHaveBeenCalled());
      expect(mockUpdateWxcode).not.toHaveBeenCalled();
      expect(mockWechatLogin).not.toHaveBeenCalled();
    });

    test('moves the binding over when another WeChat account signs in', async () => {
      mockSystemStoreState.wechatCode = 'code-from-other-wechat';
      mockInWechat = true;
      mockUserStoreState.userInfo = {
        ...defaultMockUserInfo,
        openid: 'o_previous',
      };
      mockUpdateWxcode.mockResolvedValue('o_other_account');

      render(<ChatPage />);

      await waitFor(() =>
        expect(mockUpdateWxcode).toHaveBeenCalledWith({
          wxcode: 'code-from-other-wechat',
        }),
      );
      await waitFor(() => expect(mockRefreshUserInfo).toHaveBeenCalled());
    });

    test('skips the refresh when the code resolves to the bound openid', async () => {
      mockSystemStoreState.wechatCode = 'code-1';
      mockInWechat = true;
      mockUserStoreState.userInfo = {
        ...defaultMockUserInfo,
        openid: 'o_same',
      };
      mockUpdateWxcode.mockResolvedValue('o_same');

      render(<ChatPage />);

      await waitFor(() => expect(mockUpdateWxcode).toHaveBeenCalledTimes(1));
      expect(mockRefreshUserInfo).not.toHaveBeenCalled();
      expect(mockWechatLogin).not.toHaveBeenCalled();
    });

    test('does not spend the same code twice when the exchange yields nothing', async () => {
      mockSystemStoreState.wechatCode = 'code-1';
      mockUpdateWxcode.mockResolvedValue('');

      renderInWechat();

      await waitFor(() => expect(mockUpdateWxcode).toHaveBeenCalledTimes(1));
      expect(mockRefreshUserInfo).not.toHaveBeenCalled();

      mockSystemStoreState.wechatCode = 'code-2';
      render(<ChatPage />);

      await waitFor(() => expect(mockUpdateWxcode).toHaveBeenCalledTimes(2));
      expect(mockUpdateWxcode).toHaveBeenLastCalledWith({ wxcode: 'code-2' });
    });

    test('buys a fresh code when the exchange yields nothing', async () => {
      mockSystemStoreState.wechatCode = 'spent-code';
      mockUpdateWxcode.mockResolvedValue('');

      renderInWechat();

      await waitFor(() => expect(mockWechatLogin).toHaveBeenCalledTimes(1));
    });

    test('buys a fresh code when the exchange is rejected', async () => {
      mockSystemStoreState.wechatCode = 'spent-code';
      mockUpdateWxcode.mockRejectedValue(new Error('exchange failed'));

      renderInWechat();

      await waitFor(() => expect(mockWechatLogin).toHaveBeenCalledTimes(1));
    });

    test('does not buy a fresh code for an account that is already bound', async () => {
      mockSystemStoreState.wechatCode = 'code-1';
      mockInWechat = true;
      mockUserStoreState.userInfo = {
        ...defaultMockUserInfo,
        openid: 'o_existing',
      };
      mockUpdateWxcode.mockResolvedValue('');

      render(<ChatPage />);

      await waitFor(() => expect(mockUpdateWxcode).toHaveBeenCalledTimes(1));
      expect(mockWechatLogin).not.toHaveBeenCalled();
    });

    test('treats a blank openid as no binding at all', async () => {
      mockSystemStoreState.wechatCode = '';
      mockInWechat = true;
      mockUserStoreState.userInfo = {
        ...defaultMockUserInfo,
        openid: '   ',
      };

      render(<ChatPage />);

      await waitFor(() => expect(mockWechatLogin).toHaveBeenCalledTimes(1));
    });

    test('requests a fresh code once per session when none is left', async () => {
      mockSystemStoreState.wechatCode = '';

      renderInWechat();

      await waitFor(() => expect(mockWechatLogin).toHaveBeenCalledTimes(1));
      expect(mockWechatLogin).toHaveBeenCalledWith(
        expect.objectContaining({ appId: 'wx-app-id' }),
      );
      expect(mockUpdateWxcode).not.toHaveBeenCalled();

      render(<ChatPage />);

      await waitFor(() => expect(mockGetProfileOnboarding).toHaveBeenCalled());
      expect(mockWechatLogin).toHaveBeenCalledTimes(1);
    });

    test('waits for the account profile before starting Profile or judging the openid', async () => {
      mockSystemStoreState.wechatCode = '';
      mockInWechat = true;
      mockUserStoreState.userInfo = null;

      const { rerender } = render(<ChatPage />);

      expect(mockGetProfileOnboarding).not.toHaveBeenCalled();
      expect(mockWechatLogin).not.toHaveBeenCalled();
      expect(mockUpdateWxcode).not.toHaveBeenCalled();
      expect(screen.getByTestId('chat-ui')).toHaveAttribute(
        'data-runtime-ready',
        'false',
      );

      mockUserStoreState.userInfo = {
        ...defaultMockUserInfo,
        openid: 'o_existing',
      };
      rerender(<ChatPage />);
      await waitFor(() =>
        expect(mockGetProfileOnboarding).toHaveBeenCalledTimes(1),
      );
    });

    test('starts Profile only after the exchange and account refresh both finish', async () => {
      let resolveExchange!: (value: string) => void;
      let resolveRefresh!: () => void;
      mockUpdateWxcode.mockReturnValue(
        new Promise<string>(resolve => {
          resolveExchange = resolve;
        }),
      );
      mockRefreshUserInfo.mockReturnValueOnce(
        new Promise<void>(resolve => {
          resolveRefresh = resolve;
        }),
      );
      mockSystemStoreState.wechatCode = 'code-1';
      mockGetProfileOnboarding.mockResolvedValue(
        profileOnboardingStatus({
          should_show: true,
          presentation: 'blocking',
        }),
      );

      const { rerender } = renderInWechat();
      expect(mockGetProfileOnboarding).not.toHaveBeenCalled();
      expect(screen.queryByTestId('learner-profile-dialog')).toBeNull();
      fireEvent.click(
        screen.getByRole('button', { name: openLearnerProfileLabel }),
      );
      expect(screen.queryByTestId('learner-profile-dialog')).toBeNull();
      expect(screen.getByTestId('chat-ui')).toHaveAttribute(
        'data-runtime-ready',
        'false',
      );

      await act(async () => {
        resolveExchange('o_new');
      });
      expect(mockRefreshUserInfo).toHaveBeenCalledTimes(1);
      expect(mockGetProfileOnboarding).not.toHaveBeenCalled();
      await act(async () => {
        resolveRefresh();
      });

      expect(mockGetProfileOnboarding).toHaveBeenCalledTimes(1);
      expect(
        await screen.findByTestId('learner-profile-dialog'),
      ).toHaveAttribute('data-auto-start-collection', 'true');
      mockUserStoreState.userInfo = { ...defaultMockUserInfo, openid: 'o_new' };
      rerender(<ChatPage />);
      expect(mockUpdateWxcode).toHaveBeenCalledTimes(1);
      expect(mockGetProfileOnboarding).toHaveBeenCalledTimes(1);
      expect(mockWechatLogin).not.toHaveBeenCalled();
    });

    test('releases learning after account-info timeout and waits to start Profile until identity is known', async () => {
      jest.useFakeTimers();
      mockInWechat = true;
      mockUserStoreState.userInfo = null;
      mockGetProfileOnboarding.mockResolvedValue(
        profileOnboardingStatus({
          should_show: true,
          presentation: 'blocking',
        }),
      );
      const { rerender } = render(<ChatPage />);
      expect(mockGetProfileOnboarding).not.toHaveBeenCalled();

      await act(async () => {
        jest.advanceTimersByTime(WECHAT_OPENID_BINDING_TIMEOUT_MS);
      });
      expect(screen.getByTestId('chat-ui')).toHaveAttribute(
        'data-runtime-ready',
        'true',
      );
      expect(mockGetProfileOnboarding).not.toHaveBeenCalled();
      fireEvent.click(
        screen.getByRole('button', { name: openLearnerProfileLabel }),
      );
      expect(screen.queryByTestId('learner-profile-dialog')).toBeNull();

      mockUserStoreState.userInfo = { ...defaultMockUserInfo, openid: '' };
      await act(async () => {
        rerender(<ChatPage />);
      });
      expect(mockGetProfileOnboarding).toHaveBeenCalledTimes(1);
      expect(screen.getByTestId('learner-profile-dialog')).toHaveAttribute(
        'data-auto-start-collection',
        'true',
      );
      expect(mockWechatLogin).not.toHaveBeenCalled();
      expect(mockUpdateWxcode).not.toHaveBeenCalled();
    });

    test('does not start Profile before an OAuth recovery navigation', async () => {
      mockSystemStoreState.wechatCode = '';
      renderInWechat();

      expect(mockWechatLogin).toHaveBeenCalledTimes(1);
      expect(mockGetProfileOnboarding).not.toHaveBeenCalled();
      expect(screen.queryByTestId('learner-profile-dialog')).toBeNull();
      expect(screen.getByTestId('chat-ui')).toHaveAttribute(
        'data-runtime-ready',
        'false',
      );
    });

    test('draft learning waits for pending OpenID preparation', () => {
      mockSystemStoreState.previewMode = true;
      mockSystemStoreState.wechatCode = 'code-1';
      mockUpdateWxcode.mockReturnValue(new Promise(() => {}));

      renderInWechat();

      expect(mockUpdateWxcode).toHaveBeenCalledTimes(1);
      expect(mockGetProfileOnboarding).not.toHaveBeenCalled();
      expect(screen.getByTestId('chat-ui')).toHaveAttribute(
        'data-runtime-ready',
        'false',
      );
    });

    test.each([
      {
        browser: 'outside WeChat',
        inWechat: false,
        miniProgram: false,
        wxcode: 'true',
      },
      {
        browser: 'a mini program',
        inWechat: true,
        miniProgram: true,
        wxcode: 'true',
      },
      {
        browser: 'disabled WeChat code flow',
        inWechat: true,
        miniProgram: false,
        wxcode: 'false',
      },
    ])(
      'preserves Profile entry after account-info failure in $browser',
      async options => {
        mockInWechat = options.inWechat;
        mockInMiniProgram = options.miniProgram;
        mockEnvStoreState.enableWxcode = options.wxcode;
        mockUserStoreState.userInfo = null;
        render(<ChatPage />);

        await waitFor(() =>
          expect(mockGetProfileOnboarding).toHaveBeenCalledTimes(1),
        );
        fireEvent.click(
          screen.getByRole('button', { name: openLearnerProfileLabel }),
        );
        expect(
          screen.getByTestId('learner-profile-dialog'),
        ).toBeInTheDocument();
        expect(mockUpdateWxcode).not.toHaveBeenCalled();
        expect(mockWechatLogin).not.toHaveBeenCalled();
      },
    );

    test('releases Profile after a refresh failure without another OAuth navigation', async () => {
      mockSystemStoreState.wechatCode = 'code-1';
      mockUpdateWxcode.mockResolvedValue('o_new');
      mockRefreshUserInfo.mockRejectedValueOnce(new Error('refresh failed'));
      renderInWechat();

      await waitFor(() =>
        expect(mockGetProfileOnboarding).toHaveBeenCalledTimes(1),
      );
      expect(mockWechatLogin).not.toHaveBeenCalled();
    });

    test('releases Profile after the deadline and ignores late OAuth fallback', async () => {
      jest.useFakeTimers();
      let resolveExchange!: (value: string) => void;
      mockUpdateWxcode.mockReturnValue(
        new Promise<string>(resolve => {
          resolveExchange = resolve;
        }),
      );
      mockSystemStoreState.wechatCode = 'code-1';
      renderInWechat();
      expect(mockGetProfileOnboarding).not.toHaveBeenCalled();

      await act(async () => {
        jest.advanceTimersByTime(WECHAT_OPENID_BINDING_TIMEOUT_MS);
      });
      expect(mockGetProfileOnboarding).toHaveBeenCalledTimes(1);
      await act(async () => {
        resolveExchange('');
      });
      expect(mockWechatLogin).not.toHaveBeenCalled();
      expect(mockGetProfileOnboarding).toHaveBeenCalledTimes(1);
    });

    test('stays out of the WeChat flow outside WeChat', async () => {
      mockSystemStoreState.wechatCode = 'code-1';
      mockUserStoreState.userInfo = {
        ...defaultMockUserInfo,
        openid: '',
      };

      render(<ChatPage />);

      await waitFor(() => expect(mockGetProfileOnboarding).toHaveBeenCalled());
      expect(mockUpdateWxcode).not.toHaveBeenCalled();
      expect(mockWechatLogin).not.toHaveBeenCalled();
    });

    test('does not act when the WeChat code flow is disabled', async () => {
      mockSystemStoreState.wechatCode = 'code-1';
      mockEnvStoreState.enableWxcode = 'false';

      renderInWechat();

      await waitFor(() => expect(mockGetProfileOnboarding).toHaveBeenCalled());
      expect(mockUpdateWxcode).not.toHaveBeenCalled();
      expect(mockWechatLogin).not.toHaveBeenCalled();
    });
  });
});
