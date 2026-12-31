import React from 'react';
import { deserialize, serialize } from 'node:v8';
import type { UploadProps } from 'markdown-flow-ui/editor';
import api from '@/api';
import { toast } from '@/hooks/use-toast';
import { ShifuProvider } from '@/store/use-shifu';
import { ChatContentItemType, type ChatContentItem } from '@/types/chat-ui';
import type { DraftMeta, FailedLessonSave } from '@/types/shifu';
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import ScriptEditor, {
  resolveEditorOnboardingTriggerSource,
} from './ShifuEdit';

const mockTranslate = (key: string) => key;
const refreshLabel = 'refresh';
const historyLinkText = 'history';
const mockMarkdownFlowEditor = jest.fn();
const mockDebugPanel = jest.fn();
let mockDebugItems: ChatContentItem[] | null = null;
const mockTrackEvent = jest.fn();
const mockCopyText = jest.fn();
const mockUseDebugSession = jest.fn();
const mockStartDebugRun = jest.fn();
const mockStopDebugRun = jest.fn();
const mockResetDebugSession = jest.fn();
const mockPersistDebugVariables = jest.fn();
const mockSetDebugVariableValue = jest.fn();
let mockDebugVariableValues: Record<string, string> = {};
const mockRetryDebugAnswerEdit = jest.fn();
const mockRefreshUserInfo = jest.fn();
let mockUserToken = 'token';
let mockCanRetryAnswerEdit = true;
let mockUseRealShifu = false;

// Load the real shared name helpers without the unrelated ESM remark plugins.
jest.mock('remark-flow', () =>
  jest.requireActual('remark-flow/dist/variable-name'),
);
jest.mock('sse.js', () => ({ SSE: jest.fn() }));

jest.mock('next/dynamic', () => () => {
  const MockMarkdownFlowEditor = (props: Record<string, unknown>) => {
    return (
      mockMarkdownFlowEditor(props) ?? <div data-testid='markdown-editor' />
    );
  };
  MockMarkdownFlowEditor.displayName = 'MockMarkdownFlowEditor';
  return MockMarkdownFlowEditor;
});

jest.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: mockTranslate,
    i18n: jest.requireMock('@/i18n').default,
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

jest.mock('next/navigation', () => ({
  ...jest.requireActual('next/navigation'),
  useRouter: () => ({ push: jest.fn() }),
}));

jest.mock('@/components/ui/AlertProvider', () => ({
  useAlert: () => ({ showAlert: jest.fn() }),
}));

jest.mock('@/components/outline-tree', () => {
  const MockOutlineTree = () => <div data-testid='outline-tree' />;
  MockOutlineTree.displayName = 'MockOutlineTree';
  return MockOutlineTree;
});
jest.mock('@/components/chapter-setting', () => () => null);
jest.mock('../header', () => ({
  __esModule: true,
  default: ({
    lessonHistoryUrl,
    lessonHistoryUpdatedAt,
    onLessonHistoryClick,
  }: {
    lessonHistoryUrl?: string | null;
    lessonHistoryUpdatedAt?: Date | string | null;
    onLessonHistoryClick?: () => void;
  }) =>
    lessonHistoryUrl ? (
      <a
        href={lessonHistoryUrl}
        title='module.shifu.history.title'
        data-testid='lesson-history-link'
        data-history-updated-at={
          lessonHistoryUpdatedAt instanceof Date
            ? lessonHistoryUpdatedAt.toISOString()
            : lessonHistoryUpdatedAt || ''
        }
        onClick={onLessonHistoryClick}
      >
        {historyLinkText}
      </a>
    ) : null,
}));
jest.mock('../loading', () => {
  const MockLoading = () => <div data-testid='loading' />;
  MockLoading.displayName = 'MockLoading';
  return MockLoading;
});
jest.mock('@/components/lesson-debug', () => ({
  __esModule: true,
  default: (props: Record<string, unknown>) => {
    mockDebugPanel(props);
    if (mockDebugItems === null) return null;
    const DebugPanel = jest.requireActual('@/components/lesson-debug').default;
    return <DebugPanel {...props} />;
  },
}));
jest.mock('./DraftConflictDialog', () => ({
  __esModule: true,
  default: ({
    open,
    mode,
    phone,
    onRefresh,
  }: {
    open: boolean;
    mode: string;
    phone?: string;
    onRefresh?: () => void;
  }) =>
    open ? (
      <div data-testid='draft-conflict-dialog'>
        <span data-testid='draft-conflict-mode'>{mode}</span>
        <span data-testid='draft-conflict-phone'>{phone || ''}</span>
        <button onClick={onRefresh}>{refreshLabel}</button>
      </div>
    ) : null,
}));
jest.mock('@/components/ui/MarkdownFlowLink', () => () => null);
jest.mock('@/components/ui/Sheet', () => ({
  Sheet: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  SheetContent: ({ children }: { children: React.ReactNode }) => (
    <div>{children}</div>
  ),
  SheetHeader: ({ children }: { children: React.ReactNode }) => (
    <div>{children}</div>
  ),
  SheetTitle: ({ children }: { children: React.ReactNode }) => (
    <div>{children}</div>
  ),
}));
jest.mock('@/components/ui/Dialog', () => ({
  Dialog: ({
    children,
    open,
  }: {
    children: React.ReactNode;
    open?: boolean;
  }) => (open ? <div>{children}</div> : null),
  DialogContent: ({ children }: { children: React.ReactNode }) => (
    <div>{children}</div>
  ),
  DialogFooter: ({ children }: { children: React.ReactNode }) => (
    <div>{children}</div>
  ),
  DialogHeader: ({ children }: { children: React.ReactNode }) => (
    <div>{children}</div>
  ),
  DialogTitle: ({ children }: { children: React.ReactNode }) => (
    <div>{children}</div>
  ),
  DialogDescription: ({ children }: { children: React.ReactNode }) => (
    <div>{children}</div>
  ),
}));
jest.mock('@/components/ui/Tabs', () => ({
  Tabs: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  TabsList: ({ children }: { children: React.ReactNode }) => (
    <div>{children}</div>
  ),
  TabsTrigger: ({ children }: { children: React.ReactNode }) => (
    <button>{children}</button>
  ),
}));
jest.mock('react-rnd', () => ({
  Rnd: ({
    children,
    size,
  }: React.PropsWithChildren<{ size: React.CSSProperties }>) => (
    <div
      data-testid='outline-panel'
      style={size}
    >
      {children}
    </div>
  ),
}));
jest.mock('@/hooks/use-toast', () => ({ toast: jest.fn() }));
jest.mock('@/lib/text-utils', () => ({
  ...jest.requireActual('@/lib/text-utils'),
  copyText: (text: string) => mockCopyText(text),
}));
jest.mock('@/store', () => ({
  useEnvStore: (
    selector: (state: {
      baseURL: string;
      courseUploadMaxBytes: number;
    }) => unknown,
  ) => selector({ baseURL: 'https://example.com', courseUploadMaxBytes: 5 }),
  __esModule: true,
  useShifu: () =>
    mockUseRealShifu
      ? jest.requireActual('@/store/use-shifu').useShifu()
      : mockShifuState,
  useUserStore: Object.assign(
    (selector: (state: typeof mockUserStoreState) => unknown) =>
      selector(mockUserStoreState),
    { getState: () => mockUserStoreState },
  ),
  useOnboardingReplayStore: (selector: (state: unknown) => unknown) =>
    selector({
      replayScenes: {
        course_editor_onboarding: false,
      },
      requestReplayAll: jest.fn(),
      clearReplay: jest.fn(),
    }),
}));
jest.mock('@/hooks/use-tracking', () => ({
  useTracking: () => ({ trackEvent: mockTrackEvent }),
}));
jest.mock('@/lib/url-utils', () => ({
  buildUrlWithLessonId: jest.fn((url: string, lessonId: string) =>
    lessonId ? `${url}?lessonid=${lessonId}` : url,
  ),
  replaceCurrentUrlWithLessonId: jest.fn(),
}));
jest.mock('@/hooks/use-onboarding', () => ({
  useCreatorOnboardingStatus: () => ({
    data: {
      eligible: false,
      user_segment: 'ineligible',
      version: 'test',
      scenes: {
        admin_home_onboarding: {
          completed: true,
          completed_at: null,
          eligible: false,
          status: 'completed',
        },
        course_editor_onboarding: {
          completed: true,
          completed_at: null,
          eligible: false,
          status: 'completed',
        },
      },
      guide_course: { bid: '', title: '', language: 'zh-CN' },
    },
    mutate: jest.fn(),
  }),
  useOnboarding: () => ({
    isOpen: false,
    currentStep: null,
    currentStepIndex: 0,
    totalSteps: 0,
    targetRect: null,
    advance: jest.fn(),
    skip: jest.fn(),
  }),
}));
jest.mock('@/components/lesson-debug/use-debug-session', () => ({
  useDebugSession: (options: unknown) => {
    mockUseDebugSession(options);
    return {
      items: mockDebugItems ?? [],
      isLoading: false,
      errorMessage: null,
      startRun: mockStartDebugRun,
      stopRun: mockStopDebugRun,
      resetSession: mockResetDebugSession,
      retryAnswerEdit: mockRetryDebugAnswerEdit,
      canRetryAnswerEdit: mockCanRetryAnswerEdit,
      submitInteraction: jest.fn(),
      persistVariableValues: mockPersistDebugVariables,
      setVariableValue: mockSetDebugVariableValue,
      variableValues: mockDebugVariableValues,
      requestElementAudio: jest.fn(),
      regenerationConfirmation: jest.fn(),
    };
  },
}));
jest.mock('@/i18n', () => ({
  __esModule: true,
  default: {
    resolvedLanguage: 'zh-CN',
    language: 'zh-CN',
    changeLanguage: jest.fn(),
  },
  normalizeLanguage: (language: string) => language,
}));

const getMockI18nState = () =>
  jest.requireMock('@/i18n').default as {
    resolvedLanguage: string;
    language: string;
    changeLanguage: jest.Mock;
  };

const mockLoadDraftMeta = jest.fn();
const mockLoadModels = jest.fn();
const mockLoadChapters = jest.fn();
const mockCancelAutoSaveBlocks = jest.fn();

const baseActions = {
  loadModels: mockLoadModels,
  loadChapters: mockLoadChapters,
  loadDraftMeta: mockLoadDraftMeta,
  syncCourseFromRemote: jest.fn(),
  loadMdflow: jest.fn(),
  retryMdflow: jest.fn(),
  setDraftConflict: jest.fn(),
  setAutosavePaused: jest.fn(),
  setLatestDraftMeta: jest.fn(),
  cancelAutoSaveBlocks: mockCancelAutoSaveBlocks,
  insertPlaceholderChapter: jest.fn(),
  addRootOutline: jest.fn(),
  hideUnusedVariables: jest.fn(),
  restoreHiddenVariables: jest.fn(),
  hideVariableByKey: jest.fn(),
  saveMdflow: jest.fn(),
  recoverLessonSave: jest.fn(),
  getRetainedLessonContent: jest.fn(),
  hasRetainedLessonSave: jest.fn(),
  prepareDebugSession: jest.fn(),
  unhideVariablesByKeys: jest.fn(),
  refreshProfileDefinitions: jest.fn(),
  syncHiddenVariablesToUsage: jest.fn(),
  setCurrentNode: jest.fn(),
  setChapters: jest.fn(),
  setBlocks: jest.fn(),
  loadMdflowHistory: jest.fn(),
  loadMdflowHistoryVersionDetail: jest.fn(),
  restoreMdflowHistory: jest.fn(),
  parseMdflow: jest.fn(),
  refreshVariableUsage: jest.fn(),
  setCurrentMdflow: jest.fn(),
  autoSaveBlocks: jest.fn(),
  getCurrentMdflow: jest.fn(() => ''),
  hasUnsavedMdflow: jest.fn(() => false),
  flushAutoSaveBlocks: jest.fn(),
  removeOutline: jest.fn(),
};

const mockShifuState = {
  mdflow: '',
  isMdflowLoaded: true,
  chapters: [],
  actions: baseActions,
  isLoading: false,
  variables: [] as string[],
  systemVariables: [] as Record<string, string>[],
  hiddenVariables: [] as string[],
  unusedVariables: [],
  hideUnusedMode: false,
  currentShifu: {
    bid: 'shifu-1',
    readonly: false,
    name: 'Course',
    created_user_bid: 'user-1',
  },
  currentNode: {
    bid: 'chapter-1',
    id: 'chapter-1',
    depth: 0,
    name: 'Chapter 1',
    children: [],
  },
  baseRevision: null as number | null,
  latestDraftMeta: null as DraftMeta | null,
  lastSaveTime: null as Date | null,
  hasDraftConflict: false,
  autosavePaused: false,
  failedLessonSaves: [] as FailedLessonSave[],
};

const mockUserStoreState: {
  userInfo: {
    user_bid: 'user-1';
    user_id: 'user-1';
    language: 'zh-CN';
  } | null;
  isInitialized: boolean;
  isGuest: boolean;
  getToken: () => string;
  refreshUserInfo: typeof mockRefreshUserInfo;
} = {
  userInfo: {
    user_bid: 'user-1',
    user_id: 'user-1',
    language: 'zh-CN',
  },
  isInitialized: true,
  isGuest: false,
  getToken: () => mockUserToken,
  refreshUserInfo: mockRefreshUserInfo,
};

describe('ShifuEdit draft conflict checks', () => {
  const setLessonNode = () => {
    mockShifuState.currentNode = {
      bid: 'lesson-1',
      id: 'lesson-1',
      depth: 1,
      name: 'Lesson 1',
      children: [],
    };
  };

  beforeEach(() => {
    mockUseRealShifu = false;
    mockShifuState.isMdflowLoaded = true;
    jest.mocked(toast).mockClear();
    mockMarkdownFlowEditor.mockReset();
    mockDebugPanel.mockReset();
    mockDebugItems = null;
    mockTrackEvent.mockReset();
    mockCopyText.mockReset();
    mockUseDebugSession.mockReset();
    mockStartDebugRun.mockReset();
    mockPersistDebugVariables.mockReset();
    mockSetDebugVariableValue.mockReset();
    mockDebugVariableValues = {};
    mockRefreshUserInfo.mockReset();
    mockUserToken = 'token';
    mockCanRetryAnswerEdit = true;
    mockUserStoreState.isInitialized = true;
    mockUserStoreState.isGuest = false;
    mockLoadDraftMeta.mockReset();
    mockLoadModels.mockReset();
    mockLoadChapters.mockReset();
    mockCancelAutoSaveBlocks.mockReset();
    const mockI18nState = getMockI18nState();
    mockI18nState.resolvedLanguage = 'zh-CN';
    mockI18nState.language = 'zh-CN';
    mockI18nState.changeLanguage.mockReset();
    Object.values(baseActions).forEach(action => {
      if (typeof action === 'function' && 'mockReset' in action) {
        (action as jest.Mock).mockReset();
      }
    });
    baseActions.getCurrentMdflow.mockReturnValue('');
    baseActions.hasUnsavedMdflow.mockReturnValue(false);
    baseActions.setCurrentMdflow.mockImplementation(value => {
      mockShifuState.mdflow = value;
    });
    mockShifuState.currentShifu = {
      bid: 'shifu-1',
      readonly: false,
      name: 'Course',
      created_user_bid: 'user-1',
    };
    mockShifuState.currentNode = {
      bid: 'chapter-1',
      id: 'chapter-1',
      depth: 0,
      name: 'Chapter 1',
      children: [],
    };
    mockShifuState.baseRevision = null;
    mockShifuState.latestDraftMeta = null;
    mockShifuState.lastSaveTime = null;
    mockShifuState.hasDraftConflict = false;
    mockShifuState.autosavePaused = false;
    mockShifuState.failedLessonSaves = [];
    mockShifuState.mdflow = '';
    mockShifuState.variables = [];
    mockShifuState.systemVariables = [];
    mockShifuState.hiddenVariables = [];
    mockUserStoreState.userInfo = {
      user_bid: 'user-1',
      user_id: 'user-1',
      language: 'zh-CN',
    };
  });

  afterEach(() => {
    jest.useRealTimers();
    jest.restoreAllMocks();
  });

  test('does not start draft conflict checks when a chapter node is selected', async () => {
    jest.useFakeTimers();
    render(<ScriptEditor id='shifu-1' />);

    await act(async () => {
      jest.advanceTimersByTime(45000);
    });

    await waitFor(() => {
      expect(mockLoadDraftMeta).not.toHaveBeenCalled();
    });
  });

  test('syncs remote course changes on load, on a timer, and on focus, even for a chapter', async () => {
    jest.useFakeTimers();
    render(<ScriptEditor id='shifu-1' />);

    expect(baseActions.syncCourseFromRemote).toHaveBeenCalledTimes(1);
    expect(baseActions.syncCourseFromRemote).toHaveBeenCalledWith('shifu-1');

    await act(async () => {
      await jest.advanceTimersByTimeAsync(45000);
    });
    expect(baseActions.syncCourseFromRemote).toHaveBeenCalledTimes(2);

    await act(async () => {
      window.dispatchEvent(new Event('focus'));
    });
    expect(baseActions.syncCourseFromRemote).toHaveBeenCalledTimes(3);
    expect(mockLoadDraftMeta).not.toHaveBeenCalled();
  });

  test('passes the owner credit audience into lesson preview', () => {
    render(<ScriptEditor id='shifu-1' />);

    expect(mockUseDebugSession).toHaveBeenLastCalledWith(
      expect.objectContaining({ creditInsufficientAudience: 'teacher' }),
    );
  });

  test('shows the localized lesson image size error and allows the next upload', async () => {
    setLessonNode();
    const message = 'Le fichier dépasse la taille maximale autorisée.';
    const uploadedUrl = '/api/storage/courses/lesson-image';
    const file = new File(['image'], 'lesson.png', { type: 'image/png' });
    const onError = jest.fn();
    const onSuccess = jest.fn();
    const originalFetch = globalThis.fetch;
    const uploadResponse = jest
      .fn()
      .mockResolvedValueOnce({ code: 413, message })
      .mockResolvedValueOnce({ code: 0, data: uploadedUrl });
    const fetchMock = jest.fn(async (url: string) => ({
      ok: true,
      status: 200,
      headers: new Headers(),
      json:
        url === '/api/config'
          ? async () => ({ apiBaseUrl: 'https://example.com' })
          : uploadResponse,
    }));
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    try {
      render(<ScriptEditor id='shifu-1' />);
      await screen.findByTestId('markdown-editor');
      const { uploadProps } = mockMarkdownFlowEditor.mock.lastCall?.[0] as {
        uploadProps: UploadProps;
      };

      const tooLarge = new File(['image!'], 'private.png', {
        type: 'image/png',
      });
      await uploadProps.customRequest?.({ file: tooLarge, onError, onSuccess });
      expect(onError).toHaveBeenCalledWith(
        expect.objectContaining({
          message: 'module.shifuSetting.fileSizeLimit',
        }),
      );
      expect(uploadResponse).not.toHaveBeenCalled();
      expect(onSuccess).not.toHaveBeenCalled();
      onError.mockClear();

      await uploadProps.customRequest?.({ file, onError, onSuccess });
      expect(onError).toHaveBeenCalledWith(
        expect.objectContaining({ message }),
      );
      expect(onSuccess).not.toHaveBeenCalled();

      await uploadProps.customRequest?.({ file, onError, onSuccess });
      expect(onSuccess).toHaveBeenCalledWith(uploadedUrl);
      expect(mockTrackEvent.mock.calls).toStrictEqual([
        [
          'creator_course_image_size_check',
          { surface: 'lesson', result: 'too_large' },
        ],
        [
          'creator_course_image_size_check',
          { surface: 'lesson', result: 'allowed' },
        ],
        [
          'creator_course_image_size_check',
          { surface: 'lesson', result: 'allowed' },
        ],
      ]);
      expect(onError).toHaveBeenCalledTimes(1);
      expect(toast).not.toHaveBeenCalled();
      expect(fetchMock).toHaveBeenCalledWith(
        expect.stringMatching(/\/api\/shifu\/upfile$/),
        expect.objectContaining({ method: 'POST', body: expect.any(FormData) }),
      );
    } finally {
      globalThis.fetch = originalFetch;
    }
  });

  test('shows explicit input and style keys through ordinary preview variables', async () => {
    setLessonNode();
    mockShifuState.mdflow = 'Greet the learner in their preferred style.';
    mockShifuState.variables = ['sys_user_style', 'sys_user_input'];
    mockShifuState.hiddenVariables = ['hidden_topic'];
    mockShifuState.systemVariables = [
      { name: 'sys_user_nickname', label: 'Nickname' },
      { name: 'sys_user_language', label: 'Teaching language' },
      { name: 'sys_user_background', label: 'Background' },
    ];
    baseActions.prepareDebugSession.mockResolvedValue({
      variableValues: {
        sys_user_nickname: 'Learner',
        sys_user_language: 'Chinese',
        sys_user_background: 'Teacher',
        sys_user_style: 'Concise',
        sys_user_input: 'Course input example',
      },
      blockCount: 1,
      systemVariableKeys: [
        'sys_user_nickname',
        'sys_user_language',
        'sys_user_background',
      ],
      allVariableKeys: [
        'sys_user_nickname',
        'sys_user_language',
        'sys_user_background',
        'sys_user_style',
        'sys_user_input',
      ],
      unusedVariableKeys: [],
    });

    render(<ScriptEditor id='shifu-1' />);

    await waitFor(() => {
      expect(mockMarkdownFlowEditor).toHaveBeenCalled();
    });
    const editorProps = mockMarkdownFlowEditor.mock.lastCall?.[0];
    expect(editorProps).not.toHaveProperty('variables');
    expect(editorProps).not.toHaveProperty('systemVariables');

    fireEvent.click(
      screen.getByText('module.shifu.previewArea.action').closest('button')!,
    );

    await waitFor(() => {
      expect(mockDebugPanel).toHaveBeenCalled();
    });
    expect(mockDebugPanel.mock.lastCall?.[0].hiddenVariableKeys).toEqual([
      'hidden_topic',
    ]);
    expect(mockDebugPanel.mock.lastCall?.[0].variableValues).toMatchObject({
      sys_user_style: '',
      sys_user_input: '',
    });
    expect(mockDebugPanel.mock.lastCall?.[0].systemVariableKeys).toEqual([
      'sys_user_nickname',
      'sys_user_language',
      'sys_user_background',
    ]);
    expect(baseActions.prepareDebugSession).toHaveBeenCalledWith(
      'Greet the learner in their preferred style.',
      'shifu-1',
      'lesson-1',
    );
  });

  test('disables lesson debug until the draft content loads', () => {
    setLessonNode();
    mockShifuState.isMdflowLoaded = false;
    const { rerender } = render(<ScriptEditor id='shifu-1' />);
    const debugButton = screen.getByRole('button', {
      name: 'module.shifu.previewArea.action',
    });

    expect(debugButton).toBeDisabled();
    fireEvent.click(debugButton);
    expect(baseActions.saveMdflow).not.toHaveBeenCalled();
    expect(baseActions.prepareDebugSession).not.toHaveBeenCalled();
    expect(mockTrackEvent).not.toHaveBeenCalled();

    mockShifuState.isMdflowLoaded = true;
    rerender(<ScriptEditor id='shifu-1' />);
    expect(debugButton).toBeEnabled();
  });

  test('keeps recovery visible across lesson switches and requires discard confirmation', async () => {
    setLessonNode();
    const failure: FailedLessonSave = {
      shifuId: 'shifu-1',
      outlineId: 'lesson-1',
      lessonName: 'Private lesson title',
      reason: 'failed',
    };
    mockShifuState.failedLessonSaves = [failure];
    mockShifuState.mdflow = 'Private local edit';
    baseActions.getRetainedLessonContent.mockReturnValue(mockShifuState.mdflow);
    let finishRetry!: () => void;
    baseActions.recoverLessonSave.mockReturnValueOnce(
      new Promise<void>(resolve => {
        finishRetry = resolve;
      }),
    );
    const { rerender } = render(<ScriptEditor id='shifu-1' />);
    expect(screen.getByRole('status')).toHaveTextContent(
      'module.shifu.draftRecovery.failed',
    );
    expect(mockMarkdownFlowEditor.mock.lastCall?.[0]).toMatchObject({
      disabled: true,
      content: 'Private local edit',
    });
    mockShifuState.currentNode = {
      ...mockShifuState.currentNode,
      bid: 'lesson-2',
    };
    rerender(<ScriptEditor id='shifu-1' />);
    expect(screen.getByRole('status')).toHaveTextContent(
      'module.shifu.draftRecovery.failed',
    );
    expect(mockMarkdownFlowEditor.mock.lastCall?.[0]).toMatchObject({
      disabled: false,
    });

    const recoveryEvent = 'creator_lesson_draft_recovery_action';
    mockTrackEvent.mockImplementation(event => {
      if (event === recoveryEvent)
        return Promise.reject(new Error('Tracking unavailable'));
    });
    const button = (key: string) =>
      screen.getByRole('button', {
        name: `module.shifu.draftRecovery.${key}`,
      });
    await act(async () => {
      const retry = button('retry');
      fireEvent.click(retry);
      fireEvent.click(retry);
      finishRetry();
    });
    expect(baseActions.recoverLessonSave.mock.calls).toStrictEqual([
      [failure, 'retry'],
    ]);

    await act(async () => fireEvent.click(button('copy')));
    expect(mockCopyText).toHaveBeenCalledWith('Private local edit');
    fireEvent.click(button('discard'));
    fireEvent.click(screen.getByRole('button', { name: 'common.core.cancel' }));
    expect(baseActions.recoverLessonSave).toHaveBeenCalledTimes(1);

    fireEvent.click(button('discard'));
    await act(async () => fireEvent.click(button('useSaved')));
    expect(baseActions.recoverLessonSave.mock.calls).toStrictEqual([
      [failure, 'retry'],
      [failure, 'discard'],
    ]);
    expect(
      mockTrackEvent.mock.calls.filter(([event]) => event === recoveryEvent),
    ).toStrictEqual([
      [recoveryEvent, { surface: 'editor', action: 'retry' }],
      [recoveryEvent, { surface: 'editor', action: 'copy' }],
      [recoveryEvent, { surface: 'editor', action: 'discard' }],
    ]);
  });

  test('lets the teacher correct a validation-rejected draft and choose Retry save', async () => {
    setLessonNode();
    const failure: FailedLessonSave = {
      shifuId: 'shifu-1',
      outlineId: 'lesson-1',
      lessonName: 'Lesson 1',
      reason: 'validation',
    };
    mockShifuState.failedLessonSaves = [failure];
    mockShifuState.mdflow = '?[{{ sys_custom }} ...Answer]';
    baseActions.getRetainedLessonContent.mockImplementation(
      () => mockShifuState.mdflow,
    );
    render(<ScriptEditor id='shifu-1' />);
    expect(screen.getByRole('status')).toHaveTextContent(
      'module.shifu.draftRecovery.validation',
    );
    const editorProps = mockMarkdownFlowEditor.mock.lastCall?.[0] as {
      disabled: boolean;
      onChange: (value: string) => void;
    };
    expect(editorProps.disabled).toBe(false);
    const corrected = '?[{{ learner_custom }} ...Answer]';
    act(() => editorProps.onChange(corrected));
    expect(baseActions.setCurrentMdflow).toHaveBeenCalledWith(corrected);
    expect(mockTrackEvent).not.toHaveBeenCalled();

    await act(async () => {
      fireEvent.click(
        screen.getByRole('button', {
          name: 'module.shifu.draftRecovery.retry',
        }),
      );
    });
    expect(baseActions.recoverLessonSave).toHaveBeenCalledWith(
      failure,
      'retry',
    );
    expect(mockTrackEvent.mock.calls).toStrictEqual([
      [
        'creator_lesson_draft_recovery_action',
        { surface: 'editor', action: 'retry' },
      ],
    ]);
  });

  test('autosaves the first edit after recovery while draft metadata is loading', async () => {
    jest.useFakeTimers();
    mockUseRealShifu = true;
    jest.spyOn(console, 'error').mockImplementation(() => undefined);
    const savedBody = 'Saved lesson';
    const recoveredBody = 'Recovered lesson';
    const subsequentEdit = 'Recovered lesson with a new sentence';
    let serverBody = savedBody;
    let revision = 8;
    let finishMetadata!: (meta: DraftMeta) => void;
    const postRecoveryMetadata = new Promise<DraftMeta>(resolve => {
      finishMetadata = resolve;
    });
    jest.spyOn(api, 'getModelList').mockResolvedValue([]);
    jest
      .spyOn(api, 'getShifuDetail')
      .mockResolvedValue(mockShifuState.currentShifu);
    jest.spyOn(api, 'getShifuOutlineTree').mockResolvedValue([
      {
        bid: 'chapter-1',
        name: 'Chapter 1',
        children: [{ bid: 'lesson-1', name: 'Lesson 1' }],
      },
    ]);
    jest.spyOn(api, 'getProfileItemDefinitions').mockResolvedValue([]);
    jest.spyOn(api, 'getProfileVariableUsage').mockResolvedValue({});
    jest.spyOn(api, 'getMdflow').mockImplementation(async () => serverBody);
    jest
      .spyOn(api, 'getMdflowDraft')
      .mockImplementation(async () => ({ content: serverBody, revision }));
    jest
      .spyOn(api, 'getShifuDraftMeta')
      .mockImplementation(async payload =>
        payload?.outline_bid && revision === 9
          ? postRecoveryMetadata
          : { revision },
      );
    const save = jest
      .spyOn(api, 'saveMdflow')
      .mockRejectedValueOnce(new Error('Connection lost'))
      .mockResolvedValue({ new_revision: 10 });
    jest.spyOn(api, 'recoverMdflow').mockImplementation(async payload => {
      serverBody = payload.data;
      revision = 9;
      return { new_revision: revision };
    });

    const editorProps = () =>
      mockMarkdownFlowEditor.mock.lastCall?.[0] as {
        disabled: boolean;
        onChange: (value: string) => void;
      };
    await act(async () => {
      render(
        <ShifuProvider>
          <ScriptEditor id='shifu-1' />
        </ShifuProvider>,
      );
    });
    expect(editorProps().disabled).toBe(false);
    act(() => editorProps().onChange(recoveredBody));
    await act(async () => {
      await jest.advanceTimersByTimeAsync(3000);
    });
    expect(save).toHaveBeenCalledTimes(1);

    await act(async () => {
      fireEvent.click(
        screen.getByRole('button', {
          name: 'module.shifu.draftRecovery.retry',
        }),
      );
    });
    expect(editorProps().disabled).toBe(false);
    act(() => editorProps().onChange(subsequentEdit));
    await act(async () => {
      finishMetadata({ revision: 9 });
    });
    await act(async () => {
      await jest.advanceTimersByTimeAsync(3000);
    });
    expect(save).toHaveBeenCalledTimes(2);
    expect(save).toHaveBeenLastCalledWith({
      shifu_bid: 'shifu-1',
      outline_bid: 'lesson-1',
      data: subsequentEdit,
      base_revision: 9,
    });
  });

  const renderAgainstServer = async ({
    holdLessonMeta = false,
    colleagueSavesAfterRead = 0,
    history = false,
    draftUnavailable = false,
  } = {}) => {
    jest.useFakeTimers();
    mockUseRealShifu = true;
    jest.spyOn(console, 'error').mockImplementation(() => undefined);
    const server = { body: 'Body v8', revision: 8, author: 'user-1' };
    const colleagueSaves = () =>
      Object.assign(server, {
        body: 'Colleague v9',
        revision: 9,
        author: 'other-user',
      });
    let reads = 0;
    const read = () => {
      const snapshot = { content: server.body, revision: server.revision };
      if (++reads === colleagueSavesAfterRead) colleagueSaves();
      return snapshot;
    };
    jest.spyOn(api, 'getModelList').mockResolvedValue([]);
    jest
      .spyOn(api, 'getShifuDetail')
      .mockResolvedValue(mockShifuState.currentShifu);
    jest.spyOn(api, 'getShifuOutlineTree').mockResolvedValue([
      {
        bid: 'chapter-1',
        name: 'Chapter 1',
        children: [{ bid: 'lesson-1', name: 'Lesson 1' }],
      },
    ]);
    jest.spyOn(api, 'getProfileItemDefinitions').mockResolvedValue([]);
    jest.spyOn(api, 'getProfileVariableUsage').mockResolvedValue({});
    jest.spyOn(api, 'getMdflow').mockImplementation(async () => read().content);
    jest.spyOn(api, 'getMdflowDraft').mockImplementation(async () => {
      if (draftUnavailable) throw new Error('Draft unavailable');
      return read();
    });
    jest.spyOn(api, 'getShifuDraftMeta').mockImplementation(async payload =>
      payload?.outline_bid && holdLessonMeta
        ? new Promise(() => undefined)
        : {
            revision: server.revision,
            updated_user: { user_bid: server.author },
          },
    );
    const save = jest
      .spyOn(api, 'saveMdflow')
      .mockImplementation(async payload => {
        if (
          payload.base_revision != null &&
          server.revision > payload.base_revision &&
          server.author !== 'user-1'
        ) {
          throw Object.assign(new Error('conflict'), { code: 4007 });
        }
        Object.assign(server, {
          body: payload.data,
          revision: server.revision + 1,
          author: 'user-1',
        });
        return { new_revision: server.revision };
      });
    await act(async () => {
      render(
        <ShifuProvider>
          <ScriptEditor
            id='shifu-1'
            initialViewMode={history ? 'history' : 'edit'}
          />
        </ShifuProvider>,
      );
    });
    const editor = () =>
      mockMarkdownFlowEditor.mock.lastCall?.[0] as {
        content: string;
        onChange: (value: string) => void;
      };
    const advance = (ms: number) =>
      act(async () => {
        await jest.advanceTimersByTimeAsync(ms);
      });
    const type = (value: string) => act(() => editor().onChange(value));
    return { server, colleagueSaves, save, editor, advance, type };
  };

  const restoreLabel = { name: 'module.shifu.history.restore' };
  const renderHistory = async ({ draftUnavailable = false } = {}) => {
    const version = { version_id: 7, content: 'History v7' };
    jest.spyOn(api, 'getMdflowHistory').mockResolvedValue({ items: [version] });
    jest.spyOn(api, 'getMdflowHistoryVersionDetail').mockResolvedValue(version);
    const restore = jest
      .spyOn(api, 'restoreMdflowHistory')
      .mockResolvedValue(null);
    const harness = await renderAgainstServer({
      history: true,
      draftUnavailable,
    });
    expect(screen.getByText(version.content)).toBeInTheDocument();
    return { ...harness, restore };
  };

  test('keeps history readable but blocks restore until the draft and its revision load together', async () => {
    const { colleagueSaves, restore, server } = await renderHistory({
      draftUnavailable: true,
    });
    expect(api.getShifuDraftMeta).toHaveBeenCalledWith({
      shifu_bid: 'shifu-1',
      outline_bid: 'lesson-1',
    });
    colleagueSaves();
    expect(screen.getByRole('button', restoreLabel)).toBeDisabled();

    jest.spyOn(api, 'getMdflowDraft').mockResolvedValue({
      content: server.body,
      revision: server.revision,
    });
    await act(async () => {
      window.dispatchEvent(new Event('focus'));
    });
    expect(restore).not.toHaveBeenCalled();
    const button = screen.getByRole('button', restoreLabel);
    expect(button).toBeEnabled();
    fireEvent.click(button);
    await act(async () => {
      fireEvent.click(screen.getAllByRole('button', restoreLabel)[1]);
    });
    expect(restore).toHaveBeenCalledTimes(1);
    expect(restore).toHaveBeenCalledWith({
      shifu_bid: 'shifu-1',
      outline_bid: 'lesson-1',
      version_id: 7,
      base_revision: 9,
    });
  });

  test('requires fresh confirmation if the draft changes while the restore dialog is open', async () => {
    const { colleagueSaves, restore } = await renderHistory();
    fireEvent.click(screen.getByRole('button', restoreLabel));
    expect(
      screen.getByText('module.shifu.history.confirmTitle'),
    ).toBeInTheDocument();

    colleagueSaves();
    await act(async () => {
      window.dispatchEvent(new Event('focus'));
    });
    expect(
      screen.queryByText('module.shifu.history.confirmTitle'),
    ).not.toBeInTheDocument();
    expect(restore).not.toHaveBeenCalled();
    expect(screen.getByRole('button', restoreLabel)).toBeEnabled();
  });

  test.each([
    ['metadata has not arrived', { holdLessonMeta: true }],
    ['metadata is newer than the body', { colleagueSavesAfterRead: 2 }],
  ])(
    'reports a conflict and keeps the edit when %s',
    async (_label, options) => {
      const harness = await renderAgainstServer(options);
      if ('holdLessonMeta' in options) harness.colleagueSaves();
      expect(harness.server.revision).toBe(9);

      harness.type('My edit');
      await harness.advance(3000);

      expect(harness.save.mock.calls).toEqual([
        [
          {
            shifu_bid: 'shifu-1',
            outline_bid: 'lesson-1',
            data: 'My edit',
            base_revision: 8,
          },
        ],
      ]);
      expect(harness.server.body).toBe('Colleague v9');
      expect(screen.getByRole('status')).toHaveTextContent(
        'module.shifu.draftRecovery.conflict',
      );
      await act(async () => {
        fireEvent.click(
          screen.getByRole('button', {
            name: 'module.shifu.draftRecovery.copy',
          }),
        );
      });
      expect(mockCopyText).toHaveBeenCalledWith('My edit');
    },
  );

  test('reloads a newer draft with its revision when there are no local edits', async () => {
    const harness = await renderAgainstServer();
    harness.colleagueSaves();

    await act(async () => {
      window.dispatchEvent(new Event('focus'));
    });
    expect(harness.editor().content).toBe('Colleague v9');

    harness.type('Colleague v9 and mine');
    await harness.advance(3000);
    expect(harness.save).toHaveBeenLastCalledWith(
      expect.objectContaining({ base_revision: 9 }),
    );
    expect(harness.server.body).toBe('Colleague v9 and mine');
  });

  test('drops the autosave of an undone edit when a newer draft replaces it', async () => {
    const harness = await renderAgainstServer();
    harness.type('Body v8 typo');
    harness.type('Body v8');
    harness.colleagueSaves();

    await act(async () => {
      window.dispatchEvent(new Event('focus'));
    });
    expect(harness.editor().content).toBe('Colleague v9');
    await harness.advance(3000);

    expect(harness.save).not.toHaveBeenCalled();
    expect(harness.server.body).toBe('Colleague v9');
  });

  test('keeps the displayed body revision when reloading a newer draft fails', async () => {
    const harness = await renderAgainstServer();
    harness.colleagueSaves();
    const offline = new Error('offline');
    jest.spyOn(api, 'getMdflow').mockRejectedValueOnce(offline);
    jest.spyOn(api, 'getMdflowDraft').mockRejectedValueOnce(offline);

    await act(async () => {
      window.dispatchEvent(new Event('focus'));
    });
    harness.type('My edit');
    await harness.advance(3000);

    expect(harness.save).toHaveBeenCalledWith(
      expect.objectContaining({ data: 'My edit', base_revision: 8 }),
    );
    expect(harness.server.body).toBe('Colleague v9');
  });

  test('opens the conflict dialog when the periodic check runs before autosave', async () => {
    const harness = await renderAgainstServer();
    harness.colleagueSaves();
    harness.type('My edit');

    await act(async () => {
      window.dispatchEvent(new Event('focus'));
    });
    await harness.advance(3000);

    expect(screen.getByTestId('draft-conflict-dialog')).toBeInTheDocument();
    expect(harness.save).not.toHaveBeenCalled();
    expect(harness.server.body).toBe('Colleague v9');
  });

  test('passes the collaborator credit audience for another owner course', () => {
    mockShifuState.currentShifu = {
      ...mockShifuState.currentShifu,
      created_user_bid: 'course-owner-2',
    };

    render(<ScriptEditor id='shifu-1' />);

    expect(mockUseDebugSession).toHaveBeenLastCalledWith(
      expect.objectContaining({
        creditInsufficientAudience: 'teacher-collaborator',
      }),
    );
  });

  test.each([
    '你的性别是？',
    'gender?',
    'learner_name',
    '性别',
    'user  name',
    'Which [path] | level//hint...?',
    'a}',
    'outer{{inner',
  ])(
    'recognizes and unhides the authored memory key %s in preview',
    async key => {
      setLessonNode();
      mockShifuState.mdflow = `?[%{{ ${key} }} 男 | 女 | 秘密]`;
      mockShifuState.variables = [key];
      mockShifuState.hiddenVariables = [key];
      baseActions.prepareDebugSession.mockResolvedValue({
        variableValues: { [key]: '' },
        blockCount: 1,
        systemVariableKeys: [],
        allVariableKeys: [key],
        unusedVariableKeys: [],
      });

      render(<ScriptEditor id='shifu-1' />);
      fireEvent.click(
        screen.getByText('module.shifu.previewArea.action').closest('button')!,
      );

      await waitFor(() => {
        expect(baseActions.unhideVariablesByKeys).toHaveBeenCalledWith(
          'shifu-1',
          [key],
        );
      });
      expect(baseActions.saveMdflow).toHaveBeenCalledWith({
        shifu_bid: 'shifu-1',
        outline_bid: 'lesson-1',
        data: mockShifuState.mdflow,
      });
      expect(baseActions.refreshProfileDefinitions).toHaveBeenCalledWith(
        'shifu-1',
      );
    },
  );

  test.each([
    'Show `{{` then ?[%{{ q }} A|B]',
    'Text <span title="{{">\n?[%{{ q }} A|B]',
    '\\{{ example ?[%{{ q }} A|B]',
  ])(
    'unhides a preview key after a literal marker example: %s',
    async source => {
      setLessonNode();
      mockShifuState.mdflow = source;
      mockShifuState.variables = ['q'];
      mockShifuState.hiddenVariables = ['q'];
      baseActions.prepareDebugSession.mockResolvedValue({
        variableValues: { q: '' },
        blockCount: 1,
        systemVariableKeys: [],
        allVariableKeys: ['q'],
        unusedVariableKeys: [],
      });

      render(<ScriptEditor id='shifu-1' />);
      fireEvent.click(
        screen.getByText('module.shifu.previewArea.action').closest('button')!,
      );

      await waitFor(() => {
        expect(baseActions.unhideVariablesByKeys).toHaveBeenCalledWith(
          'shifu-1',
          ['q'],
        );
      });
      expect(baseActions.saveMdflow).toHaveBeenCalledWith({
        shifu_bid: 'shifu-1',
        outline_bid: 'lesson-1',
        data: source,
      });
    },
  );

  test('keeps lesson preview disabled while the user profile is unresolved', () => {
    setLessonNode();
    mockUserStoreState.userInfo = null;

    render(<ScriptEditor id='shifu-1' />);

    expect(mockUseDebugSession).toHaveBeenLastCalledWith(
      expect.objectContaining({ creditInsufficientAudience: null }),
    );
    expect(
      screen.getByText('module.shifu.previewArea.action').closest('button'),
    ).toBeDisabled();
  });

  test.each([
    ['user-1', 'teacher'],
    ['another-owner', 'teacher-collaborator'],
  ])(
    'recovers preview ownership for course owner %s after profile loading fails',
    async (courseOwnerId, audience) => {
      jest.useFakeTimers();
      setLessonNode();
      mockShifuState.currentShifu.created_user_bid = courseOwnerId;
      mockUserStoreState.userInfo = null;
      mockRefreshUserInfo
        .mockRejectedValueOnce(new Error('Temporary profile failure'))
        .mockImplementationOnce(async () => {
          mockUserStoreState.userInfo = {
            user_bid: 'user-1',
            user_id: 'user-1',
            language: 'zh-CN',
          };
        });

      const { rerender } = render(<ScriptEditor id='shifu-1' />);
      const debugButton = screen
        .getByText('module.shifu.previewArea.action')
        .closest('button');
      expect(debugButton).toBeDisabled();
      expect(mockRefreshUserInfo).not.toHaveBeenCalled();

      await act(async () => {
        await jest.advanceTimersByTimeAsync(1000);
      });
      expect(mockRefreshUserInfo).toHaveBeenCalledTimes(1);
      expect(mockRefreshUserInfo).toHaveBeenLastCalledWith({
        skipErrorToast: true,
      });
      expect(debugButton).toBeDisabled();
      expect(mockUseDebugSession).toHaveBeenLastCalledWith(
        expect.objectContaining({ creditInsufficientAudience: null }),
      );

      await act(async () => {
        await jest.advanceTimersByTimeAsync(2000);
      });
      rerender(<ScriptEditor id='shifu-1' />);

      expect(mockRefreshUserInfo).toHaveBeenCalledTimes(2);
      expect(mockUseDebugSession).toHaveBeenLastCalledWith(
        expect.objectContaining({ creditInsufficientAudience: audience }),
      );
      expect(debugButton).toBeEnabled();

      await act(async () => {
        await jest.advanceTimersByTimeAsync(30000);
      });
      expect(mockRefreshUserInfo).toHaveBeenCalledTimes(2);
    },
  );

  test.each([
    { status: 401 },
    { status: 403 },
    { status: 404 },
    { status: 200, code: 401 },
    { status: 200, code: 403 },
    { status: 200, code: 1001 },
    { status: 200, code: 1004 },
    { status: 200, code: 1005 },
    { status: 200, code: 9002 },
  ])('stops profile recovery after a terminal error %j', async error => {
    jest.useFakeTimers();
    mockUserStoreState.userInfo = null;
    mockRefreshUserInfo.mockRejectedValue(error);

    render(<ScriptEditor id='shifu-1' />);

    await act(async () => {
      await jest.advanceTimersByTimeAsync(60000);
    });
    expect(mockRefreshUserInfo).toHaveBeenCalledTimes(1);
    expect(mockUseDebugSession).toHaveBeenLastCalledWith(
      expect.objectContaining({ creditInsufficientAudience: null }),
    );
  });

  test.each(['known-profile', 'guest', 'uninitialized', 'missing-token'])(
    'does not start profile recovery for %s',
    async state => {
      jest.useFakeTimers();
      if (state !== 'known-profile') {
        mockUserStoreState.userInfo = null;
      }
      mockUserStoreState.isGuest = state === 'guest';
      mockUserStoreState.isInitialized = state !== 'uninitialized';
      mockUserToken = state === 'missing-token' ? '' : 'token';

      render(<ScriptEditor id='shifu-1' />);

      await act(async () => {
        await jest.advanceTimersByTimeAsync(30000);
      });
      expect(mockRefreshUserInfo).not.toHaveBeenCalled();
    },
  );

  test('keeps only one profile recovery request in flight and stops after unmount', async () => {
    jest.useFakeTimers();
    mockUserStoreState.userInfo = null;
    let rejectRefresh: (error: Error) => void = () => undefined;
    mockRefreshUserInfo.mockReturnValueOnce(
      new Promise<void>((_resolve, reject) => {
        rejectRefresh = reject;
      }),
    );

    const { unmount } = render(
      <React.StrictMode>
        <ScriptEditor id='shifu-1' />
      </React.StrictMode>,
    );

    await act(async () => {
      await jest.advanceTimersByTimeAsync(30000);
    });
    expect(mockRefreshUserInfo).toHaveBeenCalledTimes(1);

    unmount();
    await act(async () => {
      rejectRefresh(new Error('Late profile failure'));
      await jest.advanceTimersByTimeAsync(30000);
    });
    expect(mockRefreshUserInfo).toHaveBeenCalledTimes(1);
  });

  test.each(['logout', 'token-change', 'unmount'])(
    'cancels pending profile retries on %s',
    async transition => {
      jest.useFakeTimers();
      mockUserStoreState.userInfo = null;
      mockRefreshUserInfo.mockRejectedValue(new Error('Temporary failure'));
      const { unmount } = render(<ScriptEditor id='shifu-1' />);

      await act(async () => {
        await jest.advanceTimersByTimeAsync(1000);
      });
      expect(mockRefreshUserInfo).toHaveBeenCalledTimes(1);

      if (transition === 'logout') {
        mockUserStoreState.isGuest = true;
      } else if (transition === 'token-change') {
        mockUserToken = 'new-session-token';
      } else {
        unmount();
      }

      await act(async () => {
        await jest.advanceTimersByTimeAsync(30000);
      });
      expect(mockRefreshUserInfo).toHaveBeenCalledTimes(1);
    },
  );

  test('defaults editor onboarding trigger source for direct editor entry', () => {
    expect(resolveEditorOnboardingTriggerSource(null)).toBe('editor_entry');
    expect(resolveEditorOnboardingTriggerSource('')).toBe('editor_entry');
    expect(resolveEditorOnboardingTriggerSource('unknown')).toBe(
      'editor_entry',
    );
    expect(resolveEditorOnboardingTriggerSource('manual_create')).toBe(
      'manual_create',
    );
    expect(resolveEditorOnboardingTriggerSource('lobster_create')).toBe(
      'lobster_create',
    );
    expect(resolveEditorOnboardingTriggerSource('skills_create')).toBe(
      'skills_create',
    );
  });

  test('still loads draft meta when a lesson node is selected', async () => {
    setLessonNode();
    mockLoadDraftMeta.mockResolvedValue({ revision: 3, updated_user: null });
    baseActions.loadMdflow.mockResolvedValue(true);

    render(<ScriptEditor id='shifu-1' />);

    await waitFor(() => {
      expect(mockLoadDraftMeta).toHaveBeenCalledWith('shifu-1', 'lesson-1');
    });
  });

  test('still loads draft meta for readonly lessons without starting draft sync', async () => {
    setLessonNode();
    mockShifuState.currentShifu = {
      bid: 'shifu-1',
      readonly: true,
      name: 'Course',
      created_user_bid: 'user-1',
    };
    mockLoadDraftMeta.mockResolvedValue({
      revision: 3,
      updated_at: '2026-07-02T10:00:00Z',
      updated_user: null,
    });

    render(<ScriptEditor id='shifu-1' />);

    await waitFor(() => {
      expect(mockLoadDraftMeta).toHaveBeenCalledWith('shifu-1', 'lesson-1');
    });
    expect(baseActions.loadMdflow).not.toHaveBeenCalled();
  });

  test('auto-syncs latest lesson content without opening conflict dialog when there are no local edits', async () => {
    setLessonNode();
    mockShifuState.baseRevision = 1;
    baseActions.hasUnsavedMdflow.mockReturnValue(false);
    mockLoadDraftMeta.mockResolvedValue({
      revision: 2,
      updated_user: { user_bid: 'other-user', phone: '13900139000' },
    });
    baseActions.loadMdflow.mockResolvedValue(true);

    render(<ScriptEditor id='shifu-1' />);

    await waitFor(() => {
      expect(baseActions.loadMdflow).toHaveBeenCalledWith(
        'lesson-1',
        'shifu-1',
        expect.any(Object),
      );
    });
    expect(
      screen.queryByTestId('draft-conflict-dialog'),
    ).not.toBeInTheDocument();
    expect(baseActions.setLatestDraftMeta).toHaveBeenCalledWith(
      expect.objectContaining({ revision: 2 }),
    );
    expect(baseActions.setAutosavePaused).toHaveBeenCalledWith(false);
  });

  test.each(['user-1', 'other-user'])(
    'silently syncs updates by %s and refreshes the header timestamp',
    async userBid => {
      setLessonNode();
      mockShifuState.baseRevision = 1;
      const initialMeta = {
        revision: 1,
        updated_at: '2026-11-03T01:00:00Z',
        updated_user: null,
      };
      mockShifuState.latestDraftMeta = initialMeta;
      mockLoadDraftMeta.mockResolvedValue(initialMeta);
      baseActions.loadMdflow.mockResolvedValue(true);
      baseActions.setLatestDraftMeta.mockImplementation(meta => {
        mockShifuState.latestDraftMeta = meta;
      });
      const { rerender } = render(<ScriptEditor id='shifu-1' />);
      await waitFor(() =>
        expect(baseActions.setLatestDraftMeta).toHaveBeenCalledWith(
          expect.objectContaining({ revision: 1 }),
        ),
      );
      rerender(<ScriptEditor id='shifu-1' />);
      expect(screen.getByTestId('lesson-history-link')).toHaveAttribute(
        'data-history-updated-at',
        '2026-11-03T01:00:00.000Z',
      );

      baseActions.loadMdflow.mockClear();
      const newerMeta = {
        revision: 2,
        updated_at: '2026-11-03T02:00:00Z',
        updated_user: { user_bid: userBid, phone: '13900139000' },
      };
      mockLoadDraftMeta.mockResolvedValue(newerMeta);
      await act(async () => window.dispatchEvent(new Event('focus')));
      rerender(<ScriptEditor id='shifu-1' />);

      expect(baseActions.loadMdflow).toHaveBeenCalledTimes(1);
      expect(baseActions.setLatestDraftMeta).toHaveBeenCalledWith(
        expect.objectContaining({ revision: 2 }),
      );
      expect(screen.getByTestId('lesson-history-link')).toHaveAttribute(
        'data-history-updated-at',
        '2026-11-03T02:00:00.000Z',
      );
      expect(toast).not.toHaveBeenCalled();
      expect(
        screen.queryByTestId('draft-conflict-dialog'),
      ).not.toBeInTheDocument();
    },
  );

  test('does not announce sync when the remote draft was not applied', async () => {
    setLessonNode();
    mockShifuState.baseRevision = 1;
    mockLoadDraftMeta.mockResolvedValue({ revision: 1, updated_user: null });
    baseActions.loadMdflow.mockResolvedValue(true);
    render(<ScriptEditor id='shifu-1' />);
    await waitFor(() =>
      expect(baseActions.setLatestDraftMeta).toHaveBeenCalledWith(
        expect.objectContaining({ revision: 1 }),
      ),
    );

    baseActions.loadMdflow.mockClear();
    baseActions.loadMdflow.mockResolvedValue(false);
    mockLoadDraftMeta.mockResolvedValue({ revision: 2, updated_user: null });
    await act(async () => window.dispatchEvent(new Event('focus')));

    expect(baseActions.loadMdflow).toHaveBeenCalledTimes(1);
    expect(toast).not.toHaveBeenCalled();
  });

  test.each(['content load', 'metadata load'])(
    'does not apply completed sync state after unmount during %s',
    async pendingStage => {
      setLessonNode();
      mockShifuState.baseRevision = 1;
      mockLoadDraftMeta.mockResolvedValue({ revision: 1, updated_user: null });
      baseActions.loadMdflow.mockResolvedValue(true);
      const { unmount } = render(<ScriptEditor id='shifu-1' />);
      await waitFor(() =>
        expect(baseActions.setLatestDraftMeta).toHaveBeenCalledWith(
          expect.objectContaining({ revision: 1 }),
        ),
      );

      let finishPending!: () => void;
      const pending = new Promise<void>(resolve => {
        finishPending = resolve;
      });
      const newerMeta = { revision: 2, updated_user: null };
      baseActions.loadMdflow.mockClear();
      mockLoadDraftMeta.mockReset();
      mockLoadDraftMeta.mockResolvedValue(newerMeta);
      if (pendingStage === 'content load') {
        baseActions.loadMdflow.mockImplementation(() =>
          pending.then(() => true),
        );
      } else {
        mockLoadDraftMeta
          .mockResolvedValueOnce(newerMeta)
          .mockImplementation(() => pending.then(() => newerMeta));
      }
      await act(async () => window.dispatchEvent(new Event('focus')));
      expect(baseActions.loadMdflow).toHaveBeenCalledTimes(1);
      unmount();
      baseActions.setLatestDraftMeta.mockClear();
      baseActions.setAutosavePaused.mockClear();
      await act(async () => finishPending());

      expect(baseActions.setLatestDraftMeta).not.toHaveBeenCalled();
      expect(baseActions.setAutosavePaused).not.toHaveBeenCalled();
      expect(toast).not.toHaveBeenCalled();
    },
  );

  test('opens conflict dialog when remote draft is newer and local edits exist', async () => {
    setLessonNode();
    mockShifuState.baseRevision = 1;
    mockLoadDraftMeta.mockResolvedValue({ revision: 1, updated_user: null });
    baseActions.loadMdflow.mockResolvedValue(true);

    render(<ScriptEditor id='shifu-1' />);

    await waitFor(() => {
      expect(baseActions.setLatestDraftMeta).toHaveBeenCalledWith(
        expect.objectContaining({ revision: 1 }),
      );
      expect(baseActions.loadMdflow).toHaveBeenCalledTimes(1);
    });
    await act(async () => {
      await Promise.resolve();
    });

    mockLoadDraftMeta.mockReset();
    baseActions.loadMdflow.mockClear();
    baseActions.setDraftConflict.mockClear();
    baseActions.setAutosavePaused.mockClear();
    baseActions.hasUnsavedMdflow.mockReturnValue(true);
    mockLoadDraftMeta.mockResolvedValue({
      revision: 2,
      updated_user: { user_bid: 'other-user', phone: '13900139000' },
    });

    await act(async () => {
      window.dispatchEvent(new Event('focus'));
      await Promise.resolve();
    });

    await waitFor(() => {
      expect(baseActions.setDraftConflict).toHaveBeenCalledWith(true);
    });
    expect(baseActions.setAutosavePaused).toHaveBeenCalledWith(true);
    expect(toast).not.toHaveBeenCalled();
  });

  test('leaves a retained failure to recovery when an earlier conflict poll returns', async () => {
    setLessonNode();
    mockShifuState.baseRevision = 8;
    mockLoadDraftMeta.mockResolvedValue({ revision: 8 });
    baseActions.loadMdflow.mockResolvedValue(true);
    render(<ScriptEditor id='shifu-1' />);
    await waitFor(() =>
      expect(baseActions.setLatestDraftMeta).toHaveBeenCalledWith(
        expect.objectContaining({ revision: 8 }),
      ),
    );
    baseActions.setDraftConflict.mockClear();
    mockCancelAutoSaveBlocks.mockClear();

    let finishPoll!: (meta: DraftMeta) => void;
    mockLoadDraftMeta.mockReturnValueOnce(
      new Promise<DraftMeta>(resolve => {
        finishPoll = resolve;
      }),
    );
    act(() => window.dispatchEvent(new Event('focus')));
    baseActions.hasUnsavedMdflow.mockReturnValue(true);
    // The store has retained the edit before the editor's next render.
    baseActions.hasRetainedLessonSave.mockReturnValue(true);
    await act(async () => {
      finishPoll({ revision: 9, updated_user: { user_bid: 'another-editor' } });
    });
    expect(baseActions.setDraftConflict).not.toHaveBeenCalled();
    expect(mockCancelAutoSaveBlocks).not.toHaveBeenCalled();
    expect(
      screen.queryByTestId('draft-conflict-dialog'),
    ).not.toBeInTheDocument();
  });

  test('does not open conflict dialog on lesson switch when remote revision is not newer', async () => {
    setLessonNode();
    mockShifuState.baseRevision = 10;
    baseActions.hasUnsavedMdflow.mockReturnValue(true);
    baseActions.loadMdflow.mockResolvedValue(false);
    mockLoadDraftMeta.mockResolvedValue({
      revision: 3,
      updated_user: { user_bid: 'user-1', phone: '13900139000' },
    });

    render(<ScriptEditor id='shifu-1' />);

    await waitFor(() => {
      expect(baseActions.loadMdflow).toHaveBeenCalledWith(
        'lesson-1',
        'shifu-1',
        expect.any(Object),
      );
    });

    expect(baseActions.setDraftConflict).not.toHaveBeenCalledWith(true);
    expect(baseActions.setAutosavePaused).not.toHaveBeenCalledWith(true);
    expect(
      screen.queryByTestId('draft-conflict-dialog'),
    ).not.toBeInTheDocument();
    expect(baseActions.setLatestDraftMeta).toHaveBeenCalledWith(
      expect.objectContaining({ revision: 3 }),
    );
  });

  test('does not open conflict dialog before base revision is initialized', async () => {
    setLessonNode();
    mockShifuState.baseRevision = null;
    baseActions.hasUnsavedMdflow.mockReturnValue(true);
    baseActions.loadMdflow.mockResolvedValue(false);
    mockLoadDraftMeta.mockResolvedValue({
      revision: 3,
      updated_user: { user_bid: 'user-1', phone: '13900139000' },
    });

    render(<ScriptEditor id='shifu-1' />);

    await waitFor(() => {
      expect(baseActions.loadMdflow).toHaveBeenCalledWith(
        'lesson-1',
        'shifu-1',
        expect.any(Object),
      );
    });

    expect(baseActions.setDraftConflict).not.toHaveBeenCalledWith(true);
    expect(baseActions.setAutosavePaused).not.toHaveBeenCalledWith(true);
    expect(
      screen.queryByTestId('draft-conflict-dialog'),
    ).not.toBeInTheDocument();
    expect(baseActions.setLatestDraftMeta).toHaveBeenCalledWith(
      expect.objectContaining({ revision: 3 }),
    );
  });

  test('keeps local editor typing from being echoed back as controlled content', async () => {
    setLessonNode();
    mockShifuState.mdflow = 'initial content';
    const { rerender } = render(<ScriptEditor id='shifu-1' />);

    await waitFor(() => {
      expect(mockMarkdownFlowEditor).toHaveBeenCalled();
    });

    const getLatestEditorProps = () =>
      mockMarkdownFlowEditor.mock.calls.at(-1)?.[0] as {
        content?: string;
        onChange?: (value: string) => void;
      };

    expect(getLatestEditorProps().content).toBe('initial content');

    act(() => {
      getLatestEditorProps().onChange?.(
        'initial content ?[{{ Ready? }} Yes|No]',
      );
    });

    rerender(<ScriptEditor id='shifu-1' />);

    expect(getLatestEditorProps().content).toBe('initial content');

    mockShifuState.mdflow = 'remote synced content';
    rerender(<ScriptEditor id='shifu-1' />);

    await waitFor(() => {
      expect(getLatestEditorProps().content).toBe('remote synced content');
    });
  });

  test('passes French locale through to MarkdownFlow editor', async () => {
    setLessonNode();
    const mockI18nState = getMockI18nState();
    const originalResolvedLanguage = mockI18nState.resolvedLanguage;
    const originalLanguage = mockI18nState.language;

    try {
      mockI18nState.resolvedLanguage = 'fr-FR';
      mockI18nState.language = 'fr-FR';

      render(<ScriptEditor id='shifu-1' />);

      await waitFor(() => {
        expect(mockMarkdownFlowEditor).toHaveBeenCalled();
      });

      expect(mockMarkdownFlowEditor.mock.calls.at(-1)?.[0]).toEqual(
        expect.objectContaining({
          locale: 'fr-FR',
        }),
      );
    } finally {
      mockI18nState.resolvedLanguage = originalResolvedLanguage;
      mockI18nState.language = originalLanguage;
    }
  });

  test.each(['es-ES', 'ur-PK'])(
    'leaves unknown authored language unset with %s editor controls',
    async language => {
      setLessonNode();
      const mockI18nState = getMockI18nState();
      const originalResolvedLanguage = mockI18nState.resolvedLanguage;
      const originalLanguage = mockI18nState.language;

      try {
        mockI18nState.resolvedLanguage = language;
        mockI18nState.language = language;

        render(<ScriptEditor id='shifu-1' />);

        await waitFor(() => {
          expect(mockMarkdownFlowEditor).toHaveBeenCalled();
        });

        expect(mockMarkdownFlowEditor.mock.calls.at(-1)?.[0]).toEqual(
          expect.objectContaining({ locale: language, lang: '' }),
        );
      } finally {
        mockI18nState.resolvedLanguage = originalResolvedLanguage;
        mockI18nState.language = originalLanguage;
      }
    },
  );

  test('renders the history entry as a same-window link for the current lesson', async () => {
    setLessonNode();

    render(<ScriptEditor id='shifu-1' />);

    const historyLink = screen.getByTitle(
      'module.shifu.history.title',
    ) as HTMLAnchorElement;

    expect(historyLink.getAttribute('href')).toBe(
      '/shifu/shifu-1/history?lessonid=lesson-1',
    );
    expect(historyLink).not.toHaveAttribute('target');
    expect(historyLink).not.toHaveAttribute('rel');
  });

  test('keeps history unavailable while another lesson has retained edits', () => {
    setLessonNode();
    mockShifuState.failedLessonSaves = [
      {
        shifuId: 'shifu-1',
        outlineId: 'lesson-2',
        lessonName: 'Other lesson',
        reason: 'conflict',
      },
    ];
    const { rerender } = render(<ScriptEditor id='shifu-1' />);
    expect(screen.queryByTestId('lesson-history-link')).not.toBeInTheDocument();
    expect(
      screen.getByText('module.shifu.draftRecovery.historyBlocked'),
    ).toBeVisible();
    expect(mockTrackEvent).not.toHaveBeenCalled();

    mockShifuState.failedLessonSaves = [];
    rerender(<ScriptEditor id='shifu-1' />);
    expect(screen.getByTestId('lesson-history-link')).toBeVisible();
    expect(
      screen.queryByText('module.shifu.draftRecovery.historyBlocked'),
    ).not.toBeInTheDocument();
  });

  test('does not use global save time as lesson history timestamp fallback', async () => {
    setLessonNode();
    mockShifuState.lastSaveTime = new Date('2026-06-30T12:00:00Z');
    mockShifuState.latestDraftMeta = null;

    render(<ScriptEditor id='shifu-1' />);

    expect(screen.getByTestId('lesson-history-link')).toHaveAttribute(
      'data-history-updated-at',
      '',
    );
  });

  test('tracks history entry clicks for the current lesson', async () => {
    setLessonNode();

    render(<ScriptEditor id='shifu-1' />);

    const historyLink = screen.getByTitle('module.shifu.history.title');
    historyLink.addEventListener('click', event => event.preventDefault());
    historyLink.click();

    expect(mockTrackEvent).toHaveBeenCalledWith('creator_lesson_history_click');
  });

  test.each<[string, boolean]>([
    ['Private lesson content', false],
    ['?[{{ learner_name }} A | B]\n?[{{性别_1}} A|B]\n?[{{café}} A|B]', false],
    ['?[{{ 你的性别是？ }} 男 | 女 | 秘密]', true],
    [
      'Private prompt ?[{{ user  name }} ...Name]\n?[{{ learner_name }} A|B]',
      true,
    ],
    ['?[{{ Which [path] | level//hint...? }} A | B]', true],
  ])(
    'tracks an accepted preview of %s before saving with only IDs and a syntax flag',
    async (mdflow, hasTextVariableKeys) => {
      setLessonNode();
      mockShifuState.mdflow = mdflow;
      baseActions.getCurrentMdflow.mockReturnValue(mdflow);
      // The shared hook absorbs transport failures; an unavailable tracker must not gate preview.
      mockTrackEvent.mockResolvedValue(false);
      const expectedPayload = {
        shifu_bid: 'shifu-1',
        outline_bid: 'lesson-1',
        has_text_variable_keys: hasTextVariableKeys,
        activation: 'start',
      };
      baseActions.saveMdflow.mockImplementation(async () => {
        expect(mockTrackEvent).toHaveBeenCalledWith(
          'creator_lesson_preview_click',
          expectedPayload,
        );
      });
      baseActions.prepareDebugSession.mockResolvedValue({
        variableValues: {},
        blockCount: 0,
        systemVariableKeys: [],
        allVariableKeys: [],
        unusedVariableKeys: [],
      });

      const { rerender } = render(<ScriptEditor id='shifu-1' />);
      expect(mockTrackEvent).not.toHaveBeenCalled();
      rerender(<ScriptEditor id='shifu-1' />);
      expect(mockTrackEvent).not.toHaveBeenCalled();
      const debugButton = screen
        .getByText('module.shifu.previewArea.action')
        .closest('button')!;
      fireEvent.click(debugButton);

      await waitFor(() => {
        expect(baseActions.prepareDebugSession).toHaveBeenCalledWith(
          mdflow,
          'shifu-1',
          'lesson-1',
        );
      });
      expect(baseActions.saveMdflow).toHaveBeenCalledWith({
        shifu_bid: 'shifu-1',
        outline_bid: 'lesson-1',
        data: mdflow,
      });
      expect(mockTrackEvent).toHaveBeenCalledTimes(1);
      expect(mockTrackEvent.mock.calls[0]).toEqual([
        'creator_lesson_preview_click',
        expectedPayload,
      ]);
      const payload = mockTrackEvent.mock.calls[0][1];
      expect(Object.keys(payload).sort()).toEqual([
        'activation',
        'has_text_variable_keys',
        'outline_bid',
        'shifu_bid',
      ]);
      for (const field of [
        'mdflow',
        'source',
        'name',
        'key',
        'keys',
        'variable_name',
        'variable_keys',
        'question',
        'prompt',
        'content',
        'answer',
      ]) {
        expect(payload).not.toHaveProperty(field);
      }
      expect(JSON.stringify(payload)).not.toContain(mdflow);
      rerender(<ScriptEditor id='shifu-1' />);
      expect(mockTrackEvent).toHaveBeenCalledTimes(1);

      await waitFor(() => expect(debugButton).not.toBeDisabled());
      fireEvent.click(debugButton);
      await waitFor(() => {
        expect(baseActions.prepareDebugSession).toHaveBeenCalledTimes(2);
      });
      expect(mockTrackEvent.mock.calls).toEqual([
        ['creator_lesson_preview_click', expectedPayload],
        ['creator_lesson_preview_click', expectedPayload],
      ]);
    },
  );

  test.each([
    'chapter',
    'unresolved_profile',
    'missing_course',
    'missing_lesson',
  ])('does not track preview when the %s guard prevents preview', guard => {
    setLessonNode();
    if (guard === 'chapter') mockShifuState.currentNode.depth = 0;
    if (guard === 'unresolved_profile') mockUserStoreState.userInfo = null;
    if (guard === 'missing_course') mockShifuState.currentShifu.bid = '';
    if (guard === 'missing_lesson') mockShifuState.currentNode.bid = '';
    const { rerender } = render(<ScriptEditor id='shifu-1' />);
    rerender(<ScriptEditor id='shifu-1' />);
    const debugAction = screen.queryByText('module.shifu.previewArea.action');
    if (guard === 'chapter') {
      expect(debugAction).not.toBeInTheDocument();
    } else {
      expect(debugAction).toBeInTheDocument();
      const debugButton = debugAction!.closest('button')!;
      if (guard !== 'missing_lesson') expect(debugButton).toBeDisabled();
      fireEvent.click(debugButton);
    }
    expect(mockTrackEvent).not.toHaveBeenCalled();
    expect(baseActions.saveMdflow).not.toHaveBeenCalled();
    expect(baseActions.prepareDebugSession).not.toHaveBeenCalled();
  });

  test('seeds a fresh Debug run with prepared values and explicit panel edits', async () => {
    setLessonNode();
    mockShifuState.mdflow =
      'Teach the topic the learner chose in their preferred language.';
    mockDebugVariableValues = {
      topic: 'Session-only topic',
      language: 'Session language',
      sessionNote: 'Only this lesson',
    };
    baseActions.prepareDebugSession.mockResolvedValue({
      variableValues: { topic: 'Saved topic', language: 'English' },
      blockCount: 1,
      systemVariableKeys: [],
    });
    const { rerender } = render(<ScriptEditor id='shifu-1' />);
    fireEvent.click(screen.getByLabelText('module.shifu.previewArea.open'));
    await waitFor(() => expect(mockDebugPanel).toHaveBeenCalled());
    act(() => {
      mockDebugPanel.mock.lastCall[0].onVariableChange('language', 'French');
    });
    expect(mockSetDebugVariableValue).toHaveBeenCalledWith(
      'language',
      'French',
    );

    const start = () =>
      fireEvent.click(
        screen.getByText('module.shifu.previewArea.action').closest('button')!,
      );
    start();
    await waitFor(() => expect(mockStartDebugRun).toHaveBeenCalledTimes(1));
    const expected = { topic: 'Saved topic', language: 'French' };
    expect(mockStartDebugRun).toHaveBeenLastCalledWith(
      expect.objectContaining({ variableValues: expected }),
    );
    expect(mockPersistDebugVariables).toHaveBeenLastCalledWith(
      expect.objectContaining({ variableValues: expected }),
    );

    act(() => {
      mockDebugPanel.mock.lastCall[0].onVariableChange(
        'topic',
        'Unapplied edit',
      );
    });
    mockShifuState.currentNode = {
      ...mockShifuState.currentNode,
      id: 'lesson-2',
      bid: 'lesson-2',
    };
    rerender(<ScriptEditor id='shifu-1' />);
    start();
    await waitFor(() => expect(mockStartDebugRun).toHaveBeenCalledTimes(2));
    expect(mockStartDebugRun).toHaveBeenLastCalledWith(
      expect.objectContaining({
        outlineBid: 'lesson-2',
        variableValues: { topic: 'Saved topic', language: 'English' },
      }),
    );
  });

  test.each([
    { supersededKeys: ['topic'], expectedTopic: 'Saved topic' },
    { supersededKeys: ['other'], expectedTopic: 'Manual topic' },
  ])(
    'reopens Debug with $expectedTopic after a commit',
    async ({ supersededKeys, expectedTopic }) => {
      setLessonNode();
      mockShifuState.mdflow =
        'Teach the topic the learner chose in their preferred language.';
      const prepared = {
        variableValues: { topic: 'Initial topic', language: 'English' },
        blockCount: 1,
        systemVariableKeys: [],
      };
      baseActions.prepareDebugSession.mockResolvedValueOnce(prepared);
      render(<ScriptEditor id='shifu-1' />);
      const start = () =>
        fireEvent.click(
          screen
            .getByText('module.shifu.previewArea.action')
            .closest('button')!,
        );

      start();
      await waitFor(() => expect(mockStartDebugRun).toHaveBeenCalledTimes(1));
      act(() => {
        const panel = mockDebugPanel.mock.lastCall[0];
        panel.onVariableChange('topic', 'Manual topic');
        panel.onVariableChange('language', 'French');
        const options = mockUseDebugSession.mock.lastCall[0];
        options.onVariableOverridesSuperseded(supersededKeys);
      });
      baseActions.prepareDebugSession.mockResolvedValueOnce({
        ...prepared,
        variableValues: { ...prepared.variableValues, topic: 'Saved topic' },
      });

      start();
      await waitFor(() => expect(mockStartDebugRun).toHaveBeenCalledTimes(2));
      const expected = { topic: expectedTopic, language: 'French' };
      expect(mockStartDebugRun).toHaveBeenLastCalledWith(
        expect.objectContaining({
          outlineBid: 'lesson-1',
          variableValues: expected,
        }),
      );
      expect(mockPersistDebugVariables).toHaveBeenLastCalledWith(
        expect.objectContaining({ variableValues: expected }),
      );
    },
  );

  test('provides answer-edit retry without content regeneration actions to Debug', async () => {
    setLessonNode();
    render(<ScriptEditor id='shifu-1' />);
    fireEvent.click(screen.getByLabelText('module.shifu.previewArea.open'));
    await waitFor(() => expect(mockDebugPanel).toHaveBeenCalled());
    const panelProps = mockDebugPanel.mock.lastCall?.[0];
    expect(panelProps).not.toHaveProperty('onRegenerate');
    expect(panelProps).not.toHaveProperty('onRetryRegeneration');
    expect(panelProps).not.toHaveProperty('showRegenerateAction');
    expect(panelProps.onRetryAnswerEdit).toBe(mockRetryDebugAnswerEdit);
  });

  const panelToggleEvent = 'creator_editor_panel_toggle';
  const panelToggle = (
    panel: 'catalog' | 'simulation',
    expanded: boolean,
    presentation: 'docked' | 'overlay' = 'docked',
  ) => [panelToggleEvent, { panel, expanded, presentation }];
  const toggleCalls = () =>
    mockTrackEvent.mock.calls.filter(([name]) => name === panelToggleEvent);
  const otherCalls = () =>
    mockTrackEvent.mock.calls.filter(([name]) => name !== panelToggleEvent);

  describe('responsive editor panels', () => {
    const originalMatchMedia = window.matchMedia;
    const listeners = new Set<() => void>();
    let width: number;
    const resize = (nextWidth: number) => {
      width = nextWidth;
      act(() => {
        for (const notify of [...listeners]) notify();
      });
    };
    const renderWideEditor = (viewport = 1400) => {
      resize(viewport);
      const user = userEvent.setup();
      const { rerender } = render(<ScriptEditor id='shifu-1' />);
      const catalog = screen.getByRole('button', {
        name: 'module.chat.closeCatalog',
      });
      const simulation = screen.getByTestId('learning-simulation-toggle');
      return { user, catalog, simulation, rerender };
    };

    beforeEach(() => {
      width = 900;
      window.matchMedia = jest.fn().mockImplementation((query: string) => ({
        get matches() {
          return query === '(width <= 900px)'
            ? width <= 900
            : query === '(width < 1156px)' && width < 1156;
        },
        addEventListener: (_: string, notify: () => void) =>
          listeners.add(notify),
        removeEventListener: (_: string, notify: () => void) =>
          listeners.delete(notify),
      }));
      setLessonNode();
      mockTrackEvent.mockResolvedValue(false);
    });
    afterEach(() => {
      listeners.clear();
      window.matchMedia = originalMatchMedia;
      window.localStorage.removeItem('shifu-outline-panel-width');
    });

    test('folds the catalog before simulation and restores the same workspace in reverse order', async () => {
      mockDebugItems = [
        {
          type: ChatContentItemType.INTERACTION,
          element_bid: 'question-1',
          content: '?[{{answer}} ...Your answer]',
        },
      ];
      const { user, catalog, simulation } = renderWideEditor();
      const tree = screen.getByTestId('outline-tree');
      const editor = screen.getByTestId('markdown-editor');
      expect(catalog).toHaveAttribute('aria-controls', 'editor-side-catalog');
      expect(simulation).toHaveAttribute(
        'aria-controls',
        'editor-side-simulation',
      );
      await user.click(simulation);
      const answer = screen.getByPlaceholderText('Your answer');
      fireEvent.change(answer, { target: { value: 'Draft answer' } });
      mockStopDebugRun.mockClear();
      mockResetDebugSession.mockClear();

      const expectLayout = (
        viewport: number,
        left: boolean,
        right: boolean,
      ) => {
        resize(viewport);
        expect(screen.queryByRole('dialog')).toBeNull();
        expect(screen.getByTestId('markdown-editor')).toBe(editor);
        expect(screen.getByTestId('outline-tree')).toBe(tree);
        expect(screen.getByPlaceholderText('Your answer')).toBe(answer);
        expect(answer).toHaveValue('Draft answer');
        for (const [toggle, open] of [
          [catalog, left],
          [simulation, right],
        ] as const) {
          expect(toggle).toBeInTheDocument();
          expect(toggle).toHaveAttribute('aria-expanded', String(open));
          const panel = document.getElementById(
            toggle.getAttribute('aria-controls')!,
          );
          expect(panel?.hasAttribute('inert')).toBe(!open);
          expect(panel?.getAttribute('aria-hidden') === 'true').toBe(!open);
        }
        expect(mockDebugPanel.mock.lastCall?.[0].playbackActive).toBe(right);
      };
      expectLayout(1156, true, true);
      expectLayout(1155, false, true);
      expectLayout(900, false, false);
      expectLayout(901, false, true);
      expectLayout(1400, true, true);
      expect(mockStartDebugRun).not.toHaveBeenCalled();
      expect(mockStopDebugRun).not.toHaveBeenCalled();
      expect(mockResetDebugSession).not.toHaveBeenCalled();
      expect(mockTrackEvent.mock.calls).toStrictEqual([
        panelToggle('simulation', true),
      ]);
    });

    test('respects manual folds across layout changes even when tracking fails', async () => {
      const { user, catalog, simulation } = renderWideEditor();
      mockTrackEvent
        .mockImplementationOnce(() => {
          throw new Error('Offline');
        })
        .mockRejectedValueOnce(new Error('Blocked'));
      await user.click(catalog);
      await user.click(simulation);
      expect(catalog).toHaveAttribute('aria-expanded', 'false');
      expect(simulation).toHaveAttribute('aria-expanded', 'true');
      resize(1024);
      await user.click(simulation);
      resize(800);
      resize(1400);
      expect(catalog).toHaveAttribute('aria-expanded', 'false');
      expect(simulation).toHaveAttribute('aria-expanded', 'false');
      expect(mockTrackEvent.mock.calls).toStrictEqual([
        panelToggle('catalog', false),
        panelToggle('simulation', true),
        panelToggle('simulation', false),
      ]);
    });

    test('docks the catalog until simulation needs space and only counts explicit toolbar actions', async () => {
      mockShifuState.currentShifu.readonly = true;
      const { user, catalog, simulation, rerender } = renderWideEditor(901);
      expect(catalog).toHaveAttribute('aria-expanded', 'true');
      expect(mockTrackEvent).not.toHaveBeenCalled();
      await user.click(simulation);
      expect(catalog).toHaveAttribute('aria-expanded', 'false');
      await user.click(catalog);
      expect(screen.getByRole('dialog')).toContainElement(
        screen.getByTestId('outline-tree'),
      );
      rerender(<ScriptEditor id='shifu-1' />);
      await user.keyboard('{Escape}');
      expect(catalog).toHaveFocus();
      expect(simulation).toHaveAttribute('aria-expanded', 'true');
      await user.click(catalog);
      await user.click(catalog);
      expect(screen.queryByRole('dialog')).toBeNull();
      expect(mockTrackEvent.mock.calls).toStrictEqual([
        panelToggle('simulation', true),
        panelToggle('catalog', true, 'overlay'),
        panelToggle('catalog', true, 'overlay'),
        panelToggle('catalog', false, 'overlay'),
      ]);
      for (const [, payload] of mockTrackEvent.mock.calls) {
        for (const key of [
          'shifu_bid',
          'outline_bid',
          'name',
          'prompt',
          'mdflow',
          'answer',
        ]) {
          expect(payload).not.toHaveProperty(key);
        }
      }
    });

    test('allows toolbar actions without tracking when a course has not loaded', async () => {
      mockShifuState.currentShifu.bid = '';
      const { user, catalog } = renderWideEditor();
      await user.click(catalog);
      expect(catalog).toHaveAttribute('aria-expanded', 'false');
      expect(mockTrackEvent).not.toHaveBeenCalled();
    });

    test.each([true, false])(
      'dismisses the catalog from its backdrop with a loaded course: %s',
      async loaded => {
        if (!loaded) mockShifuState.currentShifu.bid = '';
        const user = userEvent.setup();
        const { rerender } = render(<ScriptEditor id='shifu-1' />);
        const toggle = screen.getByRole('button', {
          name: 'module.shifu.catalog',
        });
        await user.click(toggle);
        const prompt = screen.getByTestId('teaching-prompt-workspace');
        expect(prompt).toHaveAttribute('inert');
        mockTrackEvent.mockClear().mockRejectedValueOnce(new Error('Offline'));
        rerender(<ScriptEditor id='shifu-1' />);
        const backdrop = screen
          .getAllByLabelText('module.chat.closeCatalog')
          .find(el => el.getAttribute('aria-hidden') === 'true');
        await user.click(backdrop!);
        expect(toggle).toHaveFocus();
        expect(prompt).not.toHaveAttribute('inert');
        expect(screen.queryByRole('dialog')).toBeNull();
        expect(mockTrackEvent.mock.calls).toStrictEqual(
          loaded ? [['creator_editor_catalog_backdrop_close', {}]] : [],
        );
      },
    );

    test('keeps focus in a simulation answer when it docks and returns focus when it folds', async () => {
      mockDebugItems = [
        {
          type: ChatContentItemType.INTERACTION,
          element_bid: 'question-1',
          content: '?[{{answer}} ...Your answer]',
        },
      ];
      const user = userEvent.setup();
      render(<ScriptEditor id='shifu-1' />);
      const toggle = screen.getByTestId('learning-simulation-toggle');
      await user.click(toggle);
      const answer = screen.getByPlaceholderText('Your answer');
      await user.click(answer);
      resize(1024);
      expect(answer).toHaveFocus();
      resize(900);
      expect(toggle).toHaveFocus();
      expect(screen.queryByRole('dialog')).toBeNull();
    });

    test('keeps compact mode through the full teaching prompt width', () => {
      render(<ScriptEditor id='shifu-1' />);

      expect(window.matchMedia).toHaveBeenCalledWith('(width <= 900px)');
      const workspace = screen.getByTestId('teaching-prompt-workspace');
      expect(workspace.firstElementChild).toHaveStyle({ maxWidth: '900px' });
    });

    test.each([256, 340])(
      'uses the expanded outline width of %ipx for the compact catalog',
      async width => {
        if (width !== 256) {
          window.localStorage.setItem(
            'shifu-outline-panel-width',
            String(width),
          );
        }
        const user = userEvent.setup();
        render(<ScriptEditor id='shifu-1' />);
        await user.click(
          screen.getByRole('button', { name: 'module.shifu.catalog' }),
        );
        expect(screen.getByRole('dialog').parentElement).toHaveStyle({
          '--editor-outline-width': `${width}px`,
        });
        expect(screen.getByTestId('outline-panel')).toHaveStyle({
          width: `${width}px`,
        });
      },
    );

    test('keeps the lesson and catalog mounted and records each panel opening once', async () => {
      const user = userEvent.setup();
      const { rerender } = render(<ScriptEditor id='shifu-1' />);
      const editor = await screen.findByTestId('markdown-editor');
      const tree = screen.getByTestId('outline-tree');
      const catalog = screen.getByRole('button', {
        name: 'module.shifu.catalog',
      });
      const simulation = screen.getByRole('button', {
        name: 'module.shifu.previewArea.title',
      });
      expect(screen.queryByRole('dialog')).toBeNull();
      expect(mockTrackEvent).not.toHaveBeenCalled();

      await user.click(catalog);
      expect(screen.getByRole('dialog')).toContainElement(tree);
      expect(screen.getByRole('banner').closest('[inert]')).toBeNull();
      expect(
        screen.getByRole('button', { name: 'module.chat.closeCatalog' }),
      ).toHaveFocus();
      rerender(<ScriptEditor id='shifu-1' />);
      await user.keyboard('{Escape}');
      expect(catalog).toHaveFocus();

      await user.click(simulation);
      await user.click(
        screen.getByRole('button', { name: 'module.shifu.previewArea.close' }),
      );
      expect(simulation).toHaveFocus();
      await user.click(catalog);
      await user.keyboard('{Escape}');
      expect(screen.queryByRole('dialog')).toBeNull();
      expect(screen.getByTestId('outline-tree')).toBe(tree);
      expect(screen.getByTestId('markdown-editor')).toBe(editor);
      expect(mockTrackEvent.mock.calls).toEqual([
        [
          'creator_editor_panel_open',
          { panel: 'catalog', entry: 'panel_control' },
        ],
        [
          'creator_editor_panel_open',
          { panel: 'simulation', entry: 'panel_control' },
        ],
        [
          'creator_editor_panel_open',
          { panel: 'catalog', entry: 'panel_control' },
        ],
      ]);
    });

    test('folds each panel with its navigation button and switches directly between panels', async () => {
      const user = userEvent.setup();
      render(<ScriptEditor id='shifu-1' />);
      const catalog = screen.getByRole('button', {
        name: 'module.shifu.catalog',
      });
      const simulation = screen.getByRole('button', {
        name: 'module.shifu.previewArea.title',
      });
      await user.click(catalog);
      expect(catalog).toHaveAttribute('aria-expanded', 'true');
      expect(catalog.closest('[inert]')).toBeNull();
      await user.click(catalog);
      expect(catalog).toHaveAttribute('aria-expanded', 'false');
      expect(catalog).toHaveFocus();
      await user.click(catalog);
      await user.click(simulation);
      expect(catalog).toHaveAttribute('aria-expanded', 'false');
      expect(simulation).toHaveAttribute('aria-expanded', 'true');
      simulation.focus();
      await user.keyboard('{Enter}');
      expect(simulation).toHaveFocus();
      expect(simulation).toHaveAttribute('aria-expanded', 'false');
      expect(screen.queryByRole('dialog')).toBeNull();
      expect(mockTrackEvent.mock.calls).toEqual([
        [
          'creator_editor_panel_open',
          { panel: 'catalog', entry: 'panel_control' },
        ],
        ['creator_editor_panel_fold', { panel: 'catalog' }],
        [
          'creator_editor_panel_open',
          { panel: 'catalog', entry: 'panel_control' },
        ],
        [
          'creator_editor_panel_open',
          { panel: 'simulation', entry: 'panel_control' },
        ],
        ['creator_editor_panel_fold', { panel: 'simulation' }],
      ]);
    });

    test('distinguishes starting Debug from reopening its session', async () => {
      const user = userEvent.setup();
      baseActions.prepareDebugSession.mockResolvedValue({
        variableValues: {},
        blockCount: 1,
        systemVariableKeys: [],
        allVariableKeys: [],
        unusedVariableKeys: [],
      });
      render(<ScriptEditor id='shifu-1' />);
      const start = screen.getByRole('button', {
        name: 'module.shifu.previewArea.action',
      });
      await user.click(start);
      await waitFor(() => expect(mockStartDebugRun).toHaveBeenCalledTimes(1));
      await user.keyboard('{Escape}');
      expect(start).toHaveFocus();
      await user.click(
        screen.getByRole('button', { name: 'module.shifu.previewArea.title' }),
      );
      expect(mockStartDebugRun).toHaveBeenCalledTimes(1);
      expect(
        mockTrackEvent.mock.calls.filter(
          ([name]) => name === 'creator_editor_panel_open',
        ),
      ).toEqual([
        ['creator_editor_panel_open', { panel: 'simulation', entry: 'debug' }],
        [
          'creator_editor_panel_open',
          { panel: 'simulation', entry: 'panel_control' },
        ],
      ]);
    });

    test('returns focus to the simulation toggle while Debug is preparing', async () => {
      const user = userEvent.setup();
      let finishSave: () => void = () => {};
      baseActions.saveMdflow.mockReturnValueOnce(
        new Promise<void>(resolve => {
          finishSave = resolve;
        }),
      );
      render(<ScriptEditor id='shifu-1' />);
      await user.click(screen.getByTestId('learning-simulation-start'));
      expect(screen.getByTestId('learning-simulation-start')).toBeDisabled();
      await user.keyboard('{Escape}');
      expect(screen.getByTestId('learning-simulation-toggle')).toHaveFocus();
      await act(async () => finishSave());
    });

    test('opens Catalog without emitting panel analytics when the course ID is missing', async () => {
      const user = userEvent.setup();
      mockShifuState.currentShifu.bid = '';
      render(<ScriptEditor id='shifu-1' />);
      await user.click(
        screen.getByRole('button', { name: 'module.shifu.catalog' }),
      );
      expect(screen.getByRole('dialog')).toContainElement(
        screen.getByTestId('outline-tree'),
      );
      await user.click(
        screen.getByRole('button', { name: 'module.shifu.catalog' }),
      );
      expect(screen.queryByRole('dialog')).toBeNull();
      expect(mockTrackEvent).not.toHaveBeenCalled();
    });
  });

  test('records each toolbar toggle but only counts non-pointer activations for accessibility', async () => {
    const user = userEvent.setup();
    setLessonNode();
    mockTrackEvent.mockResolvedValue(false);
    render(<ScriptEditor id='shifu-1' />);
    const editor = await screen.findByTestId('markdown-editor');
    const toggle = screen.getByRole('button', {
      name: 'module.chat.closeCatalog',
    });
    await user.click(toggle);
    expect(mockTrackEvent.mock.calls).toStrictEqual([
      panelToggle('catalog', false),
    ]);
    await user.keyboard('{Enter}');
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    await user.keyboard(' ');
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(screen.getByTestId('markdown-editor')).toBe(editor);
    expect(toggleCalls()).toStrictEqual([
      panelToggle('catalog', false),
      panelToggle('catalog', true),
      panelToggle('catalog', false),
    ]);
    expect(otherCalls()).toEqual([
      ['creator_editor_control_activate', { control: 'outline_expand' }],
      ['creator_editor_control_activate', { control: 'outline_collapse' }],
    ]);
    expect(otherCalls()[0][1]).not.toHaveProperty('shifu_bid');
  });

  test('preserves a typed teaching prompt while switching between compact panels', async () => {
    const originalMatchMedia = window.matchMedia;
    window.matchMedia = jest.fn().mockReturnValue({
      matches: true,
      addEventListener: jest.fn(),
      removeEventListener: jest.fn(),
    });
    setLessonNode();
    mockMarkdownFlowEditor.mockImplementation(
      ({
        content,
        onChange,
      }: {
        content: string;
        onChange: (value: string) => void;
      }) => (
        <textarea
          aria-label='Teaching prompt'
          defaultValue={content}
          onChange={event => onChange(event.target.value)}
        />
      ),
    );

    try {
      const user = userEvent.setup();
      render(<ScriptEditor id='shifu-1' />);
      await user.type(
        screen.getByRole('textbox', { name: 'Teaching prompt' }),
        'Ask learners to explain their reasoning.',
      );

      await user.click(
        screen.getByRole('button', { name: 'module.shifu.catalog' }),
      );
      expect(
        screen.getByRole('dialog', { name: 'module.shifu.catalog' }),
      ).toBeVisible();
      await user.click(
        screen.getByRole('button', { name: 'module.shifu.previewArea.title' }),
      );
      expect(
        screen.getByRole('dialog', { name: 'module.shifu.previewArea.title' }),
      ).toBeVisible();
      expect(
        screen.queryByRole('dialog', { name: 'module.shifu.catalog' }),
      ).toBeNull();

      await user.keyboard('{Escape}');
      expect(screen.queryByRole('dialog')).toBeNull();
      expect(
        screen.getByRole('textbox', { name: 'Teaching prompt' }),
      ).toHaveValue('Ask learners to explain their reasoning.');
    } finally {
      window.matchMedia = originalMatchMedia;
    }
  });

  test('keeps keyboard focus on the Learning Simulation toggle in both directions', async () => {
    const user = userEvent.setup();
    setLessonNode();
    render(<ScriptEditor id='shifu-1' />);
    const expand = () =>
      screen.getByRole('button', { name: 'module.shifu.previewArea.open' });
    const collapse = () =>
      screen.getByRole('button', { name: 'module.shifu.previewArea.close' });
    expand().focus();

    await user.keyboard('{Enter}');
    expect(collapse()).toHaveFocus();

    await user.keyboard('{Enter}');
    expect(expand()).toHaveFocus();
  });

  test('records a keyboard reopen separately from a Debug start', async () => {
    const user = userEvent.setup();
    setLessonNode();
    const mdflow = '?[{{ 你的性别是？ }} 男 | 女]';
    mockShifuState.mdflow = mdflow;
    baseActions.getCurrentMdflow.mockReturnValue(mdflow);
    // The shared hook absorbs transport failures; an unavailable tracker must not gate the pane.
    mockTrackEvent.mockResolvedValue(false);
    baseActions.prepareDebugSession.mockResolvedValue({
      variableValues: {},
      blockCount: 0,
      systemVariableKeys: [],
      allVariableKeys: [],
      unusedVariableKeys: [],
    });
    const startPayload = {
      shifu_bid: 'shifu-1',
      outline_bid: 'lesson-1',
      has_text_variable_keys: true,
      activation: 'start',
    };
    const reopenPayload = {
      ...startPayload,
      activation: 'keyboard_reopen',
    };
    const previewEvent = (payload: typeof startPayload) => [
      'creator_lesson_preview_click',
      payload,
    ];

    render(<ScriptEditor id='shifu-1' />);
    expect(mockTrackEvent).not.toHaveBeenCalled();

    const startButton = screen.getByRole('button', {
      name: 'module.shifu.previewArea.action',
    });
    startButton.focus();
    await user.keyboard('{Enter}');
    await waitFor(() => expect(mockStartDebugRun).toHaveBeenCalledTimes(1));
    expect(mockTrackEvent.mock.calls).toEqual([previewEvent(startPayload)]);

    const collapse = () =>
      screen.getByRole('button', { name: 'module.shifu.previewArea.close' });
    const expand = () =>
      screen.getByRole('button', { name: 'module.shifu.previewArea.open' });
    collapse().focus();
    await user.keyboard('{Enter}');
    expect(expand()).toHaveFocus();
    expect(otherCalls()).toEqual([previewEvent(startPayload)]);

    await user.keyboard('{Enter}');
    expect(collapse()).toHaveFocus();
    expect(otherCalls()).toEqual([
      previewEvent(startPayload),
      previewEvent(reopenPayload),
    ]);

    await user.click(collapse());
    await user.click(expand());
    expect(collapse()).toHaveFocus();
    expect(otherCalls()).toHaveLength(2);

    collapse().focus();
    await user.keyboard('{Enter}');
    expect(otherCalls()).toHaveLength(2);
    await user.keyboard('{Enter}');
    expect(otherCalls()).toEqual([
      previewEvent(startPayload),
      previewEvent(reopenPayload),
      previewEvent(reopenPayload),
    ]);
    const cycle = [
      panelToggle('simulation', false),
      panelToggle('simulation', true),
    ];
    expect(toggleCalls()).toStrictEqual([...cycle, ...cycle, ...cycle]);

    const payload = otherCalls()[1][1];
    expect(Object.keys(payload).sort()).toEqual([
      'activation',
      'has_text_variable_keys',
      'outline_bid',
      'shifu_bid',
    ]);
    for (const field of [
      'mdflow',
      'source',
      'name',
      'key',
      'keys',
      'variable_name',
      'variable_keys',
      'question',
      'prompt',
      'content',
      'answer',
    ]) {
      expect(payload).not.toHaveProperty(field);
    }
    expect(JSON.stringify(payload)).not.toContain(mdflow);
    expect(mockStartDebugRun).toHaveBeenCalledTimes(1);
  });

  test('does not record a keyboard pane open when preview is not eligible', async () => {
    const user = userEvent.setup();
    setLessonNode();
    mockShifuState.isMdflowLoaded = false;
    mockTrackEvent.mockResolvedValue(false);
    render(<ScriptEditor id='shifu-1' />);

    const expand = screen.getByRole('button', {
      name: 'module.shifu.previewArea.open',
    });
    expand.focus();
    await user.keyboard('{Enter}');

    expect(
      screen.getByRole('button', { name: 'module.shifu.previewArea.close' }),
    ).toHaveFocus();
    expect(mockTrackEvent.mock.calls).toStrictEqual([
      panelToggle('simulation', true),
    ]);
    expect(baseActions.prepareDebugSession).not.toHaveBeenCalled();
  });

  test.each([
    {
      answerType: 'text answer',
      content: '?[{{answer}} ...Your answer]',
      enterDraft: () =>
        fireEvent.change(screen.getByPlaceholderText('Your answer'), {
          target: { value: 'My draft response' },
        }),
      expectDraft: () =>
        expect(screen.getByPlaceholderText('Your answer')).toHaveValue(
          'My draft response',
        ),
    },
    {
      answerType: 'checkbox selection',
      content: '?[{{answer}} First option || Second option]',
      enterDraft: () =>
        fireEvent.click(screen.getByRole('checkbox', { name: 'First option' })),
      expectDraft: () =>
        expect(
          screen.getByRole('checkbox', { name: 'First option' }),
        ).toBeChecked(),
    },
  ])(
    'keeps the pending $answerType when Learning Simulation is collapsed and reopened',
    async ({ content, enterDraft, expectDraft }) => {
      setLessonNode();
      mockDebugItems = [
        {
          type: ChatContentItemType.INTERACTION,
          element_bid: 'question-1',
          content,
        },
      ];
      baseActions.prepareDebugSession.mockResolvedValue({
        variableValues: {},
        blockCount: 1,
        systemVariableKeys: [],
      });
      render(<ScriptEditor id='shifu-1' />);

      fireEvent.click(
        screen.getByRole('button', { name: 'module.shifu.previewArea.action' }),
      );
      await waitFor(() => expect(mockStartDebugRun).toHaveBeenCalled());
      enterDraft();
      expectDraft();

      fireEvent.click(
        screen.getByRole('button', { name: 'module.shifu.previewArea.close' }),
      );
      expect(
        screen.queryByRole('heading', {
          name: 'module.shifu.previewArea.title',
        }),
      ).not.toBeInTheDocument();

      fireEvent.click(
        screen.getByRole('button', { name: 'module.shifu.previewArea.open' }),
      );
      expectDraft();
      expect(mockStartDebugRun).toHaveBeenCalledTimes(1);
    },
  );

  test('stops embedded lesson video when Learning Simulation collapses without losing the answer or transcript position', async () => {
    const transcriptHeading = 'Where the explanation stays';
    const pausableSrc = '/lesson-video.html';
    const externalSrc = 'https://player.example/embed/lesson';
    setLessonNode();
    mockDebugItems = [
      {
        type: ChatContentItemType.CONTENT,
        element_bid: 'teaching-1',
        element_type: 'text',
        content: [
          `### ${transcriptHeading}`,
          '',
          'Keep this explanation in view while the clip plays.',
          '',
          `<iframe title="Pausable lesson" data-tag="video" src="${pausableSrc}"></iframe>`,
          '',
          `<iframe title="External lesson" data-tag="video" src="${externalSrc}"></iframe>`,
        ].join('\n'),
      },
      {
        type: ChatContentItemType.INTERACTION,
        element_bid: 'question-1',
        content: '?[{{answer}} ...Your answer]',
      },
    ];
    baseActions.prepareDebugSession.mockResolvedValue({
      variableValues: {},
      blockCount: 2,
      systemVariableKeys: [],
    });
    // Jest's JSDOM omits the browser API MarkdownFlow uses to copy a video tree.
    globalThis.structuredClone ??= value => deserialize(serialize(value));
    render(<ScriptEditor id='shifu-1' />);

    fireEvent.click(
      screen.getByRole('button', { name: 'module.shifu.previewArea.action' }),
    );
    await waitFor(() => expect(mockStartDebugRun).toHaveBeenCalled());

    const frameByTitle = (title: string) =>
      document.querySelector<HTMLIFrameElement>(`iframe[title="${title}"]`);
    await waitFor(() => {
      expect(frameByTitle('Pausable lesson')?.getAttribute('src')).toContain(
        'lesson-video.html',
      );
      expect(frameByTitle('External lesson')?.getAttribute('src')).toContain(
        'player.example',
      );
    });
    const pausable = frameByTitle('Pausable lesson')!;
    const external = frameByTitle('External lesson')!;
    const restoredExternalSrc = external.getAttribute('src');
    const lessonDocument = pausable.contentDocument!;
    if (!lessonDocument.documentElement) {
      lessonDocument.append(lessonDocument.createElement('html'));
    }
    if (!lessonDocument.body) {
      lessonDocument.documentElement.append(
        lessonDocument.createElement('body'),
      );
    }
    const lessonVideo = lessonDocument.createElement('video');
    let lessonPaused = false;
    const pauseLesson = jest.fn(() => {
      lessonPaused = true;
    });
    const playLesson = jest.fn();
    Object.defineProperty(lessonVideo, 'paused', {
      configurable: true,
      get: () => lessonPaused,
    });
    Object.defineProperty(lessonVideo, 'pause', {
      configurable: true,
      value: pauseLesson,
    });
    Object.defineProperty(lessonVideo, 'play', {
      configurable: true,
      value: playLesson,
    });
    lessonDocument.body.append(lessonVideo);

    const answer = screen.getByPlaceholderText('Your answer');
    fireEvent.change(answer, { target: { value: 'My draft response' } });
    const transcript = screen
      .getByRole('heading', { name: transcriptHeading })
      .closest('[class*="debugAreaContent"]') as HTMLElement;
    transcript.scrollTop = 320;

    fireEvent.click(
      screen.getByRole('button', { name: 'module.shifu.previewArea.close' }),
    );

    expect(pauseLesson).toHaveBeenCalled();
    expect(lessonPaused).toBe(true);
    expect(playLesson).not.toHaveBeenCalled();
    expect(pausable.isConnected).toBe(true);
    expect(pausable.getAttribute('src')).toContain('lesson-video.html');
    expect(lessonDocument.body.contains(lessonVideo)).toBe(true);
    expect(external.isConnected).toBe(true);
    expect(external.getAttribute('src')).toBe('about:blank');
    expect(answer.isConnected).toBe(true);
    expect(answer).toHaveValue('My draft response');
    expect(transcript.isConnected).toBe(true);
    expect(transcript.scrollTop).toBe(320);
    expect(transcript).toHaveTextContent(transcriptHeading);

    fireEvent.click(
      screen.getByRole('button', { name: 'module.shifu.previewArea.open' }),
    );

    expect(playLesson).not.toHaveBeenCalled();
    expect(answer).toHaveValue('My draft response');
    expect(transcript.scrollTop).toBe(320);
    expect(transcript).toHaveTextContent(transcriptHeading);
    expect(external.getAttribute('src')).toBe(restoredExternalSrc);
    expect(mockStartDebugRun).toHaveBeenCalledTimes(1);
  });

  test('omits answer-edit retry when the current Debug run cannot be retried', async () => {
    setLessonNode();
    mockCanRetryAnswerEdit = false;
    render(<ScriptEditor id='shifu-1' />);
    fireEvent.click(screen.getByLabelText('module.shifu.previewArea.open'));
    await waitFor(() => expect(mockDebugPanel).toHaveBeenCalled());
    expect(mockDebugPanel.mock.lastCall?.[0].onRetryAnswerEdit).toBeUndefined();
  });

  test('renders the dedicated history layout in history mode', async () => {
    setLessonNode();
    baseActions.loadMdflowHistory.mockResolvedValue([
      {
        version_id: 11,
        updated_at: '2026-05-19T10:00:00Z',
        updated_user_name: 'Operator',
        updated_user_bid: 'user-1',
      },
    ]);
    baseActions.loadMdflowHistoryVersionDetail.mockResolvedValue({
      version_id: 11,
      content: 'history body',
      updated_at: '2026-05-19T10:00:00Z',
      updated_user_name: 'Operator',
      updated_user_bid: 'user-1',
      restored: false,
    });

    render(
      <ScriptEditor
        id='shifu-1'
        initialViewMode='history'
      />,
    );

    expect(
      screen.getByText('module.shifu.history.backToDocument'),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(baseActions.loadMdflowHistory).toHaveBeenCalledWith(
        'shifu-1',
        'lesson-1',
      );
    });
    await waitFor(() => {
      expect(baseActions.loadMdflowHistoryVersionDetail).toHaveBeenCalledWith(
        'shifu-1',
        'lesson-1',
        11,
      );
    });
    expect(
      screen.getByText('module.shifu.history.backToDocument'),
    ).toBeInTheDocument();
    expect(
      screen.getByText('module.shifu.history.backToDocument'),
    ).toHaveAttribute('href', '/shifu/shifu-1?lessonid=lesson-1');
  });
});
