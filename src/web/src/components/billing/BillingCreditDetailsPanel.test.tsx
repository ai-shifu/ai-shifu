import React from 'react';
import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {
  useBillingOverview,
  useBillingWalletBuckets,
} from '@/hooks/use-billing-data';
import { BillingCreditDetailsPanel } from './BillingCreditDetailsPanel';

const mockCancelBillingSubscription = jest.fn();
const mockResumeBillingSubscription = jest.fn();
const mockTrackEvent = jest.fn();
const mockRefreshOverview = jest.fn();

jest.mock('@/api', () => ({
  __esModule: true,
  default: {
    cancelBillingSubscription: (...args: unknown[]) =>
      mockCancelBillingSubscription(...args),
    resumeBillingSubscription: (...args: unknown[]) =>
      mockResumeBillingSubscription(...args),
  },
}));

jest.mock('@/hooks/use-tracking', () => ({
  useTracking: () => ({ trackEvent: mockTrackEvent }),
}));

jest.mock('@/hooks/use-toast', () => ({
  toast: jest.fn(),
}));

jest.mock('@/components/ui/AlertDialog', () => ({
  AlertDialog: ({
    children,
    open,
  }: {
    children: React.ReactNode;
    open: boolean;
  }) => (open ? <div>{children}</div> : null),
  AlertDialogAction: (props: React.ButtonHTMLAttributes<HTMLButtonElement>) => (
    <button {...props} />
  ),
  AlertDialogCancel: (props: React.ButtonHTMLAttributes<HTMLButtonElement>) => (
    <button {...props} />
  ),
  AlertDialogContent: ({ children }: { children: React.ReactNode }) => (
    <div>{children}</div>
  ),
  AlertDialogDescription: ({ children }: { children: React.ReactNode }) => (
    <p>{children}</p>
  ),
  AlertDialogFooter: ({ children }: { children: React.ReactNode }) => (
    <div>{children}</div>
  ),
  AlertDialogHeader: ({ children }: { children: React.ReactNode }) => (
    <div>{children}</div>
  ),
  AlertDialogTitle: ({ children }: { children: React.ReactNode }) => (
    <h2>{children}</h2>
  ),
}));

let mockResolvedLanguage = 'zh-CN';

jest.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string) =>
      key === 'module.billing.details.emptyValidityLabel' ? '--' : key,
    i18n: {
      language: mockResolvedLanguage,
    },
  }),
}));

jest.mock('@/lib/browser-timezone', () => ({
  __esModule: true,
  getBrowserTimeZone: () => 'Asia/Shanghai',
}));

jest.mock('@/hooks/use-billing-data', () => ({
  __esModule: true,
  useBillingOverview: jest.fn(),
  useBillingWalletBuckets: jest.fn(),
}));

const mockUseBillingOverview = useBillingOverview as jest.Mock;
const mockUseBillingWalletBuckets = useBillingWalletBuckets as jest.Mock;

function expectCreditRows(
  category: 'subscription' | 'gift',
  expected: [string, string][],
) {
  const labels = screen.getAllByText(
    `module.billing.ledger.category.${category}`,
  );
  expect(labels).toHaveLength(expected.length);
  expected.forEach(([balance, expiry], index) => {
    const row = within(labels[index].parentElement as HTMLElement);
    expect(row.getByText(balance)).toBeInTheDocument();
    expect(row.getByText(expiry)).toBeInTheDocument();
  });
}

describe('BillingCreditDetailsPanel', () => {
  beforeEach(() => {
    jest.useFakeTimers().setSystemTime(new Date('2026-04-15T00:00:00Z'));
    mockUseBillingOverview.mockReset();
    mockUseBillingWalletBuckets.mockReset();
    mockCancelBillingSubscription.mockReset();
    mockResumeBillingSubscription.mockReset();
    mockTrackEvent.mockReset();
    mockRefreshOverview.mockReset();
    mockRefreshOverview.mockImplementation(
      async (updater: (current: unknown) => unknown) => updater(undefined),
    );
    mockResolvedLanguage = 'zh-CN';

    mockUseBillingOverview.mockReturnValue({
      data: {
        creator_bid: 'creator-1',
        wallet: {
          available_credits: 1110.7,
          reserved_credits: 0,
          lifetime_granted_credits: 2000,
          lifetime_consumed_credits: 890,
        },
        subscription: {
          subscription_bid: 'sub-1',
          product_bid: 'product-plan-paid',
          product_code: 'creator-plan-pro',
          product_name_key: 'module.billing.globalPricing.plans.business.name',
          status: 'active',
          billing_provider: 'stripe',
          current_period_start_at: '2026-04-01T00:00:00',
          current_period_end_at: '2026-10-12T23:59:00',
          grace_period_end_at: null,
          cancel_at_period_end: false,
          next_product_bid: null,
          last_renewed_at: null,
          last_failed_at: null,
        },
        billing_alerts: [],
        trial_offer: {
          enabled: true,
          status: 'ineligible',
          product_bid: 'bill-product-plan-trial',
          product_code: 'creator-plan-trial',
          display_name: 'module.billing.package.free.title',
          description: 'module.billing.package.free.description',
          currency: 'CNY',
          price_amount: 0,
          credit_amount: 100,
          valid_days: 15,
          highlights: [
            'module.billing.package.features.free.publish',
            'module.billing.package.features.free.preview',
          ],
          starts_on_first_grant: true,
          granted_at: null,
          expires_at: null,
        },
      },
      error: undefined,
      isLoading: false,
      mutate: mockRefreshOverview,
    });
    mockUseBillingWalletBuckets.mockReturnValue({
      data: {
        items: [
          {
            wallet_bucket_bid: 'bucket-sub-1',
            category: 'subscription',
            source_type: 'manual',
            source_bid: 'manual-1',
            available_credits: 10,
            effective_from: '2026-04-01T00:00:00',
            effective_to: '2026-08-12T23:59:00',
            priority: 20,
            status: 'active',
          },
          {
            wallet_bucket_bid: 'bucket-sub-2',
            category: 'subscription',
            source_type: 'subscription',
            source_bid: 'sub-1',
            available_credits: 90,
            effective_from: '2026-04-01T00:00:00',
            effective_to: '2026-10-12T23:59:00',
            priority: 20,
            status: 'active',
          },
          {
            wallet_bucket_bid: 'bucket-topup',
            category: 'topup',
            source_type: 'topup',
            source_bid: 'topup-1',
            available_credits: 1000,
            effective_from: '2026-04-01T00:00:00',
            effective_to: '2026-10-20T23:59:00',
            priority: 30,
            status: 'active',
          },
        ],
      },
      error: undefined,
      isLoading: false,
    });
  });

  test('shows Stripe renewal controls only for the global billing experience', () => {
    const { rerender } = render(<BillingCreditDetailsPanel />);

    expect(
      screen.queryByTestId('billing-subscription-management'),
    ).not.toBeInTheDocument();

    rerender(<BillingCreditDetailsPanel showSubscriptionManagement />);

    expect(
      screen.getByTestId('billing-subscription-management'),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', {
        name: 'module.billing.details.subscription.cancelAction',
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByText('module.billing.globalPricing.plans.business.name'),
    ).toBeInTheDocument();
  });

  test('hides renewal controls when the subscription period end is unavailable', () => {
    const currentOverview = mockUseBillingOverview();
    mockUseBillingOverview.mockReturnValue({
      ...currentOverview,
      data: {
        ...currentOverview.data,
        subscription: {
          ...currentOverview.data.subscription,
          current_period_end_at: null,
        },
      },
    });

    render(<BillingCreditDetailsPanel showSubscriptionManagement />);

    expect(
      screen.queryByTestId('billing-subscription-management'),
    ).not.toBeInTheDocument();
  });

  test('offers resume for a paused Stripe subscription', () => {
    const currentOverview = mockUseBillingOverview();
    mockUseBillingOverview.mockReturnValue({
      ...currentOverview,
      data: {
        ...currentOverview.data,
        subscription: {
          ...currentOverview.data.subscription,
          status: 'paused',
          cancel_at_period_end: false,
        },
      },
    });

    render(<BillingCreditDetailsPanel showSubscriptionManagement />);

    expect(
      screen.getByText('module.billing.details.subscription.paused'),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', {
        name: 'module.billing.details.subscription.resumeAction',
      }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('button', {
        name: 'module.billing.details.subscription.cancelAction',
      }),
    ).not.toBeInTheDocument();
  });

  test('confirms cancellation and records attempt and result analytics', async () => {
    const user = userEvent.setup({ advanceTimers: jest.advanceTimersByTime });
    const refreshedSubscription = {
      ...mockUseBillingOverview.mock.results[0]?.value?.data?.subscription,
      subscription_bid: 'sub-1',
      product_bid: 'product-plan-paid',
      product_code: 'creator-plan-pro',
      status: 'cancel_scheduled',
      billing_provider: 'stripe',
      current_period_start_at: '2026-04-01T00:00:00',
      current_period_end_at: '2026-10-12T23:59:00',
      grace_period_end_at: null,
      cancel_at_period_end: true,
      next_product_bid: null,
      last_renewed_at: null,
      last_failed_at: null,
    };
    mockCancelBillingSubscription.mockResolvedValue(refreshedSubscription);

    render(<BillingCreditDetailsPanel showSubscriptionManagement />);
    await user.click(
      screen.getByRole('button', {
        name: 'module.billing.details.subscription.cancelAction',
      }),
    );
    await user.click(
      screen.getByRole('button', {
        name: 'module.billing.details.subscription.cancelConfirmAction',
      }),
    );

    await waitFor(() => {
      expect(mockCancelBillingSubscription).toHaveBeenCalledWith({
        subscription_bid: 'sub-1',
      });
    });
    expect(mockRefreshOverview).toHaveBeenCalledWith(
      expect.any(Function),
      true,
    );
    expect(mockTrackEvent).toHaveBeenNthCalledWith(
      1,
      'creator_subscription_renewal_attempt',
      {
        action: 'cancel',
        source_surface: 'credit_details',
        payment_provider: 'stripe',
        subscription_bid: 'sub-1',
      },
    );
    expect(mockTrackEvent).toHaveBeenNthCalledWith(
      2,
      'creator_subscription_renewal_result',
      expect.objectContaining({ action: 'cancel', outcome: 'success' }),
    );
  });

  test('offers resume for a cancel-scheduled Stripe subscription', async () => {
    const user = userEvent.setup({ advanceTimers: jest.advanceTimersByTime });
    const currentOverview = mockUseBillingOverview();
    mockUseBillingOverview.mockReturnValue({
      ...currentOverview,
      data: {
        ...currentOverview.data,
        credit_balances: [
          {
            category: 'topup',
            amount: 1110.7,
            effective_to: null,
            status: 'available',
          },
        ],
        subscription: {
          ...currentOverview.data.subscription,
          status: 'cancel_scheduled',
          cancel_at_period_end: true,
        },
      },
    });
    mockResumeBillingSubscription.mockResolvedValue({
      ...currentOverview.data.subscription,
      status: 'active',
      cancel_at_period_end: false,
    });

    render(<BillingCreditDetailsPanel showSubscriptionManagement />);
    await user.click(
      screen.getByRole('button', {
        name: 'module.billing.details.subscription.resumeAction',
      }),
    );
    await user.click(
      screen.getByRole('button', {
        name: 'module.billing.details.subscription.resumeConfirmAction',
      }),
    );

    await waitFor(() => {
      expect(mockResumeBillingSubscription).toHaveBeenCalledWith({
        subscription_bid: 'sub-1',
      });
    });
    expect(mockRefreshOverview).toHaveBeenCalledWith(
      expect.any(Function),
      true,
    );
    expect(mockTrackEvent).toHaveBeenNthCalledWith(
      3,
      'creator_subscription_renewal_result',
      expect.objectContaining({ action: 'resume', outcome: 'success' }),
    );
  });

  test('keeps cancellation working when analytics is unavailable', async () => {
    const user = userEvent.setup({ advanceTimers: jest.advanceTimersByTime });
    mockTrackEvent.mockImplementation(() => {
      throw new Error('analytics unavailable');
    });
    mockCancelBillingSubscription.mockResolvedValue({
      ...mockUseBillingOverview().data.subscription,
      status: 'cancel_scheduled',
      cancel_at_period_end: true,
    });

    render(<BillingCreditDetailsPanel showSubscriptionManagement />);
    await user.click(
      screen.getByRole('button', {
        name: 'module.billing.details.subscription.cancelAction',
      }),
    );
    await user.click(
      screen.getByRole('button', {
        name: 'module.billing.details.subscription.cancelConfirmAction',
      }),
    );

    await waitFor(() => {
      expect(mockCancelBillingSubscription).toHaveBeenCalledTimes(1);
    });
  });

  test('records a bounded failed result when cancellation fails', async () => {
    const user = userEvent.setup({ advanceTimers: jest.advanceTimersByTime });
    mockCancelBillingSubscription.mockRejectedValue(
      new Error('provider response must not be tracked'),
    );

    render(<BillingCreditDetailsPanel showSubscriptionManagement />);
    await user.click(
      screen.getByRole('button', {
        name: 'module.billing.details.subscription.cancelAction',
      }),
    );
    await user.click(
      screen.getByRole('button', {
        name: 'module.billing.details.subscription.cancelConfirmAction',
      }),
    );

    await waitFor(() => {
      expect(mockTrackEvent).toHaveBeenNthCalledWith(
        2,
        'creator_subscription_renewal_result',
        {
          action: 'cancel',
          source_surface: 'credit_details',
          payment_provider: 'stripe',
          subscription_bid: 'sub-1',
          outcome: 'failed',
        },
      );
    });
    expect(JSON.stringify(mockTrackEvent.mock.calls)).not.toContain(
      'provider response must not be tracked',
    );
  });

  afterEach(() => {
    jest.useRealTimers();
  });

  test('uses a single overview for available gifts and frozen packs, even if legacy data is cached', () => {
    const overview = mockUseBillingOverview().data;
    const data = {
      ...overview,
      wallet: { ...overview.wallet, available_credits: 0.25 },
      subscription: { ...overview.subscription, status: 'expired' },
      credit_balances: [
        {
          category: 'gift',
          amount: 0.25,
          effective_to: '2026-04-20T14:07:33Z',
          status: 'available',
        },
        {
          category: 'topup',
          amount: 42.75,
          effective_to: null,
          status: 'frozen',
        },
      ],
    };
    mockUseBillingOverview.mockReturnValue({ data });
    const { rerender } = render(<BillingCreditDetailsPanel />);
    expect(screen.getAllByText('0.25')).toHaveLength(2);
    expect(
      screen.getByText('module.billing.ledger.category.gift'),
    ).toBeInTheDocument();
    expect(screen.getByText('2026-04-20 22:07')).toBeInTheDocument();
    expect(screen.getByText('42.75')).toBeInTheDocument();
    expectCreditRows('subscription', [
      ['0.00', 'module.billing.sidebar.expired'],
    ]);
    expect(
      screen.getByText('module.billing.details.frozenPack'),
    ).toBeInTheDocument();
    expect(
      screen.getByText('module.billing.details.topupAvailabilityTooltip'),
    ).toBeVisible();
    expect(
      screen.queryByTestId('billing-topup-validity-tooltip-trigger'),
    ).toBeNull();
    expect(screen.queryByText('1,000.00')).toBeNull();
    expect(
      screen.getByRole('button', { name: 'module.billing.sidebar.renewCta' }),
    ).toBeInTheDocument();
    expect(mockUseBillingWalletBuckets).toHaveBeenCalledWith(false);
    rerender(<BillingCreditDetailsPanel />);
    expect(mockTrackEvent.mock.calls).toEqual([
      ['creator_credit_breakdown_view', {}],
    ]);
  });

  test('distinguishes undated plan credits from independent gifts', () => {
    const overview = mockUseBillingOverview().data;
    mockUseBillingOverview.mockReturnValue({
      data: {
        ...overview,
        wallet: { ...overview.wallet, available_credits: 7 },
        credit_balances: [
          {
            category: 'subscription',
            amount: 5,
            status: 'available',
            effective_to: null,
          },
          {
            category: 'gift',
            amount: 2,
            status: 'available',
            effective_to: null,
          },
        ],
      },
    });
    render(<BillingCreditDetailsPanel />);
    expectCreditRows('subscription', [
      ['5.00', 'module.billing.details.followsPlan'],
    ]);
    expectCreditRows('gift', [['2.00', 'module.billing.ledger.neverExpires']]);
  });

  test('preserves the precision of the total and its available rows', () => {
    const overview = mockUseBillingOverview().data;
    mockUseBillingOverview.mockReturnValue({
      data: {
        ...overview,
        wallet: { ...overview.wallet, available_credits: 11.008 },
        credit_balances: [
          {
            category: 'subscription',
            amount: 10.004,
            status: 'available',
            effective_to: '2026-10-12T23:59:00Z',
          },
          {
            category: 'gift',
            amount: 1.004,
            status: 'available',
            effective_to: '2026-08-12T23:59:00Z',
          },
        ],
      },
    });
    render(<BillingCreditDetailsPanel />);
    expect(screen.getByText('11.008')).toBeVisible();
    expectCreditRows('subscription', [['10.004', '2026-10-13 07:59']]);
    expectCreditRows('gift', [['1.004', '2026-08-13 07:59']]);
  });

  test.each(['throw', 'reject'])(
    'reports only a loaded breakdown and survives a tracking %s',
    async mode => {
      const overview = mockUseBillingOverview().data;
      const data = {
        ...overview,
        wallet: { ...overview.wallet, available_credits: 0 },
        credit_balances: [],
      };
      const { rerender } = render(<BillingCreditDetailsPanel />);
      mockUseBillingOverview.mockReturnValue({ data, isLoading: true });
      rerender(<BillingCreditDetailsPanel />);
      mockUseBillingOverview.mockReturnValue({
        data,
        error: new Error('failed'),
      });
      rerender(<BillingCreditDetailsPanel />);
      mockUseBillingOverview.mockReturnValue({
        data: { ...data, creator_bid: '' },
      });
      rerender(<BillingCreditDetailsPanel />);
      expect(mockTrackEvent).not.toHaveBeenCalled();
      mockTrackEvent.mockImplementationOnce(() => {
        if (mode === 'throw') throw new Error('offline');
        return Promise.reject(new Error('offline'));
      });
      mockUseBillingOverview.mockReturnValue({ data });
      rerender(<BillingCreditDetailsPanel />);
      await Promise.resolve();
      expect(
        screen.queryByText('module.billing.ledger.category.gift'),
      ).toBeNull();
      expect(screen.getAllByText('0.00')).toHaveLength(3);
      expect(mockTrackEvent.mock.calls).toEqual([
        ['creator_credit_breakdown_view', {}],
      ]);
    },
  );

  test('shows plan and gift balances separately on legacy servers', async () => {
    const user = userEvent.setup({ advanceTimers: jest.advanceTimersByTime });
    const onUpgrade = jest.fn();
    render(<BillingCreditDetailsPanel onUpgrade={onUpgrade} />);

    expect(
      within(screen.getByTestId('billing-credit-details-panel')).queryByRole(
        'heading',
        { level: 1 },
      ),
    ).not.toBeInTheDocument();
    expect(
      screen.getByText('module.billing.details.totalCreditsLabel'),
    ).toBeInTheDocument();
    expect(screen.getByText('1,110.70')).toBeInTheDocument();
    expectCreditRows('gift', [['10.00', '2026-08-13 07:59']]);
    expectCreditRows('subscription', [['90.00', '2026-10-13 07:59']]);
    expect(
      screen.getByText('module.billing.ledger.category.topup'),
    ).toBeInTheDocument();
    expect(screen.getByText('1,000.00')).toBeInTheDocument();
    expect(
      screen.getByText('module.billing.details.topupAvailabilityLabel'),
    ).toBeInTheDocument();
    expect(screen.queryByText('2026-10-21 07:59')).not.toBeInTheDocument();

    await user.click(
      screen.getByRole('button', {
        name: 'module.billing.details.actions.upgradeNow',
      }),
    );

    expect(onUpgrade).toHaveBeenCalledTimes(1);
  });

  test('combines only matching expiry instants and sorts later and undated grants last', () => {
    const [manual, plan, topup] = mockUseBillingWalletBuckets().data.items;
    mockUseBillingWalletBuckets.mockReturnValue({
      data: {
        items: [
          {
            ...manual,
            wallet_bucket_bid: 'undated-gift',
            source_type: 'gift',
            effective_to: null,
            available_credits: 5.25,
          },
          { ...manual, effective_to: '2027-01-02T14:07:33Z' },
          {
            ...manual,
            wallet_bucket_bid: 'matching-gift',
            effective_to: '2026-10-12T23:59:00Z',
            available_credits: 2,
          },
          plan,
          {
            ...manual,
            wallet_bucket_bid: 'same-expiry',
            effective_to: '2026-10-13T07:59:00+08:00',
            available_credits: 4.75,
          },
          topup,
        ],
      },
    });

    render(<BillingCreditDetailsPanel />);

    expectCreditRows('subscription', [['90.00', '2026-10-13 07:59']]);
    expectCreditRows('gift', [
      ['6.75', '2026-10-13 07:59'],
      ['10.00', '2027-01-02 22:07'],
      ['5.25', 'module.billing.ledger.neverExpires'],
    ]);
  });

  test('formats the total credit balance with the active language locale', () => {
    mockResolvedLanguage = 'fr-FR';

    render(<BillingCreditDetailsPanel />);

    expect(screen.getByText(/1\s110/)).toBeInTheDocument();
    expect(screen.queryByText('1,110.70')).not.toBeInTheDocument();
  });

  test('summarizes topup buckets as no-expiration credits across eligibility windows', () => {
    jest.setSystemTime(new Date('2026-04-15T00:00:00Z'));

    mockUseBillingWalletBuckets.mockReturnValue({
      data: {
        items: [
          {
            wallet_bucket_bid: 'bucket-topup-primary',
            category: 'topup',
            source_type: 'topup',
            source_bid: 'topup-1',
            available_credits: 600,
            effective_from: '2026-04-01T00:00:00',
            effective_to: '2026-10-20T23:59:00',
            priority: 30,
            status: 'active',
          },
          {
            wallet_bucket_bid: 'bucket-topup-bonus',
            category: 'topup',
            source_type: 'campaign_bonus',
            source_bid: 'campaign-1',
            available_credits: 400,
            effective_from: '2026-04-01T00:00:00',
            effective_to: '2026-11-20T23:59:00',
            priority: 30,
            status: 'active',
          },
          {
            wallet_bucket_bid: 'bucket-topup-future',
            category: 'topup',
            source_type: 'topup',
            source_bid: 'topup-future',
            available_credits: 300,
            effective_from: '2026-05-01T00:00:00',
            effective_to: '2026-12-20T23:59:00',
            priority: 30,
            status: 'active',
          },
        ],
      },
      error: undefined,
      isLoading: false,
    });

    render(<BillingCreditDetailsPanel />);

    expect(
      screen.getAllByText('module.billing.ledger.category.topup'),
    ).toHaveLength(1);
    const topupLabel = screen.getByText('module.billing.ledger.category.topup');
    const topupRow = topupLabel.closest('.grid');

    expect(topupRow).not.toBeNull();
    expect(
      within(topupRow as HTMLElement).getByText('1,000.00'),
    ).toBeInTheDocument();
    expect(
      within(topupRow as HTMLElement).getByText(
        'module.billing.details.topupAvailabilityLabel',
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText('2026-10-21 07:59')).not.toBeInTheDocument();
    expect(screen.queryByText('2026-11-21 07:59')).not.toBeInTheDocument();
    expect(screen.queryByText('1,300.00')).not.toBeInTheDocument();
  });

  test('shows no validity date when active subscription credits are empty', () => {
    mockUseBillingOverview.mockReturnValue({
      data: {
        ...mockUseBillingOverview().data,
        wallet: {
          available_credits: 65.38,
          reserved_credits: 0,
          lifetime_granted_credits: 1100,
          lifetime_consumed_credits: 1034.62,
        },
      },
      error: undefined,
      isLoading: false,
    });
    mockUseBillingWalletBuckets.mockReturnValue({
      data: {
        items: [
          {
            wallet_bucket_bid: 'bucket-sub-empty',
            category: 'subscription',
            source_type: 'subscription',
            source_bid: 'sub-1',
            available_credits: 0,
            effective_from: '2026-04-01T00:00:00',
            effective_to: '2026-10-12T23:59:00',
            priority: 20,
            status: 'active',
          },
          {
            wallet_bucket_bid: 'bucket-topup',
            category: 'topup',
            source_type: 'topup',
            source_bid: 'topup-1',
            available_credits: 65.38,
            effective_from: '2026-04-01T00:00:00',
            effective_to: '2026-10-20T23:59:00',
            priority: 30,
            status: 'active',
          },
        ],
      },
      error: undefined,
      isLoading: false,
    });

    render(<BillingCreditDetailsPanel />);

    const subscriptionLabel = screen.getByText(
      'module.billing.ledger.category.subscription',
    );
    const subscriptionRow = subscriptionLabel.closest('.grid');

    expect(subscriptionRow).not.toBeNull();
    expect(
      within(subscriptionRow as HTMLElement).getByText('0.00'),
    ).toBeInTheDocument();
    expect(
      within(subscriptionRow as HTMLElement).getByText('--'),
    ).toBeInTheDocument();
    expect(
      within(subscriptionRow as HTMLElement).queryByText('2026-10-13 07:59'),
    ).not.toBeInTheDocument();
    expect(
      within(subscriptionRow as HTMLElement).queryByText(
        'module.billing.ledger.neverExpires',
      ),
    ).not.toBeInTheDocument();
  });

  test('revalidates wallet buckets after the overview snapshot loads', async () => {
    const refreshWalletBuckets = jest.fn();
    mockUseBillingWalletBuckets.mockReturnValue({
      data: { items: [] },
      error: undefined,
      isLoading: false,
      mutate: refreshWalletBuckets,
    });

    render(<BillingCreditDetailsPanel />);

    await waitFor(() => {
      expect(refreshWalletBuckets).toHaveBeenCalledTimes(1);
    });
  });

  test('revalidates wallet buckets when the subscription period changes', async () => {
    const refreshWalletBuckets = jest.fn();
    const overview = mockUseBillingOverview().data;
    mockUseBillingOverview.mockImplementation(() => ({
      data: overview,
      error: undefined,
      isLoading: false,
    }));
    mockUseBillingWalletBuckets.mockReturnValue({
      data: { items: [] },
      error: undefined,
      isLoading: false,
      mutate: refreshWalletBuckets,
    });

    const { rerender } = render(<BillingCreditDetailsPanel />);

    await waitFor(() => {
      expect(refreshWalletBuckets).toHaveBeenCalledTimes(1);
    });

    mockUseBillingOverview.mockImplementation(() => ({
      data: {
        ...overview,
        subscription: {
          ...overview.subscription,
          current_period_end_at: '2026-11-12T23:59:00',
        },
      },
      error: undefined,
      isLoading: false,
    }));

    rerender(<BillingCreditDetailsPanel />);

    await waitFor(() => {
      expect(refreshWalletBuckets).toHaveBeenCalledTimes(2);
    });
  });

  test('keeps separate manual grant expiries without an active subscription', () => {
    mockUseBillingOverview.mockReturnValue({
      data: {
        creator_bid: 'creator-1',
        wallet: {
          available_credits: 120,
          reserved_credits: 0,
          lifetime_granted_credits: 2000,
          lifetime_consumed_credits: 1880,
        },
        subscription: {
          subscription_bid: 'sub-expired',
          product_bid: 'product-plan-trial',
          product_code: 'creator-plan-trial',
          status: 'expired',
          billing_provider: 'stripe',
          current_period_start_at: '2026-04-01T00:00:00',
          current_period_end_at: '2026-04-16T23:59:00',
          grace_period_end_at: null,
          cancel_at_period_end: false,
          next_product_bid: null,
          last_renewed_at: null,
          last_failed_at: null,
        },
        billing_alerts: [],
        trial_offer: {
          enabled: true,
          status: 'ineligible',
          product_bid: 'bill-product-plan-trial',
          product_code: 'creator-plan-trial',
          display_name: 'module.billing.package.free.title',
          description: 'module.billing.package.free.description',
          currency: 'CNY',
          price_amount: 0,
          credit_amount: 100,
          valid_days: 15,
          highlights: [],
          starts_on_first_grant: true,
          granted_at: null,
          expires_at: null,
        },
      },
      error: undefined,
      isLoading: false,
    });
    mockUseBillingWalletBuckets.mockReturnValue({
      data: {
        items: [
          {
            wallet_bucket_bid: 'bucket-manual-1',
            category: 'subscription',
            source_type: 'manual',
            source_bid: 'manual-1',
            available_credits: 20,
            effective_from: '2026-04-01T00:00:00',
            effective_to: '2026-05-06T07:59:00',
            priority: 20,
            status: 'active',
          },
          {
            wallet_bucket_bid: 'bucket-manual-2',
            category: 'subscription',
            source_type: 'manual',
            source_bid: 'manual-2',
            available_credits: 100,
            effective_from: '2026-04-01T00:00:00',
            effective_to: '2026-05-23T10:00:00',
            priority: 20,
            status: 'active',
          },
        ],
      },
      error: undefined,
      isLoading: false,
    });

    render(<BillingCreditDetailsPanel />);
    expectCreditRows('gift', [
      ['20.00', '2026-05-06 15:59'],
      ['100.00', '2026-05-23 18:00'],
    ]);
    expect(
      screen.getByText('module.billing.ledger.category.topup'),
    ).toBeInTheDocument();
  });

  test('keeps the manual grant expiry even if the active subscription has no end date', () => {
    mockUseBillingOverview.mockReturnValue({
      data: {
        creator_bid: 'creator-1',
        wallet: {
          available_credits: 35,
          reserved_credits: 0,
          lifetime_granted_credits: 2000,
          lifetime_consumed_credits: 1965,
        },
        subscription: {
          subscription_bid: 'sub-active-no-expiry',
          product_bid: 'product-plan-paid',
          product_code: 'creator-plan-pro',
          status: 'active',
          billing_provider: 'stripe',
          current_period_start_at: '2026-04-01T00:00:00',
          current_period_end_at: null,
          grace_period_end_at: null,
          cancel_at_period_end: false,
          next_product_bid: null,
          last_renewed_at: null,
          last_failed_at: null,
        },
        billing_alerts: [],
        trial_offer: {
          enabled: true,
          status: 'ineligible',
          product_bid: 'bill-product-plan-trial',
          product_code: 'creator-plan-trial',
          display_name: 'module.billing.package.free.title',
          description: 'module.billing.package.free.description',
          currency: 'CNY',
          price_amount: 0,
          credit_amount: 100,
          valid_days: 15,
          highlights: [],
          starts_on_first_grant: true,
          granted_at: null,
          expires_at: null,
        },
      },
      error: undefined,
      isLoading: false,
    });
    mockUseBillingWalletBuckets.mockReturnValue({
      data: {
        items: [
          {
            wallet_bucket_bid: 'bucket-manual-active-subscription',
            category: 'subscription',
            source_type: 'manual',
            source_bid: 'manual-1',
            available_credits: 35,
            effective_from: '2026-04-01T00:00:00',
            effective_to: '2026-05-06T07:59:00',
            priority: 20,
            status: 'active',
          },
        ],
      },
      error: undefined,
      isLoading: false,
    });

    render(<BillingCreditDetailsPanel />);

    expectCreditRows('gift', [['35.00', '2026-05-06 15:59']]);
  });

  test('excludes future subscription buckets but keeps credit packs independent of expiry windows', () => {
    mockUseBillingOverview.mockReturnValue({
      data: {
        creator_bid: 'creator-1',
        wallet: {
          available_credits: 245.81,
          reserved_credits: 0,
          lifetime_granted_credits: 2200,
          lifetime_consumed_credits: 1954.19,
        },
        subscription: {
          subscription_bid: 'sub-active',
          product_bid: 'product-plan-paid',
          product_code: 'creator-plan-pro',
          status: 'active',
          billing_provider: 'stripe',
          current_period_start_at: '2026-07-01T00:00:00Z',
          current_period_end_at: '2026-08-01T00:00:00Z',
          grace_period_end_at: null,
          cancel_at_period_end: false,
          next_product_bid: null,
          last_renewed_at: null,
          last_failed_at: null,
        },
        billing_alerts: [],
        trial_offer: {
          enabled: true,
          status: 'ineligible',
          product_bid: 'bill-product-plan-trial',
          product_code: 'creator-plan-trial',
          display_name: 'module.billing.package.free.title',
          description: 'module.billing.package.free.description',
          currency: 'CNY',
          price_amount: 0,
          credit_amount: 100,
          valid_days: 15,
          highlights: [],
          starts_on_first_grant: true,
          granted_at: null,
          expires_at: null,
        },
      },
      error: undefined,
      isLoading: false,
    });
    mockUseBillingWalletBuckets.mockReturnValue({
      data: {
        items: [
          {
            wallet_bucket_bid: 'bucket-current',
            category: 'subscription',
            source_type: 'subscription',
            source_bid: 'sub-active',
            available_credits: 245.81,
            effective_from: '2026-07-01T00:00:00Z',
            effective_to: '2026-08-01T00:00:00Z',
            priority: 20,
            status: 'active',
          },
          {
            wallet_bucket_bid: 'bucket-future',
            category: 'subscription',
            source_type: 'subscription',
            source_bid: 'sub-future',
            available_credits: 1684.76,
            effective_from: '2026-07-23T15:59:59Z',
            effective_to: '2026-08-23T15:59:59Z',
            priority: 20,
            status: 'active',
          },
          {
            wallet_bucket_bid: 'bucket-expired',
            category: 'topup',
            source_type: 'topup',
            source_bid: 'topup-expired',
            available_credits: 99,
            effective_from: '2026-06-01T00:00:00Z',
            effective_to: '2026-07-01T00:00:00Z',
            priority: 30,
            status: 'active',
          },
        ],
      },
      error: undefined,
      isLoading: false,
    });
    jest.setSystemTime(new Date('2026-07-19T00:00:00Z'));

    render(<BillingCreditDetailsPanel />);

    const subscriptionLabel = screen.getByText(
      'module.billing.ledger.category.subscription',
    );
    const subscriptionRow = subscriptionLabel.closest('.grid');
    const topupLabel = screen.getByText('module.billing.ledger.category.topup');
    const topupRow = topupLabel.closest('.grid');

    expect(screen.getAllByText('245.81')).toHaveLength(2);
    expect(
      screen.getByText('module.billing.details.unavailablePack'),
    ).toBeInTheDocument();
    expect(subscriptionRow).not.toBeNull();
    expect(
      within(subscriptionRow as HTMLElement).getByText('245.81'),
    ).toBeInTheDocument();
    expect(screen.queryByText('1,684.76')).not.toBeInTheDocument();
    expect(topupRow).not.toBeNull();
    expect(
      within(topupRow as HTMLElement).getByText('99.00'),
    ).toBeInTheDocument();
    expect(
      within(topupRow as HTMLElement).getByText(
        'module.billing.details.topupAvailabilityLabel',
      ),
    ).toBeInTheDocument();
  });

  test('shows held topup credits when there is no active subscription', () => {
    mockUseBillingOverview.mockReturnValue({
      data: {
        creator_bid: 'creator-1',
        wallet: {
          available_credits: 15,
          reserved_credits: 0,
          lifetime_granted_credits: 1015,
          lifetime_consumed_credits: 1000,
        },
        subscription: null,
        billing_alerts: [],
        trial_offer: {
          enabled: true,
          status: 'eligible',
          product_bid: 'bill-product-plan-trial',
          product_code: 'creator-plan-trial',
          display_name: 'module.billing.package.free.title',
          description: 'module.billing.package.free.description',
          currency: 'CNY',
          price_amount: 0,
          credit_amount: 100,
          valid_days: 15,
          highlights: [],
          starts_on_first_grant: true,
          granted_at: null,
          expires_at: null,
        },
      },
      error: undefined,
      isLoading: false,
    });
    mockUseBillingWalletBuckets.mockReturnValue({
      data: {
        items: [
          {
            wallet_bucket_bid: 'bucket-manual',
            category: 'subscription',
            source_type: 'manual',
            source_bid: 'manual-1',
            available_credits: 15,
            effective_from: '2026-04-01T00:00:00Z',
            effective_to: null,
            priority: 20,
            status: 'active',
          },
          {
            wallet_bucket_bid: 'bucket-topup',
            category: 'topup',
            source_type: 'topup',
            source_bid: 'topup-1',
            available_credits: 1000,
            effective_from: '2026-04-01T00:00:00Z',
            effective_to: null,
            priority: 30,
            status: 'active',
          },
        ],
      },
      error: undefined,
      isLoading: false,
    });

    render(<BillingCreditDetailsPanel />);

    const giftLabel = screen.getByText('module.billing.ledger.category.gift');
    const topupLabel = screen.getByText('module.billing.ledger.category.topup');
    expect(
      screen.getByText('module.billing.details.frozenPack'),
    ).toBeInTheDocument();

    expect(
      within(giftLabel.closest('.grid') as HTMLElement).getByText('15.00'),
    ).toBeInTheDocument();
    expect(
      within(topupLabel.closest('.grid') as HTMLElement).getByText('1,000.00'),
    ).toBeInTheDocument();
  });

  test('shows held topup credits when the subscription period has ended', () => {
    const overview = mockUseBillingOverview().data;
    mockUseBillingOverview.mockReturnValue({
      data: {
        ...overview,
        subscription: {
          ...overview.subscription,
          status: 'active',
          current_period_end_at: '2026-04-14T23:59:00Z',
        },
      },
      error: undefined,
      isLoading: false,
    });
    mockUseBillingWalletBuckets.mockReturnValue({
      data: {
        items: [
          {
            wallet_bucket_bid: 'bucket-topup-after-period',
            category: 'topup',
            source_type: 'topup',
            source_bid: 'topup-1',
            available_credits: 1000,
            effective_from: '2026-04-01T00:00:00Z',
            effective_to: '2026-10-20T23:59:00Z',
            priority: 30,
            status: 'active',
          },
        ],
      },
      error: undefined,
      isLoading: false,
    });

    render(<BillingCreditDetailsPanel />);

    const topupLabel = screen.getByText('module.billing.ledger.category.topup');

    expect(
      within(topupLabel.closest('.grid') as HTMLElement).getByText('1,000.00'),
    ).toBeInTheDocument();
  });

  test('shows a tooltip for topup availability when the topup bucket has no expiry', async () => {
    const user = userEvent.setup({ advanceTimers: jest.advanceTimersByTime });

    mockUseBillingWalletBuckets.mockReturnValue({
      data: {
        items: [
          {
            wallet_bucket_bid: 'bucket-topup',
            category: 'topup',
            source_type: 'topup',
            source_bid: 'topup-1',
            available_credits: 1000,
            effective_from: '2026-04-01T00:00:00',
            effective_to: null,
            priority: 30,
            status: 'active',
          },
        ],
      },
      error: undefined,
      isLoading: false,
    });

    render(<BillingCreditDetailsPanel />);

    expect(
      screen.getByText('module.billing.details.topupAvailabilityLabel'),
    ).toBeInTheDocument();

    await act(async () => {
      await user.hover(
        screen.getByTestId('billing-topup-validity-tooltip-trigger'),
      );
    });

    expect(await screen.findByRole('tooltip')).toHaveTextContent(
      'module.billing.details.topupAvailabilityTooltip',
    );
  });
});
