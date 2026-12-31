import React from 'react';
import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react';
import api from '@/api';
import AdminOperationUserDetailPage from './page';

const mockPush = jest.fn();
const mockTrackEvent = jest.fn();
const mockRefresh = jest.fn();
const mockScrollIntoView = jest.fn();
const mockBrowserTimeZone = jest.fn(() => 'UTC');
let currentUserBid = 'user-1';
let mockLanguage = 'en-US';
const translationCache = new Map<string, { t: (key: string) => string }>();
const baseTranslation = (namespace?: string | string[]) => {
  const ns = Array.isArray(namespace) ? namespace[0] : namespace;
  const cacheKey = ns || 'translation';
  if (!translationCache.has(cacheKey)) {
    translationCache.set(cacheKey, {
      t: (key: string) => (ns && ns !== 'translation' ? `${ns}.${key}` : key),
    });
  }
  return translationCache.get(cacheKey)!;
};

const mockUserState: {
  isInitialized: boolean;
  isGuest: boolean;
  userInfo: { is_operator: boolean } | null;
} = {
  isInitialized: true,
  isGuest: false,
  userInfo: { is_operator: true },
};

jest.mock('next/navigation', () => ({
  useRouter: () => ({
    push: mockPush,
    replace: jest.fn(),
    refresh: mockRefresh,
  }),
  useParams: () => ({
    user_bid: currentUserBid,
  }),
}));

jest.mock('next/link', () => ({
  __esModule: true,
  default: ({
    href,
    children,
    ...props
  }: React.PropsWithChildren<{ href: string }>) => (
    <a
      href={href}
      {...props}
    >
      {children}
    </a>
  ),
}));

jest.mock('@/api', () => ({
  __esModule: true,
  default: {
    getAdminOperationUserDetail: jest.fn(),
    getAdminOperationUserCredits: jest.fn(),
    getAdminOperationUserCreditUsageDetail: jest.fn(),
  },
}));

jest.mock('@/hooks/use-tracking', () => ({
  useTracking: () => ({ trackEvent: mockTrackEvent }),
}));

jest.mock('@/store', () => ({
  __esModule: true,
  useUserStore: (selector: (state: typeof mockUserState) => unknown) =>
    selector(mockUserState),
  useEnvStore: (
    selector: (state: {
      loginMethodsEnabled: string[];
      defaultLoginMethod: string;
      currencySymbol: string;
    }) => unknown,
  ) =>
    selector({
      loginMethodsEnabled: ['email'],
      defaultLoginMethod: 'email',
      currencySymbol: '¥',
    }),
}));

jest.mock('@/lib/browser-timezone', () => ({
  getBrowserTimeZone: () => mockBrowserTimeZone(),
}));

jest.mock('react-i18next', () => ({
  useTranslation: (namespace?: string | string[]) => ({
    ...baseTranslation(namespace),
    i18n: {
      get language() {
        return mockLanguage;
      },
    },
  }),
}));

jest.mock('@/components/ui/Tooltip', () => ({
  __esModule: true,
  TooltipProvider: ({ children }: React.PropsWithChildren) => (
    <div>{children}</div>
  ),
  Tooltip: ({ children }: React.PropsWithChildren) => <div>{children}</div>,
  TooltipTrigger: ({ children }: React.PropsWithChildren) => <>{children}</>,
  TooltipContent: ({ children }: React.PropsWithChildren) => (
    <div>{children}</div>
  ),
}));

jest.mock('@/components/loading', () => ({
  __esModule: true,
  default: () => <div data-testid='loading-indicator' />,
}));

jest.mock('@/components/ErrorDisplay', () => ({
  __esModule: true,
  default: ({ errorMessage }: { errorMessage: string }) => (
    <div>{errorMessage}</div>
  ),
}));

jest.mock('@/components/ui/Tabs', () => {
  const ReactModule = jest.requireActual('react') as typeof React;
  const TabsContext = ReactModule.createContext<{
    value: string;
    onValueChange: (value: string) => void;
  }>({
    value: '',
    onValueChange: () => undefined,
  });

  return {
    __esModule: true,
    Tabs: ({
      value,
      onValueChange,
      children,
    }: React.PropsWithChildren<{
      value: string;
      onValueChange: (value: string) => void;
    }>) => (
      <TabsContext.Provider value={{ value, onValueChange }}>
        <div>{children}</div>
      </TabsContext.Provider>
    ),
    TabsList: ({ children }: React.PropsWithChildren) => <div>{children}</div>,
    TabsTrigger: ({
      value,
      children,
    }: React.PropsWithChildren<{ value: string }>) => {
      const context = ReactModule.useContext(TabsContext);
      const isActive = context.value === value;
      return (
        <button
          type='button'
          role='tab'
          data-state={isActive ? 'active' : 'inactive'}
          onClick={() => context.onValueChange(value)}
        >
          {children}
        </button>
      );
    },
    TabsContent: ({
      value,
      children,
    }: React.PropsWithChildren<{ value: string }>) => {
      const context = ReactModule.useContext(TabsContext);
      if (context.value !== value) {
        return null;
      }
      return <div>{children}</div>;
    },
  };
});

jest.mock('@/components/ui/Select', () => {
  const ReactModule = jest.requireActual('react') as typeof React;
  const SelectContext = ReactModule.createContext<{
    value: string;
    onValueChange: (value: string) => void;
  }>({
    value: '',
    onValueChange: () => undefined,
  });

  return {
    __esModule: true,
    Select: ({
      value,
      onValueChange,
      children,
    }: React.PropsWithChildren<{
      value: string;
      onValueChange: (value: string) => void;
    }>) => (
      <SelectContext.Provider value={{ value, onValueChange }}>
        <div>{children}</div>
      </SelectContext.Provider>
    ),
    SelectTrigger: ({ children }: React.PropsWithChildren) => (
      <div>{children}</div>
    ),
    SelectValue: ({ placeholder }: { placeholder?: string }) => (
      <span>{placeholder}</span>
    ),
    SelectContent: ({ children }: React.PropsWithChildren) => (
      <div>{children}</div>
    ),
    SelectItem: ({
      value,
      children,
    }: React.PropsWithChildren<{ value: string }>) => {
      const context = ReactModule.useContext(SelectContext);
      return (
        <button
          type='button'
          onClick={() => context.onValueChange(value)}
        >
          {children}
        </button>
      );
    },
  };
});

jest.mock('@/app/admin/components/AdminDateRangeFilter', () => ({
  __esModule: true,
  default: ({ placeholder }: { placeholder: string }) => (
    <div>{placeholder}</div>
  ),
}));

const mockGetAdminOperationUserDetail =
  api.getAdminOperationUserDetail as jest.Mock;
const mockGetAdminOperationUserCredits =
  api.getAdminOperationUserCredits as jest.Mock;
const mockGetAdminOperationUserCreditUsageDetail =
  api.getAdminOperationUserCreditUsageDetail as jest.Mock;

const detailResponse = {
  user_bid: 'user-1',
  mobile: '13812345678',
  email: 'user-1@example.com',
  nickname: 'Nick',
  user_status: 'paid',
  user_role: 'operator',
  user_roles: ['operator', 'creator', 'learner'],
  login_methods: ['phone', 'google'],
  registration_source: 'google',
  language: 'zh-CN',
  learning_courses: [
    {
      shifu_bid: 'course-1',
      course_name: 'Learned Course',
      course_status: 'published',
      completed_lesson_count: 1,
      total_lesson_count: 4,
    },
  ],
  created_courses: [
    {
      shifu_bid: 'course-2',
      course_name: 'Created Course',
      course_status: 'unpublished',
      completed_lesson_count: 0,
      total_lesson_count: 0,
    },
  ],
  total_paid_amount: '88.50',
  available_credits: '35.5',
  subscription_credits: '27.5',
  topup_credits: '8',
  credits_expire_at: '2026-05-01T00:00:00Z',
  has_active_subscription: true,
  last_login_at: '2026-04-15T09:00:00Z',
  last_learning_at: '2026-04-15T10:00:00Z',
  created_at: '2026-04-14T10:00:00Z',
  updated_at: '2026-04-14T11:00:00Z',
};

const creditsResponse = {
  summary: {
    available_credits: '35.5',
    subscription_credits: '27.5',
    topup_credits: '8',
    credits_expire_at: '2026-05-01T00:00:00Z',
    has_active_subscription: true,
  },
  items: [
    {
      ledger_bid: 'ledger-1',
      created_at: '2026-04-18T10:00:00Z',
      entry_type: 'grant',
      source_type: 'reward',
      display_entry_type: 'manual_grant',
      display_source_type: 'reward',
      amount: '5',
      balance_after: '35.5',
      expires_at: '',
      consumable_from: '2026-04-18T10:00:00Z',
      note: 'ops reward',
      note_code: '',
      usage_bid: '',
      course_bid: '',
      course_name: '',
      chapter_title: '',
      lesson_title: '',
      usage_scene: '',
      usage_mode: '',
    },
  ],
  page: 1,
  page_count: 1,
  page_size: 10,
  total: 1,
};

describe('AdminOperationUserDetailPage', () => {
  const mockScrollTo = jest.fn();

  beforeAll(() => {
    Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', {
      configurable: true,
      value: mockScrollIntoView,
    });
    Object.defineProperty(HTMLElement.prototype, 'scrollTo', {
      configurable: true,
      value: mockScrollTo,
    });
  });

  beforeEach(() => {
    currentUserBid = 'user-1';
    mockLanguage = 'en-US';
    mockPush.mockReset();
    mockTrackEvent.mockReset();
    mockRefresh.mockReset();
    mockScrollIntoView.mockReset();
    mockScrollTo.mockReset();
    mockBrowserTimeZone.mockReset();
    mockBrowserTimeZone.mockReturnValue('UTC');
    mockGetAdminOperationUserDetail.mockReset();
    mockGetAdminOperationUserCredits.mockReset();
    mockGetAdminOperationUserCreditUsageDetail.mockReset();
    mockUserState.isInitialized = true;
    mockUserState.isGuest = false;
    mockUserState.userInfo = { is_operator: true };
    window.history.pushState({}, '', '/admin/operations/users/user-1');
    mockGetAdminOperationUserDetail.mockResolvedValue(detailResponse);
    mockGetAdminOperationUserCredits.mockResolvedValue(creditsResponse);
    mockGetAdminOperationUserCreditUsageDetail.mockResolvedValue({
      usage_bid: 'usage-1',
      course_bid: 'course-usage-1',
      course_name: 'Usage Course',
      chapter_title: 'Chapter A',
      lesson_title: 'Lesson B',
      usage_scene: 'learning',
      usage_mode: 'ask',
      total_consumed_credits: '6',
      items: [
        {
          usage_bid: 'usage-1',
          created_at: '2026-04-18T10:00:00Z',
          content: 'Generated answer content',
          consumed_credits: '6',
          usage_units: 120,
          input_tokens: 100,
          output_tokens: 20,
          word_count: 0,
          duration_ms: 0,
          segment_count: 0,
        },
      ],
    });
  });

  test('loads and renders user detail with credits overview and ledger', async () => {
    render(<AdminOperationUserDetailPage />);

    await waitFor(() => {
      expect(mockGetAdminOperationUserDetail).toHaveBeenCalledWith({
        user_bid: 'user-1',
      });
      expect(mockGetAdminOperationUserCredits).toHaveBeenCalledWith({
        user_bid: 'user-1',
        page_index: 1,
        page_size: 10,
        credit_type: '',
        grant_source: '',
        course_query: '',
        usage_scene: '',
        usage_mode: '',
        start_time: '',
        end_time: '',
      });
    });
    expect(mockGetAdminOperationUserCredits).toHaveBeenCalledTimes(1);

    expect(
      await screen.findByRole('heading', {
        level: 1,
        name: 'module.operationsUser.detail.title',
      }),
    ).toBeInTheDocument();
    expect(screen.getAllByText('Nick').length).toBeGreaterThan(0);
    expect(screen.getByText('user-1@example.com')).toBeInTheDocument();
    expect(
      screen.getByText('module.operationsUser.roleLabels.operator'),
    ).toBeInTheDocument();
    expect(
      screen.queryByText('module.operationsUser.table.userId'),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText('module.operationsUser.table.status'),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText('module.operationsUser.table.loginMethods'),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText('module.operationsUser.table.updatedAt'),
    ).not.toBeInTheDocument();
    expect(screen.getByText('¥88.50')).toBeInTheDocument();
    expect(screen.getAllByText('35.5').length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText('27.5')).toBeInTheDocument();
    expect(screen.getByText('8')).toBeInTheDocument();
    expect(screen.getByText('2026-05-01 00:00:00')).toBeInTheDocument();
    expect(
      screen.getByText(
        'module.operationsUser.detail.creditLedgerTypeLabels.manual_grant',
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        'module.operationsUser.detail.creditLedgerSourceLabels.reward',
      ),
    ).toBeInTheDocument();
    expect(screen.getByText('ops reward')).toBeInTheDocument();
    const pageContainer = screen.getByTestId(
      'admin-operation-user-detail-page',
    );
    expect(pageContainer).toHaveClass('h-full');
    expect(pageContainer).toHaveClass('overscroll-none');
    expect(pageContainer).toHaveClass('overflow-hidden');
    expect(pageContainer).not.toHaveClass('overflow-auto');
    expect(
      screen.getByTestId('admin-operation-user-detail-scroll'),
    ).toHaveClass('overflow-y-auto');
    expect(
      screen.getByTestId('admin-operation-user-credit-ledger-scroll'),
    ).toHaveClass('overflow-auto');

    fireEvent.click(
      screen.getByRole('tab', {
        name: 'module.operationsUser.detail.tabs.learningCourses',
      }),
    );

    expect(
      await screen.findByRole('link', { name: 'Learned Course' }),
    ).toHaveAttribute('href', '/admin/operations/course-1');
    expect(screen.getByText('25% (1/4)')).toBeInTheDocument();
    expect(pageContainer).not.toHaveClass('overflow-auto');
  });

  test('shows cancellation audit fields for a cancelled account', async () => {
    mockGetAdminOperationUserDetail.mockResolvedValue({
      ...detailResponse,
      user_status: 'cancelled',
      cancelled_at: '2026-09-08T04:30:00Z',
      cancellation_reason: 'Verified support request',
      cancellation_operator_user_bid: 'operator-1',
      cancellation_operator_mobile: '13900000000',
      cancellation_operator_nickname: 'Support agent',
    });

    render(<AdminOperationUserDetailPage />);

    expect(await screen.findByText('Verified support request')).toBeVisible();
    expect(screen.getByText('13900000000')).toBeVisible();
    expect(screen.getByText('Support agent')).toBeVisible();
    expect(
      screen.getByText('module.operationsUser.detail.cancelledAt'),
    ).toBeVisible();
    expect(screen.getByText('2026-09-08 04:30:00')).toBeVisible();
  });

  test('formats credits without grouping in Chinese locale', async () => {
    mockLanguage = 'zh-CN';
    mockGetAdminOperationUserDetail.mockResolvedValue({
      ...detailResponse,
      available_credits: '10000',
      subscription_credits: '10000',
      topup_credits: '5000',
    });
    mockGetAdminOperationUserCredits.mockResolvedValue({
      ...creditsResponse,
      summary: {
        ...creditsResponse.summary,
        available_credits: '10000',
        subscription_credits: '10000',
        topup_credits: '5000',
      },
      items: [
        {
          ...creditsResponse.items[0],
          amount: '5000',
          balance_after: '10000',
        },
      ],
    });

    render(<AdminOperationUserDetailPage />);

    expect((await screen.findAllByText('10000')).length).toBeGreaterThan(0);
    expect(screen.getAllByText('5000').length).toBeGreaterThan(0);
    expect(screen.queryByText('10,000')).not.toBeInTheDocument();
    expect(screen.queryByText('5,000')).not.toBeInTheDocument();
  });

  test('does not track usage filters before operator access is resolved', () => {
    mockUserState.userInfo = null;
    render(<AdminOperationUserDetailPage />);
    expect(mockGetAdminOperationUserCredits).not.toHaveBeenCalled();
    expect(mockTrackEvent).not.toHaveBeenCalled();
  });

  test('tracks only changed usage filters when searching consume rows, even if tracking rejects', async () => {
    render(<AdminOperationUserDetailPage />);

    await waitFor(() => {
      expect(mockGetAdminOperationUserCredits).toHaveBeenCalledWith({
        user_bid: 'user-1',
        page_index: 1,
        page_size: 10,
        credit_type: '',
        grant_source: '',
        course_query: '',
        usage_scene: '',
        usage_mode: '',
        start_time: '',
        end_time: '',
      });
    });

    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsUser.detail.creditLedgerFilters.typeOptions.consume',
      }),
    );

    fireEvent.change(
      await screen.findByPlaceholderText(
        'module.operationsUser.detail.creditLedgerFilters.coursePlaceholder',
      ),
      { target: { value: 'course-42' } },
    );
    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsUser.detail.creditLedgerFilters.usageSceneOptions.tryout',
      }),
    );
    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsUser.detail.creditLedgerFilters.usageModeOptions.test_ask',
      }),
    );
    expect(mockTrackEvent).not.toHaveBeenCalled();
    mockTrackEvent.mockRejectedValueOnce(new Error('tracking unavailable'));
    fireEvent.click(
      screen.getByRole('button', { name: 'module.order.filters.search' }),
    );

    await waitFor(() => {
      expect(mockGetAdminOperationUserCredits).toHaveBeenLastCalledWith({
        user_bid: 'user-1',
        page_index: 1,
        page_size: 10,
        credit_type: 'consume',
        grant_source: '',
        course_query: 'course-42',
        usage_scene: 'tryout',
        usage_mode: 'test_ask',
        start_time: '',
        end_time: '',
      });
    });
    expect(mockTrackEvent.mock.calls).toEqual([
      [
        'operator_credit_usage_filter_applied',
        { surface: 'user', usage_scene: 'tryout', usage_mode: 'test_ask' },
      ],
    ]);
    fireEvent.change(
      screen.getByPlaceholderText(
        'module.operationsUser.detail.creditLedgerFilters.coursePlaceholder',
      ),
      { target: { value: 'another course' } },
    );
    fireEvent.click(
      screen.getByRole('button', { name: 'module.order.filters.search' }),
    );
    await waitFor(() => {
      expect(mockGetAdminOperationUserCredits).toHaveBeenLastCalledWith(
        expect.objectContaining({ course_query: 'another course' }),
      );
    });
    expect(mockTrackEvent).toHaveBeenCalledTimes(1);
  });

  test('keeps the debug scene and ask mode when applying a user ledger filter', async () => {
    render(<AdminOperationUserDetailPage />);
    const filters = 'module.operationsUser.detail.creditLedgerFilters';
    for (const option of [
      'typeOptions.consume',
      'usageSceneOptions.debug',
      'usageModeOptions.ask',
    ]) {
      fireEvent.click(
        await screen.findByRole('button', { name: `${filters}.${option}` }),
      );
    }
    expect(mockTrackEvent).not.toHaveBeenCalled();
    fireEvent.click(
      screen.getByRole('button', { name: 'module.order.filters.search' }),
    );
    await waitFor(() => {
      expect(mockGetAdminOperationUserCredits).toHaveBeenLastCalledWith(
        expect.objectContaining({ usage_scene: 'debug', usage_mode: 'ask' }),
      );
    });
    expect(mockTrackEvent.mock.calls).toEqual([
      [
        'operator_credit_usage_filter_applied',
        { surface: 'user', usage_scene: 'debug', usage_mode: 'ask' },
      ],
    ]);
  });

  test('refreshes ledger table immediately when credit type changes', async () => {
    render(<AdminOperationUserDetailPage />);

    await screen.findByText(
      'module.operationsUser.detail.creditLedgerTypeLabels.manual_grant',
    );

    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsUser.detail.creditLedgerFilters.typeOptions.consume',
      }),
    );

    await waitFor(() => {
      expect(
        screen.getByText(
          'module.operationsUser.detail.creditLedgerColumns.user',
        ),
      ).toBeInTheDocument();
      expect(mockGetAdminOperationUserCredits).toHaveBeenLastCalledWith({
        user_bid: 'user-1',
        page_index: 1,
        page_size: 10,
        credit_type: 'consume',
        grant_source: '',
        course_query: '',
        usage_scene: '',
        usage_mode: '',
        start_time: '',
        end_time: '',
      });
    });
    expect(
      screen.getByText('module.operationsUser.detail.creditLedgerColumns.user'),
    ).toBeInTheDocument();
    expect(mockTrackEvent).not.toHaveBeenCalled();
  });

  test.each([
    ['debug', 'debug'],
    ['learning', 'learn'],
    ['preview', 'preview'],
    ['tryout', 'tryout'],
    ['publish', 'publish'],
    ['profile', 'profile'],
    ['gateway', 'gateway'],
    ['system', 'system'],
  ])(
    'uses matching entry, source and note labels for %s',
    async (scene, expected) => {
      mockGetAdminOperationUserCredits.mockResolvedValue({
        ...creditsResponse,
        items: [
          {
            ...creditsResponse.items[0],
            entry_type: 'consume',
            source_type: 'usage',
            display_entry_type: `${scene}_consume`,
            display_source_type: scene,
            note: '',
            note_code: `${scene}_consume`,
            amount: '-1',
            usage_scene: scene,
          },
        ],
      });
      render(<AdminOperationUserDetailPage />);
      expect(
        await screen.findByText(
          `module.operationsUser.detail.creditLedgerTypeLabels.${expected}_consume`,
        ),
      ).toBeInTheDocument();
      expect(
        screen.getByText(
          `module.operationsUser.detail.creditLedgerSourceLabels.${expected}`,
        ),
      ).toBeInTheDocument();
      expect(
        screen.getByText(
          `module.operationsUser.detail.creditLedgerNoteLabels.${expected}_consume`,
        ),
      ).toBeInTheDocument();
    },
  );

  test('renders consume context columns and opens course credit usage tab', async () => {
    mockGetAdminOperationUserCredits.mockResolvedValue({
      ...creditsResponse,
      items: [
        {
          ...creditsResponse.items[0],
          ledger_bid: 'ledger-consume-1',
          entry_type: 'consume',
          source_type: 'usage',
          display_entry_type: 'learning_consume',
          display_source_type: 'learning',
          amount: '-6',
          balance_after: '29.5',
          usage_bid: 'usage-1',
          course_bid: 'course-usage-1',
          course_name: 'Usage Course',
          chapter_title: 'Chapter A',
          lesson_title: 'Lesson B',
          usage_scene: 'learning',
          usage_mode: 'ask',
        },
      ],
    });

    render(<AdminOperationUserDetailPage />);

    await screen.findByText('Usage Course');

    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsUser.detail.creditLedgerFilters.typeOptions.consume',
      }),
    );
    fireEvent.click(
      screen.getByRole('button', { name: 'module.order.filters.search' }),
    );

    await waitFor(() => {
      expect(
        screen.getByText(
          'module.operationsUser.detail.creditLedgerColumns.user',
        ),
      ).toBeInTheDocument();
      expect(screen.getByText('13812345678')).toBeInTheDocument();
      expect(screen.getAllByText('Nick').length).toBeGreaterThan(0);
      expect(
        screen.getByText(
          'module.operationsUser.detail.creditLedgerUsageSceneLabels.learn',
        ),
      ).toBeInTheDocument();
      expect(
        screen.getAllByText(
          'module.operationsUser.detail.creditLedgerFilters.usageModeOptions.ask',
        ).length,
      ).toBeGreaterThan(0);
      expect(screen.getByText('Lesson B / Chapter A')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: 'Usage Course' }));

    expect(mockPush).toHaveBeenCalledWith(
      '/admin/operations/course-usage-1?tab=creditUsage',
    );
  });

  test('opens user credit usage content detail', async () => {
    mockGetAdminOperationUserCredits.mockResolvedValue({
      ...creditsResponse,
      items: [
        {
          ...creditsResponse.items[0],
          ledger_bid: 'ledger-consume-detail',
          entry_type: 'consume',
          source_type: 'usage',
          display_entry_type: 'learning_consume',
          display_source_type: 'learning',
          amount: '-6',
          balance_after: '29.5',
          usage_bid: 'usage-1',
          course_bid: 'course-usage-1',
          course_name: 'Usage Course',
          chapter_title: 'Chapter A',
          lesson_title: 'Lesson B',
          usage_scene: 'learning',
          usage_mode: 'ask',
        },
      ],
    });

    render(<AdminOperationUserDetailPage />);

    fireEvent.click(
      await screen.findByRole('button', {
        name: 'module.operationsUser.detail.creditLedgerFilters.typeOptions.consume',
      }),
    );

    await waitFor(() => {
      expect(screen.getByText('Usage Course')).toBeInTheDocument();
    });

    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsUser.detail.creditUsageDetail.actions.openAriaLabel',
      }),
    );

    await waitFor(() => {
      expect(mockGetAdminOperationUserCreditUsageDetail).toHaveBeenCalledWith({
        user_bid: 'user-1',
        usage_bid: 'usage-1',
      });
    });
    expect(
      await screen.findByText('Generated answer content'),
    ).toBeInTheDocument();

    fireEvent.click(
      screen.getByRole('button', { name: 'component.header.close' }),
    );
    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsUser.detail.creditUsageDetail.actions.openAriaLabel',
      }),
    );

    await waitFor(() => {
      expect(mockGetAdminOperationUserCreditUsageDetail).toHaveBeenCalledTimes(
        1,
      );
    });
  });

  test('renders user detail timestamps with field-specific formatting', async () => {
    mockBrowserTimeZone.mockReturnValue('America/Los_Angeles');
    mockGetAdminOperationUserDetail.mockResolvedValue({
      ...detailResponse,
      last_login_at: '2026-04-15T01:30:00Z',
      last_learning_at: '2026-04-15T02:30:00Z',
      created_at: '2026-04-14T01:15:00Z',
      updated_at: '2026-04-14T03:45:00Z',
    });
    mockGetAdminOperationUserCredits.mockResolvedValue({
      ...creditsResponse,
      summary: {
        ...creditsResponse.summary,
        credits_expire_at: '2026-05-01T01:00:00Z',
      },
      items: [
        {
          ...creditsResponse.items[0],
          created_at: '2026-04-18T01:00:00Z',
          expires_at: '2026-05-01T01:00:00Z',
        },
      ],
    });

    render(<AdminOperationUserDetailPage />);

    await screen.findByRole('heading', {
      level: 1,
      name: 'module.operationsUser.detail.title',
    });

    expect(screen.getByText('2026-04-14 18:30:00')).toBeInTheDocument();
    expect(screen.getByText('2026-04-14 19:30:00')).toBeInTheDocument();
    expect(screen.getByText('2026-04-13 18:15:00')).toBeInTheDocument();
    expect(screen.queryByText('2026-04-15 01:30:00')).not.toBeInTheDocument();
    expect(screen.queryByText('2026-04-15 02:30:00')).not.toBeInTheDocument();
    expect(screen.getAllByText('2026-04-30 18:00:00').length).toBeGreaterThan(
      0,
    );
    expect(screen.getAllByText('2026-04-17 18:00:00').length).toBeGreaterThan(
      0,
    );
    expect(screen.queryByText('2026-04-18 01:00:00')).not.toBeInTheDocument();
  });

  test('converts user credit usage detail created_at to the browser timezone', async () => {
    mockBrowserTimeZone.mockReturnValue('America/Los_Angeles');
    mockGetAdminOperationUserCredits.mockResolvedValue({
      ...creditsResponse,
      items: [
        {
          ...creditsResponse.items[0],
          entry_type: 'consume',
          source_type: 'usage',
          display_entry_type: 'preview_consume',
          display_source_type: 'usage',
          amount: '-6',
          created_at: '2026-04-18T01:00:00Z',
          usage_bid: 'usage-1',
          course_bid: 'course-usage-1',
          course_name: 'Usage Course',
          chapter_title: 'Chapter A',
          lesson_title: 'Lesson B',
          usage_scene: 'learning',
          usage_mode: 'ask',
        },
      ],
    });
    mockGetAdminOperationUserCreditUsageDetail.mockResolvedValue({
      usage_bid: 'usage-1',
      course_bid: 'course-usage-1',
      course_name: 'Usage Course',
      chapter_title: 'Chapter A',
      lesson_title: 'Lesson B',
      usage_scene: 'learning',
      usage_mode: 'ask',
      total_consumed_credits: '6',
      items: [
        {
          usage_bid: 'usage-1',
          created_at: '2026-04-18T10:00:00Z',
          content: 'Generated answer content',
          consumed_credits: '6',
          usage_units: 120,
          input_tokens: 100,
          output_tokens: 20,
          word_count: 0,
          duration_ms: 0,
          segment_count: 0,
        },
      ],
    });

    render(<AdminOperationUserDetailPage />);

    fireEvent.click(
      await screen.findByRole('button', {
        name: 'module.operationsUser.detail.creditLedgerFilters.typeOptions.consume',
      }),
    );

    const openDetailButton = await screen.findByRole('button', {
      name: 'module.operationsUser.detail.creditUsageDetail.actions.openAriaLabel',
    });
    fireEvent.click(openDetailButton);

    const dialog = await screen.findByRole('dialog');
    expect(
      await within(dialog).findByText('2026-04-18 03:00:00'),
    ).toBeInTheDocument();
    expect(
      within(dialog).queryByText('2026-04-18 10:00:00'),
    ).not.toBeInTheDocument();
  });

  test('keeps note column empty for system ledger rows without manual note', async () => {
    mockGetAdminOperationUserCredits.mockResolvedValue({
      ...creditsResponse,
      items: [
        {
          ledger_bid: 'ledger-2',
          created_at: '2026-04-19T10:00:00Z',
          entry_type: 'grant',
          source_type: 'subscription',
          display_entry_type: 'subscription_grant',
          display_source_type: 'subscription',
          amount: '10',
          balance_after: '45.5',
          expires_at: '2026-05-01T00:00:00Z',
          consumable_from: '2026-04-19T10:00:00Z',
          note: '',
          note_code: 'subscription_purchase',
        },
      ],
    });

    render(<AdminOperationUserDetailPage />);

    expect(
      await screen.findByText(
        'module.operationsUser.detail.creditLedgerTypeLabels.subscription_grant',
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        'module.operationsUser.detail.creditLedgerSourceLabels.subscription',
      ),
    ).toBeInTheDocument();
    expect(
      screen.queryByText(
        'module.operationsUser.detail.creditLedgerNoteLabels.subscription_purchase',
      ),
    ).not.toBeInTheDocument();
    expect(screen.getAllByText('--').length).toBeGreaterThan(0);
  });

  test('renders user detail with breadcrumb navigation', async () => {
    render(<AdminOperationUserDetailPage />);

    await waitFor(() => {
      expect(mockGetAdminOperationUserDetail).toHaveBeenCalledTimes(1);
    });

    expect(
      screen.getByRole('link', {
        name: 'module.operationsUser.title',
      }),
    ).toHaveAttribute('href', '/admin/operations/users');
    expect(
      screen.getAllByText('module.operationsUser.detail.title').length,
    ).toBeGreaterThan(0);
    const breadcrumb = screen.getByRole('navigation', {
      name: 'component.navigation.breadcrumb',
    });
    expect(
      within(breadcrumb)
        .getByText('module.operationsUser.detail.title')
        .closest('a'),
    ).toBeNull();
  });

  test('does not request detail or credits when the route param cannot be decoded', async () => {
    currentUserBid = '%';

    render(<AdminOperationUserDetailPage />);

    expect(
      await screen.findByText('server.common.paramsError'),
    ).toBeInTheDocument();

    await waitFor(() => {
      expect(mockGetAdminOperationUserDetail).not.toHaveBeenCalled();
      expect(mockGetAdminOperationUserCredits).not.toHaveBeenCalled();
    });
  });

  test('activates the credits tab when the hash is present', async () => {
    const getBoundingClientRectSpy = jest
      .spyOn(HTMLElement.prototype, 'getBoundingClientRect')
      .mockImplementation(function (this: HTMLElement) {
        const top =
          this.getAttribute('data-testid') ===
          'admin-operation-user-detail-scroll'
            ? 120
            : 460;
        return {
          x: 0,
          y: top,
          top,
          right: 0,
          bottom: top,
          left: 0,
          width: 0,
          height: 0,
          toJSON: () => ({}),
        };
      });
    const originalScrollTopDescriptor = Object.getOwnPropertyDescriptor(
      HTMLElement.prototype,
      'scrollTop',
    );
    Object.defineProperty(HTMLElement.prototype, 'scrollTop', {
      configurable: true,
      get() {
        return this.getAttribute('data-testid') ===
          'admin-operation-user-detail-scroll'
          ? 35
          : 0;
      },
    });
    window.location.hash = '#credits';

    try {
      render(<AdminOperationUserDetailPage />);

      await waitFor(() => {
        expect(mockGetAdminOperationUserDetail).toHaveBeenCalledTimes(1);
      });

      expect(
        screen.getByRole('tab', {
          name: 'module.operationsUser.detail.tabs.credits',
        }),
      ).toHaveAttribute('data-state', 'active');
      await waitFor(() => {
        expect(mockScrollTo).toHaveBeenCalledWith({
          top: 375,
          behavior: 'smooth',
        });
      });
      expect(mockScrollIntoView).not.toHaveBeenCalled();
      expect(
        screen.getByTestId('admin-operation-user-detail-tabs'),
      ).not.toHaveAttribute('id');
    } finally {
      getBoundingClientRectSpy.mockRestore();
      if (originalScrollTopDescriptor) {
        Object.defineProperty(
          HTMLElement.prototype,
          'scrollTop',
          originalScrollTopDescriptor,
        );
      } else {
        Reflect.deleteProperty(HTMLElement.prototype, 'scrollTop');
      }
    }
  });

  test('activates the learning courses tab when the learning hash is present', async () => {
    window.location.hash = '#learning-courses';

    render(<AdminOperationUserDetailPage />);

    await waitFor(() => {
      expect(mockGetAdminOperationUserDetail).toHaveBeenCalledTimes(1);
    });

    await waitFor(() => {
      expect(
        screen.getByRole('tab', {
          name: 'module.operationsUser.detail.tabs.learningCourses',
        }),
      ).toHaveAttribute('data-state', 'active');
    });
  });

  test('activates the created courses tab when the created hash is present', async () => {
    window.location.hash = '#created-courses';

    render(<AdminOperationUserDetailPage />);

    await waitFor(() => {
      expect(mockGetAdminOperationUserDetail).toHaveBeenCalledTimes(1);
    });

    await waitFor(() => {
      expect(
        screen.getByRole('tab', {
          name: 'module.operationsUser.detail.tabs.createdCourses',
        }),
      ).toHaveAttribute('data-state', 'active');
    });
  });

  test('jumps to the learning courses tab from the overview card', async () => {
    render(<AdminOperationUserDetailPage />);

    fireEvent.click(
      await screen.findByRole('button', {
        name: 'module.operationsUser.table.learningCourses: 1',
      }),
    );

    expect(
      screen.getByRole('tab', {
        name: 'module.operationsUser.detail.tabs.learningCourses',
      }),
    ).toHaveAttribute('data-state', 'active');
    expect(mockScrollTo).toHaveBeenCalled();
    expect(mockScrollIntoView).not.toHaveBeenCalled();
  });

  test('jumps to the created courses tab from the overview card', async () => {
    render(<AdminOperationUserDetailPage />);

    fireEvent.click(
      await screen.findByRole('button', {
        name: 'module.operationsUser.table.createdCourses: 1',
      }),
    );

    expect(
      screen.getByRole('tab', {
        name: 'module.operationsUser.detail.tabs.createdCourses',
      }),
    ).toHaveAttribute('data-state', 'active');
    expect(mockScrollTo).toHaveBeenCalled();
    expect(mockScrollIntoView).not.toHaveBeenCalled();
  });

  test('resets the detail tab hash when switching to another user', async () => {
    const originalReplaceState = window.history.replaceState.bind(
      window.history,
    );
    const replaceStateSpy = jest
      .spyOn(window.history, 'replaceState')
      .mockImplementation((data, unused, url) => {
        originalReplaceState(data, unused, url);
        if (typeof url === 'string') {
          window.location.hash = new URL(url, 'http://localhost').hash;
        }
      });
    try {
      const { rerender } = render(<AdminOperationUserDetailPage />);

      await waitFor(() => {
        expect(mockGetAdminOperationUserDetail).toHaveBeenCalledWith({
          user_bid: 'user-1',
        });
      });

      fireEvent.click(
        await screen.findByRole('button', {
          name: 'module.operationsUser.table.learningCourses: 1',
        }),
      );
      await waitFor(() => {
        expect(replaceStateSpy).toHaveBeenCalled();
        expect(String(replaceStateSpy.mock.calls.at(-1)?.[2] ?? '')).toContain(
          '#learning-courses',
        );
      });

      currentUserBid = 'user-2';
      window.location.hash = '#learning-courses';
      mockGetAdminOperationUserDetail.mockResolvedValue({
        ...detailResponse,
        user_bid: 'user-2',
        email: 'user-2@example.com',
      });
      rerender(<AdminOperationUserDetailPage />);

      await waitFor(() => {
        expect(mockGetAdminOperationUserDetail).toHaveBeenCalledWith({
          user_bid: 'user-2',
        });
      });

      await waitFor(() => {
        expect(String(replaceStateSpy.mock.calls.at(-1)?.[2] ?? '')).toContain(
          '#credits',
        );
        expect(
          screen.getByRole('tab', {
            name: 'module.operationsUser.detail.tabs.credits',
          }),
        ).toHaveAttribute('data-state', 'active');
      });
    } finally {
      replaceStateSpy.mockRestore();
    }
  });

  test('uses course summary counts when they differ from preview list length', async () => {
    mockGetAdminOperationUserDetail.mockResolvedValueOnce({
      ...detailResponse,
      learning_course_count: 12,
      created_course_count: 8,
    });

    render(<AdminOperationUserDetailPage />);

    expect(
      await screen.findByRole('button', {
        name: 'module.operationsUser.table.learningCourses: 12',
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', {
        name: 'module.operationsUser.table.createdCourses: 8',
      }),
    ).toBeInTheDocument();
  });

  test('uses course status translations for unknown course states', async () => {
    mockGetAdminOperationUserDetail.mockResolvedValueOnce({
      ...detailResponse,
      created_courses: [
        {
          shifu_bid: 'course-unknown',
          course_name: 'Unknown State Course',
          course_status: '',
          completed_lesson_count: 0,
          total_lesson_count: 0,
        },
      ],
    });

    render(<AdminOperationUserDetailPage />);

    fireEvent.click(
      await screen.findByRole('tab', {
        name: 'module.operationsUser.detail.tabs.createdCourses',
      }),
    );

    expect(
      await screen.findByText('module.operationsCourse.statusLabels.unknown'),
    ).toBeInTheDocument();
  });

  test('uses default user name when nickname is empty', async () => {
    mockGetAdminOperationUserDetail.mockResolvedValueOnce({
      ...detailResponse,
      nickname: '',
      email: 'empty-nick@example.com',
      user_role: 'learner',
      user_roles: ['learner'],
      login_methods: ['email'],
      registration_source: 'email',
      learning_courses: [],
      created_courses: [],
      available_credits: '',
      subscription_credits: '',
      topup_credits: '',
      credits_expire_at: '',
      has_active_subscription: false,
    });
    mockGetAdminOperationUserCredits.mockResolvedValueOnce({
      summary: {
        available_credits: '',
        subscription_credits: '',
        topup_credits: '',
        credits_expire_at: '',
        has_active_subscription: false,
      },
      items: [],
      page: 1,
      page_count: 0,
      page_size: 10,
      total: 0,
    });

    render(<AdminOperationUserDetailPage />);

    expect(
      await screen.findAllByText('module.user.defaultUserName'),
    ).toHaveLength(1);
  });

  test('shows only the first ten courses until expanded', async () => {
    mockGetAdminOperationUserDetail.mockResolvedValueOnce({
      ...detailResponse,
      user_role: 'learner',
      user_roles: ['learner'],
      login_methods: ['email'],
      registration_source: 'email',
      learning_courses: Array.from({ length: 11 }, (_, index) => ({
        shifu_bid: `course-${index + 1}`,
        course_name: `Learning Course ${index + 1}`,
        course_status: 'published',
        completed_lesson_count: index,
        total_lesson_count: 12,
      })),
      created_courses: [],
    });

    render(<AdminOperationUserDetailPage />);

    fireEvent.click(
      await screen.findByRole('tab', {
        name: 'module.operationsUser.detail.tabs.learningCourses',
      }),
    );

    expect(
      await screen.findByRole('link', { name: 'Learning Course 10' }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('link', { name: 'Learning Course 11' }),
    ).not.toBeInTheDocument();

    fireEvent.click(
      screen.getByRole('button', {
        name: 'common.core.expand module.operationsUser.detail.learningCourses',
      }),
    );

    expect(
      await screen.findByRole('link', { name: 'Learning Course 11' }),
    ).toBeInTheDocument();
  });
});
