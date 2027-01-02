import React from 'react';
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import api from '@/api';
import { useEnvStore } from '@/store/env-store';
import UserCreditGrantDialog from './UserCreditGrantDialog';
import { formatOperatorUtcDateTime } from './date-time';

const mockToast = jest.fn();
const mockTranslationValues = jest.fn();
const mockTrackEvent = jest.fn();
jest.mock('@/hooks/use-tracking', () => ({
  useTracking: () => ({ trackEvent: mockTrackEvent }),
}));
const mockGetAdminOperationUserGrantBootstrap =
  api.getAdminOperationUserGrantBootstrap as jest.Mock;
const mockGrantAdminOperationUserCredits =
  api.grantAdminOperationUserCredits as jest.Mock;
const mockGrantAdminOperationUserPackage =
  api.grantAdminOperationUserPackage as jest.Mock;
const translationCache = new Map<string, { t: (key: string) => string }>();
let mockLanguage = 'en-US';
const baseTranslation = (namespace?: string | string[]) => {
  const ns = Array.isArray(namespace) ? namespace[0] : namespace;
  const cacheKey = ns || 'translation';
  if (!translationCache.has(cacheKey)) {
    translationCache.set(cacheKey, {
      t: (key: string, values?: Record<string, unknown>) => {
        mockTranslationValues(key, values);
        return ns && ns !== 'translation' ? `${ns}.${key}` : key;
      },
    });
  }
  return translationCache.get(cacheKey)!;
};

jest.mock('@/api', () => ({
  __esModule: true,
  default: {
    getAdminOperationUserGrantBootstrap: jest.fn(),
    grantAdminOperationUserCredits: jest.fn(),
    grantAdminOperationUserPackage: jest.fn(),
  },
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

jest.mock('@/hooks/use-toast', () => ({
  useToast: () => ({
    toast: mockToast,
  }),
}));

jest.mock('uuid', () => ({
  v4: () => 'test-request-id',
}));

jest.mock('@/components/ui/Dialog', () => ({
  __esModule: true,
  Dialog: ({ open, children }: React.PropsWithChildren<{ open: boolean }>) =>
    open ? <div>{children}</div> : null,
  DialogContent: ({ children }: React.PropsWithChildren) => (
    <div>{children}</div>
  ),
  DialogHeader: ({ children }: React.PropsWithChildren) => (
    <div>{children}</div>
  ),
  DialogTitle: ({ children }: React.PropsWithChildren) => <div>{children}</div>,
  DialogDescription: ({ children }: React.PropsWithChildren) => (
    <div>{children}</div>
  ),
  DialogFooter: ({ children }: React.PropsWithChildren) => (
    <div>{children}</div>
  ),
}));

jest.mock('@/components/ui/AlertDialog', () => ({
  __esModule: true,
  AlertDialog: ({
    open,
    children,
  }: React.PropsWithChildren<{ open: boolean }>) =>
    open ? <div>{children}</div> : null,
  AlertDialogContent: ({ children }: React.PropsWithChildren) => (
    <div>{children}</div>
  ),
  AlertDialogHeader: ({ children }: React.PropsWithChildren) => (
    <div>{children}</div>
  ),
  AlertDialogTitle: ({ children }: React.PropsWithChildren) => (
    <div>{children}</div>
  ),
  AlertDialogDescription: ({ children }: React.PropsWithChildren) => (
    <div>{children}</div>
  ),
  AlertDialogFooter: ({ children }: React.PropsWithChildren) => (
    <div>{children}</div>
  ),
  AlertDialogCancel: ({
    children,
    onClick,
  }: React.PropsWithChildren<{ onClick?: () => void }>) => (
    <button
      type='button'
      onClick={onClick}
    >
      {children}
    </button>
  ),
  AlertDialogAction: ({
    children,
    onClick,
  }: React.PropsWithChildren<{
    onClick?: (event: React.MouseEvent<HTMLButtonElement>) => void;
  }>) => (
    <button
      type='button'
      onClick={onClick}
    >
      {children}
    </button>
  ),
}));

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
      disabled,
      children,
    }: React.PropsWithChildren<{ value: string; disabled?: boolean }>) => {
      const context = ReactModule.useContext(SelectContext);
      return (
        <button
          type='button'
          disabled={disabled}
          onClick={() => {
            if (!disabled) {
              context.onValueChange(value);
            }
          }}
        >
          {children}
        </button>
      );
    },
  };
});

jest.mock('@/components/ui/RadioGroup', () => {
  const ReactModule = jest.requireActual('react') as typeof React;
  const RadioGroupContext = ReactModule.createContext<{
    value: string;
    onValueChange: (value: string) => void;
  }>({
    value: '',
    onValueChange: () => undefined,
  });

  return {
    __esModule: true,
    RadioGroup: ({
      value,
      onValueChange,
      children,
    }: React.PropsWithChildren<{
      value: string;
      onValueChange: (value: string) => void;
    }>) => (
      <RadioGroupContext.Provider value={{ value, onValueChange }}>
        <div>{children}</div>
      </RadioGroupContext.Provider>
    ),
    RadioGroupItem: ({ value, id }: { value: string; id?: string }) => {
      const context = ReactModule.useContext(RadioGroupContext);
      return (
        <button
          id={id}
          type='button'
          aria-pressed={context.value === value}
          onClick={() => context.onValueChange(value)}
        />
      );
    },
  };
});

const baseUser = {
  user_bid: 'user-1',
  mobile: '13812345678',
  email: 'user-1@example.com',
  nickname: 'Nick',
  user_status: 'paid',
  user_role: 'creator',
  user_roles: ['creator'],
  login_methods: ['email'],
  registration_source: 'email',
  language: 'zh-CN',
  learning_courses: [],
  learning_course_count: 0,
  created_courses: [],
  created_course_count: 0,
  total_paid_amount: '0',
  available_credits: '12',
  subscription_credits: '12',
  topup_credits: '0',
  credits_expire_at: '2026-05-01T00:00:00Z',
  has_active_subscription: true,
  last_login_at: '',
  last_learning_at: '',
  created_at: '2026-04-14T10:00:00Z',
  updated_at: '2026-04-14T11:00:00Z',
};

describe('UserCreditGrantDialog', () => {
  beforeEach(() => {
    mockToast.mockReset();
    mockTranslationValues.mockReset();
    mockTrackEvent.mockReset();
    mockGetAdminOperationUserGrantBootstrap.mockReset();
    mockGrantAdminOperationUserCredits.mockReset();
    mockGrantAdminOperationUserPackage.mockReset();
    mockLanguage = 'en-US';
    mockGetAdminOperationUserGrantBootstrap.mockImplementation(
      () => new Promise(() => undefined),
    );
    mockGrantAdminOperationUserCredits.mockResolvedValue({
      user_bid: 'user-1',
      amount: '10',
      grant_type: 'manual_credit',
      grant_source: 'reward',
      validity_value: 15,
      validity_unit: 'day',
      expires_at: '2026-04-22T00:00:00Z',
      wallet_bucket_bid: 'bucket-1',
      ledger_bid: 'ledger-1',
      summary: {
        available_credits: '22',
        subscription_credits: '22',
        topup_credits: '0',
        credits_expire_at: '2026-04-22T00:00:00Z',
        has_active_subscription: true,
      },
    });
    mockGrantAdminOperationUserPackage.mockResolvedValue({
      user_bid: 'user-1',
      effective_mode: 'immediate',
      product_bid: 'bill-product-plan-monthly',
      subscription_bid: 'subscription-1',
      bill_order_bid: 'bill-order-1',
      current_period_start_at: '2026-04-21T00:00:00Z',
      current_period_end_at: '2026-05-20T23:59:59Z',
      notification_status: 'template_pending',
      summary: {
        available_credits: '17',
        subscription_credits: '17',
        topup_credits: '0',
        credits_expire_at: '2026-05-20T23:59:59Z',
        has_active_subscription: true,
      },
    });
  });

  test.each(['', '-1', '1.005', '10000000000'])(
    'rejects invalid credit amount %s before confirmation',
    async amount => {
      useEnvStore.setState({ billingCreditPrecision: 2 });
      render(
        <UserCreditGrantDialog
          open
          user={baseUser}
          onOpenChange={jest.fn()}
          onGranted={jest.fn()}
        />,
      );

      fireEvent.change(
        screen.getByPlaceholderText(
          'module.operationsUser.grantDialog.placeholders.amount',
        ),
        {
          target: { value: amount },
        },
      );
      fireEvent.click(
        screen.getByRole('button', {
          name: 'module.operationsUser.grantDialog.confirmButton',
        }),
      );

      expect(
        await screen.findByText(
          'module.operationsUser.grantDialog.validation.amountRequired',
        ),
      ).toBeInTheDocument();
      expect(mockGrantAdminOperationUserCredits).not.toHaveBeenCalled();
      expect(mockTrackEvent).not.toHaveBeenCalled();
    },
  );

  test('formats current available credits without grouping in Chinese locale', () => {
    mockLanguage = 'zh-CN';

    render(
      <UserCreditGrantDialog
        open
        user={{ ...baseUser, available_credits: '10000' }}
        onOpenChange={jest.fn()}
        onGranted={jest.fn()}
      />,
    );

    expect(screen.getByText('10000')).toBeInTheDocument();
    expect(screen.queryByText('10,000')).not.toBeInTheDocument();
  });

  test.each([2, 4, null])('confirms grant (precision %s)', async precision => {
    const amount = precision === 2 ? '10' : '10.005';
    useEnvStore.setState({ billingCreditPrecision: precision });
    const handleGranted = jest.fn();
    const handleOpenChange = jest.fn();

    render(
      <UserCreditGrantDialog
        open
        user={baseUser}
        onOpenChange={handleOpenChange}
        onGranted={handleGranted}
      />,
    );

    fireEvent.change(
      screen.getByPlaceholderText(
        'module.operationsUser.grantDialog.placeholders.amount',
      ),
      {
        target: { value: amount },
      },
    );
    fireEvent.change(
      screen.getByLabelText(
        'module.operationsUser.grantDialog.customValidity.valueLabel',
      ),
      { target: { value: '15' } },
    );
    fireEvent.change(
      screen.getByPlaceholderText(
        'module.operationsUser.grantDialog.placeholders.note',
      ),
      {
        target: { value: 'ops note' },
      },
    );

    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsUser.grantDialog.confirmButton',
      }),
    );

    expect(
      await screen.findByText('module.operationsUser.grantDialog.confirmTitle'),
    ).toBeInTheDocument();

    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsUser.grantDialog.submitButton',
      }),
    );

    await waitFor(() => {
      expect(mockGrantAdminOperationUserCredits).toHaveBeenCalledWith({
        user_bid: 'user-1',
        request_id: 'testrequestid',
        amount,
        grant_source: 'reward',
        validity_value: 15,
        validity_unit: 'day',
        note: 'ops note',
      });
    });

    expect(handleGranted).toHaveBeenCalledWith(
      expect.objectContaining({
        ledger_bid: 'ledger-1',
      }),
    );
    expect(mockTranslationValues).toHaveBeenCalledWith(
      'grantDialog.customValidity.actualExpiry',
      {
        date: formatOperatorUtcDateTime(
          (await mockGrantAdminOperationUserCredits.mock.results[0].value)
            .expires_at,
        ),
      },
    );
    expect(handleOpenChange).toHaveBeenCalledWith(false);
    expect(mockToast).toHaveBeenCalledWith({
      title: 'module.operationsUser.grantDialog.submitSuccess',
      description:
        'module.operationsUser.grantDialog.customValidity.actualExpiry',
    });
  });

  test('grants immediately without timing controls when the server has no active plan', async () => {
    const handleGranted = jest.fn();
    const handleOpenChange = jest.fn();
    mockGetAdminOperationUserGrantBootstrap.mockResolvedValueOnce({
      plans: [
        {
          product_bid: 'bill-product-plan-monthly',
          product_code: 'creator-plan-monthly',
          product_type: 'plan',
          display_name: 'Growth',
          description:
            'module.billing.catalog.plans.creatorMonthly.description',
          billing_interval: 'month',
          billing_interval_count: 1,
          currency: 'CNY',
          price_amount: 990,
          credit_amount: 5,
          auto_renew_enabled: true,
          highlights: [],
        },
        {
          product_bid: 'bill-product-plan-yearly',
          product_code: 'creator-plan-yearly',
          product_type: 'plan',
          display_name: 'Growth',
          description: 'module.billing.catalog.plans.creatorYearly.description',
          billing_interval: 'year',
          billing_interval_count: 1,
          currency: 'CNY',
          price_amount: 9900,
          credit_amount: 60,
          auto_renew_enabled: true,
          highlights: [],
        },
      ],
      package_deferred_start_at: null,
      current_subscription_product_display_name_i18n_key: '',
      notification_status: 'template_pending',
    });

    render(
      <UserCreditGrantDialog
        open
        user={baseUser}
        onOpenChange={handleOpenChange}
        onGranted={handleGranted}
      />,
    );

    await waitFor(() => {
      expect(mockGetAdminOperationUserGrantBootstrap).toHaveBeenCalledWith({
        user_bid: 'user-1',
      });
    });

    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsUser.grantDialog.modeOptions.package',
      }),
    );
    expect(
      await screen.findByRole('button', {
        name: 'Growth module.billing.admin.providerPrices.billingLabel.yearly',
      }),
    ).toBeInTheDocument();
    confirmGrant();
    expect(
      screen.getByText(
        'module.operationsUser.grantDialog.validation.productRequired',
      ),
    ).toBeInTheDocument();
    expect(mockGrantAdminOperationUserPackage).not.toHaveBeenCalled();
    expect(mockTrackEvent).not.toHaveBeenCalled();

    fireEvent.click(
      await screen.findByRole('button', {
        name: 'Growth module.billing.admin.providerPrices.billingLabel.monthly',
      }),
    );
    expect(screen.queryByRole('button', { name: afterCurrent })).toBeNull();
    expect(screen.queryByRole('button', { name: immediate })).toBeNull();
    fireEvent.change(
      screen.getByPlaceholderText(
        'module.operationsUser.grantDialog.placeholders.note',
      ),
      {
        target: { value: 'package note' },
      },
    );

    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsUser.grantDialog.confirmButton',
      }),
    );

    expect(
      await screen.findByText(
        'module.operationsUser.grantDialog.packageConfirmTitle',
      ),
    ).toBeInTheDocument();

    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsUser.grantDialog.submitButton',
      }),
    );

    await waitFor(() => {
      expect(mockGrantAdminOperationUserPackage).toHaveBeenCalledWith({
        user_bid: 'user-1',
        request_id: 'testrequestid',
        product_bid: 'bill-product-plan-monthly',
        expected_deferred_start_at: null,
        note: 'package note',
      });
    });

    expect(handleGranted).toHaveBeenCalledWith(
      expect.objectContaining({
        bill_order_bid: 'bill-order-1',
      }),
    );
    expect(handleOpenChange).toHaveBeenCalledWith(false);
    expect(mockToast).toHaveBeenCalledWith({
      title: 'module.operationsUser.grantDialog.submitSuccess',
      description:
        'module.operationsUser.grantDialog.packageFields.actualPeriod',
    });
    expect(mockTrackEvent.mock.calls).toEqual([
      [
        'operator_package_grant_result',
        { timing: 'immediate', has_active_plan: false, result: 'success' },
      ],
    ]);
  });

  const afterCurrent =
    'module.operationsUser.grantDialog.packageFields.afterCurrent';
  const immediate = 'module.operationsUser.grantDialog.packageFields.immediate';
  const deferredStart = '2027-02-01T15:59:59Z';
  const packageBootstrap = {
    package_deferred_start_at: deferredStart,
    plans: [
      {
        product_bid: 'bill-product-plan-monthly',
        display_name: 'Growth',
        billing_interval: 'month',
        billing_interval_count: 1,
        credit_amount: 100,
      },
    ],
    current_subscription_product_display_name_i18n_key: 'current-plan',
  };
  const selectPackage = async () => {
    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsUser.grantDialog.modeOptions.package',
      }),
    );
    fireEvent.click(
      await screen.findByRole('button', {
        name: 'Growth module.billing.admin.providerPrices.billingLabel.monthly',
      }),
    );
  };
  const openPackage = async () => {
    mockGetAdminOperationUserGrantBootstrap.mockResolvedValueOnce(
      packageBootstrap,
    );
    const onGranted = jest.fn();
    const { rerender } = render(
      <UserCreditGrantDialog
        open
        user={baseUser}
        onOpenChange={jest.fn()}
        onGranted={onGranted}
      />,
    );
    await selectPackage();
    return { onGranted, rerender };
  };

  test.each(['immediate', 'after_current'])(
    'submits the relevant preview for %s when a plan is waiting',
    async timing => {
      const runningEnd = '2027-01-02T15:59:59Z';
      mockGetAdminOperationUserGrantBootstrap.mockResolvedValueOnce({
        ...packageBootstrap,
        package_running_period_end_at: runningEnd,
      });
      render(
        <UserCreditGrantDialog
          open
          user={baseUser}
          onOpenChange={jest.fn()}
          onGranted={jest.fn()}
        />,
      );
      await selectPackage();
      if (timing === 'immediate') {
        fireEvent.click(screen.getByRole('button', { name: immediate }));
      }
      confirmGrant();
      submitGrant();
      await waitFor(() =>
        expect(mockGrantAdminOperationUserPackage).toHaveBeenCalledTimes(1),
      );
      const request = mockGrantAdminOperationUserPackage.mock.calls[0][0];
      expect(request.expected_deferred_start_at).toBe(deferredStart);
      if (timing === 'immediate') {
        expect(request.expected_running_period_end_at).toBe(runningEnd);
      } else {
        expect(request).not.toHaveProperty('expected_running_period_end_at');
      }
      expect(mockTrackEvent.mock.calls).toEqual([
        [
          'operator_package_grant_result',
          { timing, has_active_plan: true, result: 'success' },
        ],
      ]);
    },
  );

  test('requires an explicit immediate choice for an active plan that cannot be preordered', async () => {
    mockGetAdminOperationUserGrantBootstrap.mockResolvedValueOnce({
      ...packageBootstrap,
      package_grant_restriction: 'immediate_only',
    });
    render(
      <UserCreditGrantDialog
        open
        user={baseUser}
        onOpenChange={jest.fn()}
        onGranted={jest.fn()}
      />,
    );
    await selectPackage();
    expect(screen.getByRole('button', { name: afterCurrent })).toBeDisabled();
    const startNow = screen.getByRole('button', { name: immediate });
    expect(startNow).toHaveAttribute('aria-pressed', 'false');
    expect(screen.getByRole('alert')).toHaveTextContent(
      'module.operationsUser.grantDialog.packageFields.immediateOnly',
    );
    expect(
      screen.getByRole('button', {
        name: 'module.operationsUser.grantDialog.confirmButton',
      }),
    ).toBeDisabled();
    expect(mockTrackEvent).not.toHaveBeenCalled();
    fireEvent.click(startNow);
    confirmGrant();
    submitGrant();
    await waitFor(() =>
      expect(mockGrantAdminOperationUserPackage).toHaveBeenCalledWith(
        expect.objectContaining({
          effective_mode: 'immediate',
          expected_deferred_start_at: deferredStart,
        }),
      ),
    );
    expect(mockTrackEvent.mock.calls).toEqual([
      [
        'operator_package_grant_result',
        { timing: 'immediate', has_active_plan: true, result: 'success' },
      ],
    ]);
  });

  test.each([
    // One month from the grant ends on 2026-02-08, before the running period.
    ['keeps', '2027-02-01T15:59:59Z', '2027-02-01T15:59:59Z'],
    // The running period ends first, so the new plan sets the end.
    ['outlasts', '2026-01-20T15:59:59Z', '2026-02-08T15:59:59Z'],
    // An older server sends no running period: the plan's own end is shown.
    ['has no', undefined, '2026-02-08T15:59:59Z'],
  ])(
    'a plan granted immediately %s the running period end in its expiry preview',
    async (_name, runningPeriodEnd, expectedExpiry) => {
      jest.useFakeTimers().setSystemTime(new Date('2026-01-10T12:00:00Z'));
      try {
        mockGetAdminOperationUserGrantBootstrap.mockResolvedValueOnce({
          ...packageBootstrap,
          package_running_period_end_at: runningPeriodEnd,
        });
        render(
          <UserCreditGrantDialog
            open
            user={baseUser}
            onOpenChange={jest.fn()}
            onGranted={jest.fn()}
          />,
        );
        await act(async () => {});
        await selectPackage();
        fireEvent.click(screen.getByRole('button', { name: immediate }));
        confirmGrant();

        expect(
          screen.getAllByText(formatOperatorUtcDateTime(expectedExpiry)).length,
        ).toBeGreaterThan(0);
        for (const other of ['2027-02-01T15:59:59Z', '2026-02-08T15:59:59Z']) {
          if (other !== expectedExpiry) {
            expect(
              screen.queryByText(formatOperatorUtcDateTime(other)),
            ).not.toBeInTheDocument();
          }
        }
      } finally {
        jest.useRealTimers();
      }
    },
  );

  test.each([
    [
      'provider_managed',
      'server.billing.adminPlanGrantProviderManagedConflict',
    ],
    ['renewal_pending', 'server.billing.manualPlanGrantRenewalConflict'],
  ] as const)(
    'blocks a package grant before confirmation for %s',
    async (restriction, message) => {
      mockGetAdminOperationUserGrantBootstrap.mockResolvedValueOnce({
        ...packageBootstrap,
        ...(restriction === 'renewal_pending'
          ? {
              package_deferred_start_at: null,
              package_running_period_end_at: null,
            }
          : {}),
        package_grant_restriction: restriction,
      });
      render(
        <UserCreditGrantDialog
          open
          user={baseUser}
          onOpenChange={jest.fn()}
          onGranted={jest.fn()}
        />,
      );
      await selectPackage();
      expect(screen.getByRole('alert')).toHaveTextContent(message);
      expect(
        screen.getByRole('button', {
          name: 'module.operationsUser.grantDialog.confirmButton',
        }),
      ).toBeDisabled();
      expect(screen.queryByRole('button', { name: immediate })).toBeNull();
      expect(mockGrantAdminOperationUserPackage).not.toHaveBeenCalled();
      expect(mockTrackEvent).not.toHaveBeenCalled();
    },
  );

  test('defaults to one free preorder, confirms its period, and tracks once on settlement', async () => {
    let finish!: (value: unknown) => void;
    mockGrantAdminOperationUserPackage.mockImplementationOnce(
      () =>
        new Promise(resolve => {
          finish = resolve;
        }),
    );
    const { onGranted } = await openPackage();
    expect(screen.getByRole('button', { name: afterCurrent })).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    fireEvent.change(
      screen.getByPlaceholderText(
        'module.operationsUser.grantDialog.placeholders.note',
      ),
      { target: { value: 'private note' } },
    );
    confirmGrant();
    expect(
      screen.getAllByText(
        'module.operationsUser.grantDialog.packageFields.deferredHint',
      ),
    ).toHaveLength(2);
    expect(
      screen.getAllByText(formatOperatorUtcDateTime(deferredStart)),
    ).toHaveLength(2);
    expect(mockTranslationValues).not.toHaveBeenCalledWith(
      'module.billing.package.validity.monthly',
      expect.anything(),
    );
    expect(
      screen.getAllByText(formatOperatorUtcDateTime('2027-03-03T15:59:59Z')),
    ).toHaveLength(2);
    expect(mockTrackEvent).not.toHaveBeenCalled();
    submitGrant();
    submitGrant();
    expect(mockGrantAdminOperationUserPackage).toHaveBeenCalledTimes(1);
    expect(mockGrantAdminOperationUserPackage).toHaveBeenCalledWith({
      user_bid: 'user-1',
      request_id: 'testrequestid',
      product_bid: 'bill-product-plan-monthly',
      expected_deferred_start_at: deferredStart,
      effective_mode: 'after_current',
      note: 'private note',
    });
    expect(mockTrackEvent).not.toHaveBeenCalled();
    await act(async () =>
      finish({
        effective_mode: 'after_current',
        current_period_start_at: deferredStart,
        current_period_end_at: '2027-03-03T15:59:59Z',
      }),
    );
    expect(onGranted).toHaveBeenCalledTimes(1);
    expect(mockToast).toHaveBeenCalledWith({
      title: 'module.operationsUser.grantDialog.packageFields.preorderTitle',
      description:
        'module.operationsUser.grantDialog.packageFields.actualPeriod',
    });
    expect(mockTranslationValues).toHaveBeenCalledWith(
      'grantDialog.packageFields.actualPeriod',
      {
        start: formatOperatorUtcDateTime(deferredStart),
        end: formatOperatorUtcDateTime('2027-03-03T15:59:59Z'),
      },
    );
    expect(mockTrackEvent.mock.calls).toEqual([
      [
        'operator_package_grant_result',
        { timing: 'after_current', has_active_plan: true, result: 'success' },
      ],
    ]);
    expect(JSON.stringify(mockTrackEvent.mock.calls)).not.toMatch(
      /private note|user-1|testrequestid|bill-product|2027|current-plan|Growth/,
    );
  });

  test('warns before immediate replacement and preserves the choice on retry even when analytics fails', async () => {
    mockGrantAdminOperationUserPackage.mockRejectedValueOnce(
      Object.assign(new Error('plan conflict'), { code: 7120 }),
    );
    mockTrackEvent
      .mockImplementationOnce(() => {
        throw new Error('tracking failed');
      })
      .mockRejectedValueOnce(new Error('tracking failed'));
    const { onGranted } = await openPackage();
    fireEvent.click(screen.getByRole('button', { name: immediate }));
    confirmGrant();
    expect(
      screen.getAllByText(
        'module.operationsUser.grantDialog.packageFields.immediateHint',
      ),
    ).toHaveLength(2);
    expect(
      screen.queryByText(
        'module.operationsUser.grantDialog.packageFields.deferredHint',
      ),
    ).toBeNull();
    submitGrant();
    expect(await screen.findByText('plan conflict')).toBeInTheDocument();
    expect(onGranted).not.toHaveBeenCalled();
    expect(screen.getByRole('button', { name: afterCurrent })).toBeEnabled();
    expect(
      screen.getByPlaceholderText(
        'module.operationsUser.grantDialog.placeholders.note',
      ),
    ).toBeEnabled();
    confirmGrant();
    submitGrant();
    await waitFor(() => expect(onGranted).toHaveBeenCalledTimes(1));
    expect(
      mockGrantAdminOperationUserPackage.mock.calls.map(([payload]) => [
        payload.request_id,
        payload.effective_mode,
        payload.expected_deferred_start_at,
      ]),
    ).toEqual([
      ['testrequestid', 'immediate', deferredStart],
      ['testrequestid', 'immediate', deferredStart],
    ]);
    expect(mockTrackEvent.mock.calls).toEqual(
      ['error', 'success'].map(result => [
        'operator_package_grant_result',
        { timing: 'immediate', has_active_plan: true, result },
      ]),
    );
    expect(JSON.stringify(mockTrackEvent.mock.calls)).not.toContain(
      'plan conflict',
    );
  });

  test.each([
    new TypeError('response lost'),
    Object.assign(new Error('gateway timeout'), { code: 504, status: 504 }),
  ])(
    'freezes a package grant and retries the identical request after %s',
    async error => {
      mockGrantAdminOperationUserPackage.mockRejectedValueOnce(error);
      const { onGranted } = await openPackage();
      const note = screen.getByPlaceholderText(
        'module.operationsUser.grantDialog.placeholders.note',
      );
      fireEvent.change(note, { target: { value: 'original note' } });
      fireEvent.click(screen.getByRole('button', { name: immediate }));
      confirmGrant();
      submitGrant();
      expect(await screen.findByRole('alert')).toHaveTextContent(
        'module.operationsUser.grantDialog.packageFields.retryUnconfirmed',
      );
      expect(onGranted).not.toHaveBeenCalled();
      expect(note).toBeDisabled();
      for (const name of [
        afterCurrent,
        immediate,
        'Growth module.billing.admin.providerPrices.billingLabel.monthly',
        'module.operationsUser.grantDialog.modeOptions.credits',
      ]) {
        expect(screen.getByRole('button', { name })).toBeDisabled();
      }
      expect(
        screen.getByRole('button', { name: 'common.core.cancel' }),
      ).toBeEnabled();
      fireEvent.click(
        screen.getByRole('button', { name: 'common.core.retry' }),
      );
      expect(screen.getAllByText('original note')).toHaveLength(2);
      submitGrant();
      await waitFor(() => expect(onGranted).toHaveBeenCalledTimes(1));
      const request = {
        user_bid: 'user-1',
        request_id: 'testrequestid',
        product_bid: 'bill-product-plan-monthly',
        expected_deferred_start_at: deferredStart,
        effective_mode: 'immediate',
        note: 'original note',
      };
      expect(mockGrantAdminOperationUserPackage.mock.calls).toEqual([
        [request],
        [request],
      ]);
      expect(mockTrackEvent.mock.calls).toEqual(
        ['error', 'success'].map(result => [
          'operator_package_grant_result',
          { timing: 'immediate', has_active_plan: true, result },
        ]),
      );
    },
  );

  test('reopens with fresh timing if a plan became active after the no-plan preview', async () => {
    mockGetAdminOperationUserGrantBootstrap
      .mockResolvedValueOnce({
        ...packageBootstrap,
        package_deferred_start_at: null,
        current_subscription_product_display_name_i18n_key: '',
      })
      .mockResolvedValueOnce(packageBootstrap);
    mockGrantAdminOperationUserPackage.mockRejectedValueOnce(
      Object.assign(new Error('Plan changed. Reopen the dialog.'), {
        code: 7129,
      }),
    );
    const onGranted = jest.fn();
    const dialog = (open: boolean) => (
      <UserCreditGrantDialog
        open={open}
        user={baseUser}
        onOpenChange={jest.fn()}
        onGranted={onGranted}
      />
    );
    const { rerender } = render(dialog(true));
    await selectPackage();
    confirmGrant();
    submitGrant();
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Plan changed. Reopen the dialog.',
    );
    expect(
      screen.getByRole('button', {
        name: 'module.operationsUser.grantDialog.confirmButton',
      }),
    ).toBeDisabled();
    expect(onGranted).not.toHaveBeenCalled();
    expect(mockGrantAdminOperationUserPackage).toHaveBeenCalledTimes(1);
    expect(mockGrantAdminOperationUserPackage.mock.calls[0][0]).toHaveProperty(
      'expected_deferred_start_at',
      null,
    );
    expect(mockTrackEvent.mock.calls).toEqual([
      [
        'operator_package_grant_result',
        { timing: 'immediate', has_active_plan: false, result: 'error' },
      ],
    ]);

    rerender(dialog(false));
    rerender(dialog(true));
    await selectPackage();
    expect(screen.getByRole('button', { name: afterCurrent })).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    confirmGrant();
    submitGrant();
    await waitFor(() => expect(onGranted).toHaveBeenCalledTimes(1));
    expect(mockGrantAdminOperationUserPackage).toHaveBeenLastCalledWith(
      expect.objectContaining({
        expected_deferred_start_at: deferredStart,
        effective_mode: 'after_current',
      }),
    );
    expect(mockTrackEvent).toHaveBeenCalledTimes(2);
    expect(mockTrackEvent).toHaveBeenLastCalledWith(
      'operator_package_grant_result',
      { timing: 'after_current', has_active_plan: true, result: 'success' },
    );
  });

  test('omits missing period dates on a preorder response', async () => {
    mockGrantAdminOperationUserPackage.mockResolvedValueOnce({
      effective_mode: 'after_current',
      current_period_start_at: null,
      current_period_end_at: null,
    });
    const { onGranted } = await openPackage();
    confirmGrant();
    submitGrant();
    await waitFor(() => expect(onGranted).toHaveBeenCalledTimes(1));
    expect(mockToast).toHaveBeenCalledWith({
      title: 'module.operationsUser.grantDialog.packageFields.preorderTitle',
    });
    expect(mockTrackEvent.mock.calls).toEqual([
      [
        'operator_package_grant_result',
        { timing: 'after_current', has_active_plan: true, result: 'success' },
      ],
    ]);
  });

  test('does not carry immediate replacement to a different account or track abandoned selections', async () => {
    const { rerender } = await openPackage();
    fireEvent.click(screen.getByRole('button', { name: immediate }));
    mockGetAdminOperationUserGrantBootstrap.mockResolvedValueOnce(
      packageBootstrap,
    );
    rerender(
      <UserCreditGrantDialog
        open
        user={{ ...baseUser, user_bid: 'user-2' }}
        onOpenChange={jest.fn()}
        onGranted={jest.fn()}
      />,
    );
    await selectPackage();
    expect(screen.getByRole('button', { name: afterCurrent })).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    expect(mockTrackEvent).not.toHaveBeenCalled();
  });

  test('blocks submission if a legacy bootstrap cannot preview timing', async () => {
    mockGetAdminOperationUserGrantBootstrap.mockResolvedValueOnce({
      plans: packageBootstrap.plans,
    });
    render(
      <UserCreditGrantDialog
        open
        user={baseUser}
        onOpenChange={jest.fn()}
        onGranted={jest.fn()}
      />,
    );
    await selectPackage();
    confirmGrant();
    expect(
      screen.getByText(
        'module.operationsUser.grantDialog.packageFields.timingUnavailable',
      ),
    ).toBeInTheDocument();
    expect(
      screen.queryByText(
        'module.operationsUser.grantDialog.packageConfirmTitle',
      ),
    ).toBeNull();
    expect(mockGrantAdminOperationUserPackage).not.toHaveBeenCalled();
    expect(mockTrackEvent).not.toHaveBeenCalled();
  });

  test('submits a referral reward grant with preview summary', async () => {
    const handleGranted = jest.fn();
    const handleOpenChange = jest.fn();
    mockGetAdminOperationUserGrantBootstrap.mockResolvedValueOnce({
      plans: [],
      current_subscription_product_display_name_i18n_key: '',
      notification_status: 'template_pending',
      server_time: '2026-04-21T00:00:00Z',
      referral_reward_summary: {
        available_credits: '1000',
        expires_at: '2026-05-21T00:00:00Z',
        wallet_bucket_bid: 'bucket-referral',
        grant_count: 2,
      },
    });
    mockGrantAdminOperationUserCredits.mockResolvedValueOnce({
      user_bid: 'user-1',
      amount: '1200',
      grant_type: 'referral_reward',
      grant_source: 'reward',
      validity_value: null,
      validity_unit: null,
      expires_at: '2026-06-21T00:00:00Z',
      wallet_bucket_bid: 'bucket-referral',
      ledger_bid: 'ledger-referral',
      summary: {
        available_credits: '2200',
        subscription_credits: '2200',
        topup_credits: '0',
        credits_expire_at: '2026-06-21T00:00:00Z',
        has_active_subscription: true,
      },
    });

    render(
      <UserCreditGrantDialog
        open
        user={baseUser}
        onOpenChange={handleOpenChange}
        onGranted={handleGranted}
      />,
    );

    await waitFor(() => {
      expect(mockGetAdminOperationUserGrantBootstrap).toHaveBeenCalledWith({
        user_bid: 'user-1',
      });
    });

    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsUser.grantDialog.modeOptions.referralReward',
      }),
    );
    expect(
      screen.getByText(
        'module.operationsUser.grantDialog.referralReward.currentExpireAt',
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        'module.operationsUser.grantDialog.referralReward.grantCount',
      ),
    ).toBeInTheDocument();
    expect(screen.getByText('2')).toBeInTheDocument();
    expect(screen.getByDisplayValue('1000')).toBeInTheDocument();

    const referralRewardAmountInput = screen.getByPlaceholderText(
      'module.operationsUser.grantDialog.placeholders.referralRewardAmount',
    );
    fireEvent.change(referralRewardAmountInput, {
      target: { value: '1,200' },
    });
    expect(referralRewardAmountInput).toHaveValue('1200');
    fireEvent.change(referralRewardAmountInput, {
      target: { value: '1200.50' },
    });
    expect(referralRewardAmountInput).toHaveValue('1200');
    fireEvent.change(referralRewardAmountInput, {
      target: { value: String(Number.MAX_SAFE_INTEGER + 1) },
    });
    expect(referralRewardAmountInput).toHaveValue(
      String(Number.MAX_SAFE_INTEGER + 1),
    );
    fireEvent.change(
      screen.getByPlaceholderText(
        'module.operationsUser.grantDialog.placeholders.note',
      ),
      {
        target: { value: 'referral note' },
      },
    );

    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsUser.grantDialog.confirmButton',
      }),
    );
    expect(
      screen.getByText(
        'module.operationsUser.grantDialog.validation.referralRewardAmountRequired',
      ),
    ).toBeInTheDocument();

    fireEvent.change(referralRewardAmountInput, {
      target: { value: '1200' },
    });
    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsUser.grantDialog.confirmButton',
      }),
    );

    expect(
      await screen.findByText(
        'module.operationsUser.grantDialog.referralRewardConfirmTitle',
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        'module.operationsUser.grantDialog.confirmSummary.referralEstimatedCredits',
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        'module.operationsUser.grantDialog.confirmSummary.referralGrantCount',
      ),
    ).toBeInTheDocument();

    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsUser.grantDialog.submitButton',
      }),
    );

    await waitFor(() => {
      expect(mockGrantAdminOperationUserCredits).toHaveBeenCalledWith({
        user_bid: 'user-1',
        request_id: 'testrequestid',
        amount: '1200',
        grant_type: 'referral_reward',
        grant_source: 'reward',
        note: 'referral note',
      });
    });

    expect(handleGranted).toHaveBeenCalledWith(
      expect.objectContaining({
        ledger_bid: 'ledger-referral',
        grant_type: 'referral_reward',
      }),
    );
    expect(handleOpenChange).toHaveBeenCalledWith(false);
    expect(mockTrackEvent).not.toHaveBeenCalled();
  });

  test('prefetches package bootstrap on open and shows a loading placeholder without disabling the package field', async () => {
    mockGetAdminOperationUserGrantBootstrap.mockImplementation(
      () => new Promise(() => undefined),
    );

    render(
      <UserCreditGrantDialog
        open
        user={baseUser}
        onOpenChange={jest.fn()}
        onGranted={jest.fn()}
      />,
    );

    await waitFor(() => {
      expect(mockGetAdminOperationUserGrantBootstrap).toHaveBeenCalledWith({
        user_bid: 'user-1',
      });
    });

    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsUser.grantDialog.modeOptions.package',
      }),
    );

    expect(
      screen.getAllByText(
        'module.operationsUser.grantDialog.placeholders.productLoading',
      ).length,
    ).toBeGreaterThan(0);
    expect(
      screen.queryByText(
        'module.operationsUser.grantDialog.packageFields.packageName',
      ),
    ).not.toBeInTheDocument();
  });

  test('does not auto-retry bootstrap after a failure until the dialog is reopened', async () => {
    mockGetAdminOperationUserGrantBootstrap.mockRejectedValueOnce(
      new Error('bootstrap failed'),
    );

    const { rerender } = render(
      <UserCreditGrantDialog
        open
        user={baseUser}
        onOpenChange={jest.fn()}
        onGranted={jest.fn()}
      />,
    );

    await waitFor(() => {
      expect(mockGetAdminOperationUserGrantBootstrap).toHaveBeenCalledTimes(1);
    });
    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsUser.grantDialog.modeOptions.package',
      }),
    );
    await waitFor(() => {
      expect(
        screen.getByText(
          'module.operationsUser.grantDialog.placeholders.product',
        ),
      ).toBeInTheDocument();
    });

    await act(async () => {
      await Promise.resolve();
    });
    expect(mockGetAdminOperationUserGrantBootstrap).toHaveBeenCalledTimes(1);

    mockGetAdminOperationUserGrantBootstrap.mockResolvedValueOnce({
      plans: [],
      current_subscription_product_display_name_i18n_key: '',
      notification_status: 'template_pending',
    });

    rerender(
      <UserCreditGrantDialog
        open={false}
        user={baseUser}
        onOpenChange={jest.fn()}
        onGranted={jest.fn()}
      />,
    );
    rerender(
      <UserCreditGrantDialog
        open
        user={baseUser}
        onOpenChange={jest.fn()}
        onGranted={jest.fn()}
      />,
    );

    await waitFor(() => {
      expect(mockGetAdminOperationUserGrantBootstrap).toHaveBeenCalledTimes(2);
    });
  });

  test('requires custom validity even without a subscription and accepts six months', async () => {
    render(
      <UserCreditGrantDialog
        open
        user={{ ...baseUser, has_active_subscription: false }}
        onOpenChange={jest.fn()}
        onGranted={jest.fn()}
      />,
    );
    expect(
      screen.queryByText(
        'module.operationsUser.grantDialog.validityOptions.alignSubscription',
      ),
    ).not.toBeInTheDocument();
    fireEvent.change(
      screen.getByPlaceholderText(
        'module.operationsUser.grantDialog.placeholders.amount',
      ),
      { target: { value: '8' } },
    );
    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsUser.grantDialog.confirmButton',
      }),
    );
    expect(
      screen.getByText(
        'module.operationsUser.grantDialog.customValidity.invalid',
      ),
    ).toBeInTheDocument();
    expect(mockTrackEvent).not.toHaveBeenCalled();
    fireEvent.change(
      screen.getByLabelText(
        'module.operationsUser.grantDialog.customValidity.valueLabel',
      ),
      { target: { value: '6' } },
    );
    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsUser.grantDialog.customValidity.units.month',
      }),
    );
    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsUser.grantDialog.confirmButton',
      }),
    );
    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsUser.grantDialog.submitButton',
      }),
    );
    await waitFor(() =>
      expect(mockGrantAdminOperationUserCredits).toHaveBeenCalledWith(
        expect.objectContaining({
          validity_value: 6,
          validity_unit: 'month',
        }),
      ),
    );
    expect(mockTrackEvent.mock.calls).toEqual([
      [
        'operator_credit_grant_attempt',
        { surface: 'operator_user_management', unit: 'month' },
      ],
      [
        'operator_credit_grant_result',
        {
          surface: 'operator_user_management',
          unit: 'month',
          outcome: 'success',
        },
      ],
    ]);
  });

  test('closes the confirm dialog and shows submit errors in the main dialog', async () => {
    mockGrantAdminOperationUserCredits.mockRejectedValueOnce(
      new Error('grant failed'),
    );

    render(
      <UserCreditGrantDialog
        open
        user={baseUser}
        onOpenChange={jest.fn()}
        onGranted={jest.fn()}
      />,
    );

    fireEvent.change(
      screen.getByPlaceholderText(
        'module.operationsUser.grantDialog.placeholders.amount',
      ),
      {
        target: { value: '10' },
      },
    );

    fireEvent.change(
      screen.getByLabelText(
        'module.operationsUser.grantDialog.customValidity.valueLabel',
      ),
      { target: { value: '15' } },
    );
    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsUser.grantDialog.confirmButton',
      }),
    );

    expect(
      await screen.findByText('module.operationsUser.grantDialog.confirmTitle'),
    ).toBeInTheDocument();

    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsUser.grantDialog.submitButton',
      }),
    );

    await waitFor(() => {
      expect(mockGrantAdminOperationUserCredits).toHaveBeenCalledWith(
        expect.objectContaining({
          request_id: 'testrequestid',
        }),
      );
    });

    await waitFor(() => {
      expect(
        screen.queryByText('module.operationsUser.grantDialog.confirmTitle'),
      ).not.toBeInTheDocument();
    });
    expect(screen.getByText('grant failed')).toBeInTheDocument();
  });

  const fillCustomGrant = (value = '15') => {
    fireEvent.change(
      screen.getByPlaceholderText(
        'module.operationsUser.grantDialog.placeholders.amount',
      ),
      { target: { value: '10' } },
    );
    fireEvent.change(
      screen.getByLabelText(
        'module.operationsUser.grantDialog.customValidity.valueLabel',
      ),
      { target: { value } },
    );
  };
  const confirmGrant = () =>
    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsUser.grantDialog.confirmButton',
      }),
    );
  const submitGrant = () =>
    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsUser.grantDialog.submitButton',
      }),
    );

  test.each(['0', '-1', '1.5', '1e2', '999999999999'])(
    'rejects invalid or unrepresentable duration %s without tracking',
    value => {
      render(
        <UserCreditGrantDialog
          open
          user={baseUser}
          onOpenChange={jest.fn()}
          onGranted={jest.fn()}
        />,
      );
      fillCustomGrant(value);
      confirmGrant();
      expect(
        screen.getByText(
          'module.operationsUser.grantDialog.customValidity.invalid',
        ),
      ).toBeInTheDocument();
      expect(mockGrantAdminOperationUserCredits).not.toHaveBeenCalled();
      expect(mockTrackEvent).not.toHaveBeenCalled();
    },
  );

  test('recomputes the UTC expiry when opening confirmation, not when opening the form', async () => {
    jest.useFakeTimers().setSystemTime(new Date('2026-01-31T12:00:00Z'));
    try {
      render(
        <UserCreditGrantDialog
          open
          user={baseUser}
          onOpenChange={jest.fn()}
          onGranted={jest.fn()}
        />,
      );
      await act(async () => {});
      fillCustomGrant('1');
      fireEvent.click(
        screen.getByRole('button', {
          name: 'module.operationsUser.grantDialog.customValidity.units.month',
        }),
      );
      jest.setSystemTime(new Date('2026-02-01T12:00:00Z'));
      confirmGrant();
      expect(
        screen.getByText(formatOperatorUtcDateTime('2026-03-01T12:00:00Z')),
      ).toBeInTheDocument();
      expect(
        screen.queryByText(formatOperatorUtcDateTime('2026-02-28T12:00:00Z')),
      ).not.toBeInTheDocument();
      expect(mockTrackEvent).not.toHaveBeenCalled();
    } finally {
      jest.useRealTimers();
    }
  });

  test.each(['throw', 'reject'])(
    'tracking %s does not affect successful grants',
    async failure => {
      mockTrackEvent.mockImplementation(() => {
        if (failure === 'throw') throw new Error('tracking unavailable');
        return Promise.reject(new Error('tracking unavailable'));
      });
      const onGranted = jest.fn();
      render(
        <UserCreditGrantDialog
          open
          user={baseUser}
          onOpenChange={jest.fn()}
          onGranted={onGranted}
        />,
      );
      fillCustomGrant();
      confirmGrant();
      submitGrant();
      await waitFor(() => expect(onGranted).toHaveBeenCalledTimes(1));
      expect(mockGrantAdminOperationUserCredits).toHaveBeenCalledTimes(1);
    },
  );

  test('retries a failed request with the same ID and counts request outcomes only', async () => {
    mockGrantAdminOperationUserCredits.mockRejectedValueOnce(
      new Error('temporary failure'),
    );
    render(
      <UserCreditGrantDialog
        open
        user={baseUser}
        onOpenChange={jest.fn()}
        onGranted={jest.fn()}
      />,
    );
    fillCustomGrant();
    confirmGrant();
    submitGrant();
    await screen.findByText('temporary failure');
    confirmGrant();
    submitGrant();
    await waitFor(() => expect(mockTrackEvent).toHaveBeenCalledTimes(4));
    expect(
      mockGrantAdminOperationUserCredits.mock.calls[0][0].request_id,
    ).toEqual(mockGrantAdminOperationUserCredits.mock.calls[1][0].request_id);
    expect(mockTrackEvent.mock.calls).toEqual([
      [
        'operator_credit_grant_attempt',
        { surface: 'operator_user_management', unit: 'day' },
      ],
      [
        'operator_credit_grant_result',
        { surface: 'operator_user_management', unit: 'day', outcome: 'failed' },
      ],
      [
        'operator_credit_grant_attempt',
        { surface: 'operator_user_management', unit: 'day' },
      ],
      [
        'operator_credit_grant_result',
        {
          surface: 'operator_user_management',
          unit: 'day',
          outcome: 'success',
        },
      ],
    ]);
  });

  test('deduplicates clicks while the grant request is pending', async () => {
    let resolveRequest!: (value: unknown) => void;
    mockGrantAdminOperationUserCredits.mockImplementationOnce(
      () =>
        new Promise(resolve => {
          resolveRequest = resolve;
        }),
    );
    render(
      <UserCreditGrantDialog
        open
        user={baseUser}
        onOpenChange={jest.fn()}
        onGranted={jest.fn()}
      />,
    );
    fillCustomGrant();
    confirmGrant();
    submitGrant();
    submitGrant();
    expect(mockGrantAdminOperationUserCredits).toHaveBeenCalledTimes(1);
    expect(mockTrackEvent).toHaveBeenCalledTimes(1);
    await act(async () =>
      resolveRequest({ expires_at: '2026-02-15T00:00:00Z' }),
    );
    expect(mockTrackEvent).toHaveBeenCalledTimes(2);
  });
});
