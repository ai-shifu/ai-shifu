import React from 'react';
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { SWRConfig } from 'swr';
import api from '@/api';

import { AdminBillingOperationsConsole } from '@/app/admin/operations/billing/AdminBillingOperationsConsole';
import { applyAdminBillingOpsState } from '@/components/billing/AdminBillingShared';
import type { AdminBillingSubscriptionItem } from '@/types/billing';

const mockToast = jest.fn();
const mockTrackEvent = jest.fn();
const mockReplace = jest.fn();
const mockPush = jest.fn();
const mockEnvState = {
  billingEnabled: 'true',
  loginMethodsEnabled: ['phone'],
  defaultLoginMethod: 'phone',
  runtimeConfigLoaded: true,
};

jest.mock('next/navigation', () => ({
  useRouter: () => ({
    push: mockPush,
    replace: mockReplace,
  }),
  useSearchParams: () => new URLSearchParams(window.location.search),
}));

jest.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string) => key,
    i18n: {
      language: 'en-US',
    },
  }),
}));

jest.mock('@/hooks/use-toast', () => ({
  __esModule: true,
  toast: (...args: unknown[]) => mockToast(...args),
  useToast: () => ({ toast: mockToast }),
}));

jest.mock('@/hooks/use-tracking', () => ({
  __esModule: true,
  useTracking: () => ({ trackEvent: mockTrackEvent }),
}));

jest.mock('@/store', () => ({
  __esModule: true,
  useEnvStore: (selector: (state: typeof mockEnvState) => unknown) =>
    selector(mockEnvState),
}));

const mockBrowserTimeZone = jest.fn(() => 'America/Los_Angeles');

jest.mock('@/lib/browser-timezone', () => ({
  __esModule: true,
  getBrowserTimeZone: () => mockBrowserTimeZone(),
}));

jest.mock('@/api', () => ({
  __esModule: true,
  default: {
    getAdminBillingFocusTeachers: jest.fn(),
    getAdminBillingEntitlements: jest.fn(),
    grantAdminBillingEntitlement: jest.fn(),
    getAdminBillingCustomization: jest.fn(),
    getAdminBillingCustomizationDraft: jest.fn(),
    saveAdminBillingCustomizationDraft: jest.fn(),
    deleteAdminBillingCustomizationDraft: jest.fn(),
    saveAdminBillingCustomizationIntegration: jest.fn(),
    verifyAdminBillingCustomizationIntegration: jest.fn(),
    disableAdminBillingCustomizationIntegration: jest.fn(),
    getAdminBillingSubscriptions: jest.fn(),
    getAdminBillingOpsState: jest.fn(),
    updateAdminBillingConfigStatus: jest.fn(),
    getAdminBillingProviderPrices: jest.fn(),
    createAdminBillingProviderPrice: jest.fn(),
    validateAdminBillingProviderPrice: jest.fn(),
    activateAdminBillingProviderPrice: jest.fn(),
    retireAdminBillingProviderPrice: jest.fn(),
  },
}));

if (!Element.prototype.hasPointerCapture) {
  Element.prototype.hasPointerCapture = () => false;
}
if (!Element.prototype.setPointerCapture) {
  Element.prototype.setPointerCapture = () => undefined;
}
if (!Element.prototype.releasePointerCapture) {
  Element.prototype.releasePointerCapture = () => undefined;
}
if (!Element.prototype.scrollIntoView) {
  Element.prototype.scrollIntoView = () => undefined;
}

const mockGetAdminBillingFocusTeachers =
  api.getAdminBillingFocusTeachers as jest.Mock;
const mockGetAdminBillingEntitlements =
  api.getAdminBillingEntitlements as jest.Mock;
const mockGrantAdminBillingEntitlement =
  api.grantAdminBillingEntitlement as jest.Mock;
const mockGetAdminBillingCustomization =
  api.getAdminBillingCustomization as jest.Mock;
const mockGetAdminBillingCustomizationDraft =
  api.getAdminBillingCustomizationDraft as jest.Mock;
const mockSaveAdminBillingCustomizationDraft =
  api.saveAdminBillingCustomizationDraft as jest.Mock;
const mockDeleteAdminBillingCustomizationDraft =
  api.deleteAdminBillingCustomizationDraft as jest.Mock;
const mockSaveAdminBillingCustomizationIntegration =
  api.saveAdminBillingCustomizationIntegration as jest.Mock;
const mockVerifyAdminBillingCustomizationIntegration =
  api.verifyAdminBillingCustomizationIntegration as jest.Mock;
const mockDisableAdminBillingCustomizationIntegration =
  api.disableAdminBillingCustomizationIntegration as jest.Mock;
const mockGetAdminBillingSubscriptions =
  api.getAdminBillingSubscriptions as jest.Mock;
const mockGetAdminBillingOpsState = api.getAdminBillingOpsState as jest.Mock;
const mockUpdateAdminBillingConfigStatus =
  api.updateAdminBillingConfigStatus as jest.Mock;
const mockGetAdminBillingProviderPrices =
  api.getAdminBillingProviderPrices as jest.Mock;
const mockCreateAdminBillingProviderPrice =
  api.createAdminBillingProviderPrice as jest.Mock;
const mockValidateAdminBillingProviderPrice =
  api.validateAdminBillingProviderPrice as jest.Mock;
const mockActivateAdminBillingProviderPrice =
  api.activateAdminBillingProviderPrice as jest.Mock;
const mockRetireAdminBillingProviderPrice =
  api.retireAdminBillingProviderPrice as jest.Mock;

const createDeferred = <T,>() => {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
};

describe('AdminBillingOperationsConsole', () => {
  beforeEach(() => {
    mockToast.mockReset();
    mockTrackEvent.mockReset();
    mockTrackEvent.mockResolvedValue(undefined);
    mockReplace.mockReset();
    mockPush.mockReset();
    window.localStorage.clear();
    applyAdminBillingOpsState({ config_status: {} });
    mockBrowserTimeZone.mockReturnValue('America/Los_Angeles');
    mockEnvState.billingEnabled = 'true';
    mockEnvState.loginMethodsEnabled = ['phone'];
    mockEnvState.defaultLoginMethod = 'phone';
    mockEnvState.runtimeConfigLoaded = true;
    mockGetAdminBillingFocusTeachers.mockReset();
    mockGetAdminBillingEntitlements.mockReset();
    mockGrantAdminBillingEntitlement.mockReset();
    mockGetAdminBillingCustomization.mockReset();
    mockGetAdminBillingCustomizationDraft.mockReset();
    mockSaveAdminBillingCustomizationDraft.mockReset();
    mockDeleteAdminBillingCustomizationDraft.mockReset();
    mockSaveAdminBillingCustomizationIntegration.mockReset();
    mockVerifyAdminBillingCustomizationIntegration.mockReset();
    mockDisableAdminBillingCustomizationIntegration.mockReset();
    mockGetAdminBillingSubscriptions.mockReset();
    mockGetAdminBillingOpsState.mockReset();
    mockUpdateAdminBillingConfigStatus.mockReset();
    mockGetAdminBillingProviderPrices.mockReset();
    mockCreateAdminBillingProviderPrice.mockReset();
    mockValidateAdminBillingProviderPrice.mockReset();
    mockActivateAdminBillingProviderPrice.mockReset();
    mockRetireAdminBillingProviderPrice.mockReset();
    mockGetAdminBillingOpsState.mockResolvedValue({
      config_status: {},
    });
    mockUpdateAdminBillingConfigStatus.mockResolvedValue({});
    mockGetAdminBillingProviderPrices.mockResolvedValue({
      products: [
        {
          product_bid: 'bill-product-plan-monthly',
          product_code: 'creator-plan-monthly',
          product_type: 'plan',
          display_name: 'module.billing.catalog.plan.title',
          description: 'module.billing.catalog.plan.description',
          currency: 'CNY',
          price_amount: 9900,
          credit_amount: 100,
          billing_interval: 'month',
          billing_interval_count: 1,
          plan_tier: 'growth',
          sort_order: 10,
        },
      ],
      mappings: [],
      active_by_scope: {},
      history_by_product: {},
      status_options: [],
    });
    mockCreateAdminBillingProviderPrice.mockResolvedValue({});
    mockValidateAdminBillingProviderPrice.mockResolvedValue({ valid: true });
    mockActivateAdminBillingProviderPrice.mockResolvedValue({ valid: true });
    mockRetireAdminBillingProviderPrice.mockResolvedValue({});
    mockGetAdminBillingCustomization.mockResolvedValue({
      enabled: true,
      creator_bid: '',
      capabilities: {
        branding: false,
        custom_domain: false,
        custom_wechat: false,
        custom_payment: false,
      },
      branding: {
        logo_wide_url: '',
        logo_square_url: '',
        favicon_url: '',
        home_url: '',
      },
      domains: {
        creator_bid: '',
        custom_domain_enabled: false,
        items: [],
      },
      integrations: [],
    });
    mockSaveAdminBillingCustomizationIntegration.mockResolvedValue({
      integration_bid: 'integration-saved-1',
      status: 'draft',
    });
    mockVerifyAdminBillingCustomizationIntegration.mockResolvedValue({
      integration_bid: 'integration-saved-1',
      status: 'verified',
    });
    mockDisableAdminBillingCustomizationIntegration.mockResolvedValue({
      status: 'disabled',
    });
    mockGetAdminBillingCustomizationDraft.mockResolvedValue({
      creator_mobile: '',
      branding_enabled: false,
      custom_domain_enabled: false,
      custom_wechat_enabled: false,
      custom_payment_enabled: false,
      config_status: 'pending',
      note: '',
      branding: {
        logo_wide_url: '',
        logo_square_url: '',
        favicon_url: '',
        home_url: '',
      },
      domain: { host: '' },
      integrations: {
        wechat_oauth: { public_config: {}, secret_config: {} },
        stripe: { public_config: {}, secret_config: {} },
        alipay: { public_config: {}, secret_config: {} },
        wechatpay: { public_config: {}, secret_config: {} },
      },
    });
    mockSaveAdminBillingCustomizationDraft.mockResolvedValue({});
    mockDeleteAdminBillingCustomizationDraft.mockResolvedValue({
      status: 'deleted',
    });

    mockGetAdminBillingSubscriptions.mockResolvedValue({
      items: [
        {
          subscription_bid: 'sub-past-due',
          creator_bid: 'creator-2',
          creator_mobile: '13800138002',
          creator_nickname: 'Teacher Two',
          product_bid: 'bill-product-plan-yearly',
          product_code: 'creator-plan-yearly',
          status: 'past_due',
          billing_provider: 'stripe',
          current_period_start_at: '2026-03-01T00:00:00Z',
          current_period_end_at: '2026-04-01T00:00:00Z',
          grace_period_end_at: '2026-04-08T00:00:00Z',
          cancel_at_period_end: false,
          next_product_bid: null,
          next_product_code: '',
          last_renewed_at: '2026-03-01T00:00:00Z',
          last_failed_at: '2026-04-02T12:00:00Z',
          wallet: {
            available_credits: 5,
            reserved_credits: 0,
            lifetime_granted_credits: 5,
            lifetime_consumed_credits: 0,
          },
          latest_renewal_event: {
            renewal_event_bid: 'renewal-1',
            event_type: 'retry',
            status: 'failed',
            scheduled_at: '2026-04-03T08:00:00Z',
            processed_at: '2026-04-03T08:05:00Z',
            attempt_count: 2,
            last_error: 'card_declined',
            payload: {
              bill_order_bid: 'order-1',
            },
          },
          has_attention: true,
        },
      ],
      page: 1,
      page_count: 1,
      page_size: 10,
      total: 1,
    });
    mockGetAdminBillingEntitlements.mockResolvedValue({
      items: [
        {
          creator_bid: 'creator-2',
          source_kind: 'snapshot',
          source_type: 'manual',
          source_bid: 'manual-2',
          product_bid: '',
          branding_enabled: true,
          custom_domain_enabled: false,
          custom_wechat_enabled: false,
          custom_payment_enabled: false,
          priority_class: 'priority',
          analytics_tier: 'advanced',
          support_tier: 'business_hours',
          effective_from: '2026-04-01T00:00:00Z',
          effective_to: null,
          feature_payload: {},
        },
      ],
      page: 1,
      page_count: 1,
      page_size: 10,
      total: 1,
    });
    mockGrantAdminBillingEntitlement.mockResolvedValue({
      creator_bid: 'creator-2',
      branding_enabled: true,
      custom_domain_enabled: true,
      custom_wechat_enabled: true,
      custom_payment_enabled: true,
    });
    mockGetAdminBillingFocusTeachers.mockResolvedValue({
      items: [
        {
          creator_bid: 'creator-2',
          creator_mobile: '13800138002',
          creator_nickname: 'Teacher Two',
          credits_7d: 12.5,
          credits_30d: 18.5,
          record_count_7d: 6,
          active_days_7d: 4,
          production_credits_30d: 8.5,
          debug_preview_credits_30d: 10,
          total_credits_30d: 18.5,
          production_ratio_30d: 0.4595,
          latest_usage_at: '2026-04-07T00:00:00Z',
          attention_reasons: ['rapid_growth', 'high_consumption'],
        },
      ],
      page: 1,
      page_count: 1,
      page_size: 10,
      total: 1,
    });
  });

  test('redirects back to admin when billing is disabled', async () => {
    mockEnvState.billingEnabled = 'false';

    render(
      <SWRConfig
        value={{
          provider: () => new Map(),
        }}
      >
        <AdminBillingOperationsConsole />
      </SWRConfig>,
    );

    await waitFor(() => {
      expect(mockReplace).toHaveBeenCalledWith('/admin');
    });
    expect(
      screen.queryByTestId('admin-billing-console-page'),
    ).not.toBeInTheDocument();
  });

  test('renders admin billing tabs and loads active billing operation sections', async () => {
    const user = userEvent.setup();

    render(
      <SWRConfig
        value={{
          provider: () => new Map(),
        }}
      >
        <AdminBillingOperationsConsole />
      </SWRConfig>,
    );

    expect(
      screen.getByTestId('admin-billing-console-page'),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('heading', {
        level: 1,
        name: 'module.billing.admin.title',
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('tab', {
        name: 'module.billing.admin.tabs.subscriptions',
      }),
    ).toHaveAttribute('data-state', 'active');
    expect(screen.getAllByRole('tab')).toHaveLength(3);
    expect(mockGetAdminBillingSubscriptions).toHaveBeenCalledWith(
      {
        page_index: 1,
        page_size: 10,
        attention_only: true,
        creator_keyword: '',
        status: '',
      },
      { skipErrorToast: true },
    );
    expect(await screen.findByText('Teacher Two')).toBeInTheDocument();

    await act(async () => {
      await user.click(
        screen.getByRole('tab', {
          name: 'module.billing.admin.tabs.entitlements',
        }),
      );
    });

    expect(
      await screen.findByText('module.billing.admin.entitlements.title'),
    ).toBeInTheDocument();
    expect(
      screen.getAllByRole('button', {
        name: 'module.billing.admin.entitlements.actions.viewDetail',
      }).length,
    ).toBeGreaterThan(0);
  });

  test('searches subscription follow-up rows by creator keyword', async () => {
    const user = userEvent.setup();
    mockGetAdminBillingSubscriptions.mockImplementation(
      async ({ page_index, creator_keyword }) => ({
        items:
          creator_keyword === '13800138002'
            ? [
                {
                  subscription_bid: 'sub-past-due',
                  creator_bid: 'creator-2',
                  creator_mobile: '13800138002',
                  creator_nickname: 'Teacher Two',
                  product_bid: 'bill-product-plan-yearly',
                  product_code: 'creator-plan-yearly',
                  status: 'past_due',
                  billing_provider: 'stripe',
                  current_period_start_at: '2026-03-01T00:00:00Z',
                  current_period_end_at: '2026-04-01T00:00:00Z',
                  grace_period_end_at: '2026-04-08T00:00:00Z',
                  cancel_at_period_end: false,
                  next_product_bid: null,
                  next_product_code: '',
                  last_renewed_at: '2026-03-01T00:00:00Z',
                  last_failed_at: '2026-04-02T12:00:00Z',
                  wallet: {
                    available_credits: 5,
                    reserved_credits: 0,
                    lifetime_granted_credits: 5,
                    lifetime_consumed_credits: 0,
                  },
                  latest_renewal_event: {
                    renewal_event_bid: 'renewal-1',
                    event_type: 'retry',
                    status: 'failed',
                    scheduled_at: '2026-04-03T08:00:00Z',
                    processed_at: '2026-04-03T08:05:00Z',
                    attempt_count: 2,
                    last_error: 'card_declined',
                    payload: {
                      bill_order_bid: 'order-1',
                    },
                  },
                  has_attention: true,
                },
              ]
            : page_index === 2
              ? [
                  {
                    subscription_bid: 'sub-active',
                    creator_bid: 'creator-1',
                    creator_mobile: '13800138001',
                    creator_nickname: 'Teacher One',
                    product_bid: 'bill-product-plan-monthly',
                    product_code: 'creator-plan-monthly',
                    status: 'active',
                    billing_provider: 'stripe',
                    current_period_start_at: '2026-04-01T00:00:00Z',
                    current_period_end_at: '2026-05-01T00:00:00Z',
                    grace_period_end_at: null,
                    cancel_at_period_end: false,
                    next_product_bid: null,
                    next_product_code: '',
                    last_renewed_at: '2026-04-01T00:00:00Z',
                    last_failed_at: null,
                    wallet: {
                      available_credits: 12,
                      reserved_credits: 0,
                      lifetime_granted_credits: 20,
                      lifetime_consumed_credits: 8,
                    },
                    latest_renewal_event: null,
                    has_attention: false,
                  },
                ]
              : [
                  {
                    subscription_bid: 'sub-past-due',
                    creator_bid: 'creator-2',
                    creator_mobile: '13800138002',
                    creator_nickname: 'Teacher Two',
                    product_bid: 'bill-product-plan-yearly',
                    product_code: 'creator-plan-yearly',
                    status: 'past_due',
                    billing_provider: 'stripe',
                    current_period_start_at: '2026-03-01T00:00:00Z',
                    current_period_end_at: '2026-04-01T00:00:00Z',
                    grace_period_end_at: '2026-04-08T00:00:00Z',
                    cancel_at_period_end: false,
                    next_product_bid: null,
                    next_product_code: '',
                    last_renewed_at: '2026-03-01T00:00:00Z',
                    last_failed_at: '2026-04-02T12:00:00Z',
                    wallet: {
                      available_credits: 5,
                      reserved_credits: 0,
                      lifetime_granted_credits: 5,
                      lifetime_consumed_credits: 0,
                    },
                    latest_renewal_event: {
                      renewal_event_bid: 'renewal-1',
                      event_type: 'retry',
                      status: 'failed',
                      scheduled_at: '2026-04-03T08:00:00Z',
                      processed_at: '2026-04-03T08:05:00Z',
                      attempt_count: 2,
                      last_error: 'card_declined',
                      payload: {
                        bill_order_bid: 'order-1',
                      },
                    },
                    has_attention: true,
                  },
                ],
        page: creator_keyword === '13800138002' ? 1 : page_index,
        page_count: creator_keyword === '13800138002' ? 1 : 2,
        page_size: 10,
        total: creator_keyword === '13800138002' ? 1 : 2,
      }),
    );

    render(
      <SWRConfig
        value={{
          provider: () => new Map(),
        }}
      >
        <AdminBillingOperationsConsole />
      </SWRConfig>,
    );

    expect(await screen.findByText('Teacher Two')).toBeInTheDocument();
    await user.click(
      screen.getByRole('link', {
        name: 'module.dashboard.pagination.next',
      }),
    );

    await waitFor(() => {
      expect(mockGetAdminBillingSubscriptions).toHaveBeenLastCalledWith(
        {
          page_index: 2,
          page_size: 10,
          attention_only: true,
          creator_keyword: '',
          status: '',
        },
        { skipErrorToast: true },
      );
    });

    await user.type(
      screen.getByPlaceholderText(
        'module.billing.admin.subscriptions.filters.searchPlaceholderPhone',
      ),
      '13800138002',
    );
    await user.click(
      screen.getByRole('button', {
        name: 'module.billing.admin.subscriptions.filters.search',
      }),
    );

    await waitFor(() => {
      expect(mockGetAdminBillingSubscriptions).toHaveBeenLastCalledWith(
        {
          page_index: 1,
          page_size: 10,
          attention_only: true,
          creator_keyword: '13800138002',
          status: '',
        },
        { skipErrorToast: true },
      );
    });

    expect(
      screen.getByText('module.billing.admin.pagination.total'),
    ).toBeInTheDocument();
  });

  test('filters subscription follow-up rows by subscription status on query', async () => {
    const user = userEvent.setup();
    mockGetAdminBillingSubscriptions.mockImplementation(
      async ({ page_index, status }) => ({
        items:
          status === 'past_due'
            ? [
                {
                  subscription_bid: 'sub-past-due',
                  creator_bid: 'creator-2',
                  creator_mobile: '13800138002',
                  creator_nickname: 'Teacher Two',
                  product_bid: 'bill-product-plan-yearly',
                  product_code: 'creator-plan-yearly',
                  status: 'past_due',
                  billing_provider: 'stripe',
                  current_period_start_at: '2026-03-01T00:00:00Z',
                  current_period_end_at: '2026-04-01T00:00:00Z',
                  grace_period_end_at: '2026-04-08T00:00:00Z',
                  cancel_at_period_end: false,
                  next_product_bid: null,
                  next_product_code: '',
                  last_renewed_at: '2026-03-01T00:00:00Z',
                  last_failed_at: '2026-04-02T12:00:00Z',
                  wallet: {
                    available_credits: 5,
                    reserved_credits: 0,
                    lifetime_granted_credits: 5,
                    lifetime_consumed_credits: 0,
                  },
                  latest_renewal_event: {
                    renewal_event_bid: 'renewal-1',
                    event_type: 'retry',
                    status: 'failed',
                    scheduled_at: '2026-04-03T08:00:00Z',
                    processed_at: '2026-04-03T08:05:00Z',
                    attempt_count: 2,
                    last_error: 'card_declined',
                    payload: {
                      bill_order_bid: 'order-1',
                    },
                  },
                  has_attention: true,
                },
              ]
            : page_index === 2
              ? [
                  {
                    subscription_bid: 'sub-active',
                    creator_bid: 'creator-1',
                    creator_mobile: '13800138001',
                    creator_nickname: 'Teacher One',
                    product_bid: 'bill-product-plan-monthly',
                    product_code: 'creator-plan-monthly',
                    status: 'active',
                    billing_provider: 'stripe',
                    current_period_start_at: '2026-04-01T00:00:00Z',
                    current_period_end_at: '2026-05-01T00:00:00Z',
                    grace_period_end_at: null,
                    cancel_at_period_end: false,
                    next_product_bid: null,
                    next_product_code: '',
                    last_renewed_at: '2026-04-01T00:00:00Z',
                    last_failed_at: null,
                    wallet: {
                      available_credits: 12,
                      reserved_credits: 0,
                      lifetime_granted_credits: 20,
                      lifetime_consumed_credits: 8,
                    },
                    latest_renewal_event: null,
                    has_attention: false,
                  },
                ]
              : [
                  {
                    subscription_bid: 'sub-past-due',
                    creator_bid: 'creator-2',
                    creator_mobile: '13800138002',
                    creator_nickname: 'Teacher Two',
                    product_bid: 'bill-product-plan-yearly',
                    product_code: 'creator-plan-yearly',
                    status: 'past_due',
                    billing_provider: 'stripe',
                    current_period_start_at: '2026-03-01T00:00:00Z',
                    current_period_end_at: '2026-04-01T00:00:00Z',
                    grace_period_end_at: '2026-04-08T00:00:00Z',
                    cancel_at_period_end: false,
                    next_product_bid: null,
                    next_product_code: '',
                    last_renewed_at: '2026-03-01T00:00:00Z',
                    last_failed_at: '2026-04-02T12:00:00Z',
                    wallet: {
                      available_credits: 5,
                      reserved_credits: 0,
                      lifetime_granted_credits: 5,
                      lifetime_consumed_credits: 0,
                    },
                    latest_renewal_event: {
                      renewal_event_bid: 'renewal-1',
                      event_type: 'retry',
                      status: 'failed',
                      scheduled_at: '2026-04-03T08:00:00Z',
                      processed_at: '2026-04-03T08:05:00Z',
                      attempt_count: 2,
                      last_error: 'card_declined',
                      payload: {
                        bill_order_bid: 'order-1',
                      },
                    },
                    has_attention: true,
                  },
                ],
        page: status === 'past_due' ? 1 : page_index,
        page_count: status === 'past_due' ? 1 : 2,
        page_size: 10,
        total: status === 'past_due' ? 1 : 2,
      }),
    );

    render(
      <SWRConfig
        value={{
          provider: () => new Map(),
        }}
      >
        <AdminBillingOperationsConsole />
      </SWRConfig>,
    );

    expect(await screen.findByText('Teacher Two')).toBeInTheDocument();
    await user.click(
      screen.getByRole('link', {
        name: 'module.dashboard.pagination.next',
      }),
    );

    await waitFor(() => {
      expect(mockGetAdminBillingSubscriptions).toHaveBeenLastCalledWith(
        {
          page_index: 2,
          page_size: 10,
          attention_only: true,
          creator_keyword: '',
          status: '',
        },
        { skipErrorToast: true },
      );
    });

    await user.click(
      screen.getByRole('combobox', {
        name: 'module.billing.admin.subscriptions.filters.status',
      }),
    );
    await user.click(
      screen.getAllByText('module.billing.status.pastDue').at(-1)!,
    );
    await user.click(
      screen.getByRole('button', {
        name: 'module.billing.admin.subscriptions.filters.search',
      }),
    );

    await waitFor(() => {
      expect(mockGetAdminBillingSubscriptions).toHaveBeenLastCalledWith(
        {
          page_index: 1,
          page_size: 10,
          attention_only: true,
          creator_keyword: '',
          status: 'past_due',
        },
        { skipErrorToast: true },
      );
    });
  });

  test('keeps the requested subscriptions page while the next page is loading', async () => {
    const user = userEvent.setup();
    const secondPage = createDeferred<{
      items: Array<AdminBillingSubscriptionItem>;
      page: number;
      page_count: number;
      page_size: number;
      total: number;
    }>();

    mockGetAdminBillingSubscriptions.mockImplementation(({ page_index }) => {
      if (page_index === 2) {
        return secondPage.promise;
      }

      return Promise.resolve({
        items: [
          {
            subscription_bid: 'sub-past-due',
            creator_bid: 'creator-2',
            creator_mobile: '13800138002',
            creator_nickname: 'Teacher Two',
            product_bid: 'bill-product-plan-yearly',
            product_code: 'creator-plan-yearly',
            status: 'past_due',
            billing_provider: 'stripe',
            current_period_start_at: '2026-03-01T00:00:00Z',
            current_period_end_at: '2026-04-01T00:00:00Z',
            grace_period_end_at: '2026-04-08T00:00:00Z',
            cancel_at_period_end: false,
            next_product_bid: null,
            next_product_code: '',
            last_renewed_at: '2026-03-01T00:00:00Z',
            last_failed_at: '2026-04-02T12:00:00Z',
            wallet: {
              available_credits: 5,
              reserved_credits: 0,
              lifetime_granted_credits: 5,
              lifetime_consumed_credits: 0,
            },
            latest_renewal_event: {
              renewal_event_bid: 'renewal-1',
              event_type: 'retry',
              status: 'failed',
              scheduled_at: '2026-04-03T08:00:00Z',
              processed_at: '2026-04-03T08:05:00Z',
              attempt_count: 2,
              last_error: 'card_declined',
              payload: {
                bill_order_bid: 'order-1',
              },
            },
            has_attention: true,
          },
        ],
        page: page_index,
        page_count: 2,
        page_size: 10,
        total: 2,
      });
    });

    render(
      <SWRConfig
        value={{
          provider: () => new Map(),
        }}
      >
        <AdminBillingOperationsConsole />
      </SWRConfig>,
    );

    expect(await screen.findByText('Teacher Two')).toBeInTheDocument();

    await user.click(
      screen.getByRole('link', {
        name: 'module.dashboard.pagination.next',
      }),
    );

    await waitFor(() => {
      expect(mockGetAdminBillingSubscriptions).toHaveBeenCalledWith(
        {
          page_index: 2,
          page_size: 10,
          attention_only: true,
          creator_keyword: '',
          status: '',
        },
        { skipErrorToast: true },
      );
    });

    await act(async () => {
      await Promise.resolve();
    });

    expect(
      mockGetAdminBillingSubscriptions.mock.calls.filter(
        ([params]) => params.page_index === 1,
      ),
    ).toHaveLength(1);
    expect(screen.getByText('Teacher Two')).toBeInTheDocument();

    await act(async () => {
      secondPage.resolve({
        items: [
          {
            subscription_bid: 'sub-active',
            creator_bid: 'creator-1',
            creator_mobile: '13800138001',
            creator_nickname: 'Teacher One',
            product_bid: 'bill-product-plan-monthly',
            product_code: 'creator-plan-monthly',
            status: 'active',
            billing_provider: 'stripe',
            current_period_start_at: '2026-04-01T00:00:00Z',
            current_period_end_at: '2026-05-01T00:00:00Z',
            grace_period_end_at: null,
            cancel_at_period_end: false,
            next_product_bid: null,
            next_product_code: '',
            last_renewed_at: '2026-04-01T00:00:00Z',
            last_failed_at: null,
            wallet: {
              available_credits: 12,
              reserved_credits: 0,
              lifetime_granted_credits: 20,
              lifetime_consumed_credits: 8,
            },
            latest_renewal_event: null,
            has_attention: false,
          },
        ],
        page: 2,
        page_count: 2,
        page_size: 10,
        total: 2,
      });
      await secondPage.promise;
    });

    expect(await screen.findByText('Teacher One')).toBeInTheDocument();
  });

  test('grants creator customization entitlements from the admin console', async () => {
    const user = userEvent.setup();

    render(
      <SWRConfig
        value={{
          provider: () => new Map(),
        }}
      >
        <AdminBillingOperationsConsole />
      </SWRConfig>,
    );

    await user.click(
      screen.getByRole('tab', {
        name: 'module.billing.admin.tabs.entitlements',
      }),
    );
    await user.click(
      await screen.findByRole('button', {
        name: 'module.billing.admin.entitlements.actions.viewDetail',
      }),
    );

    expect(
      screen.getByLabelText(
        'module.billing.admin.entitlements.grant.fields.creatorMobile',
      ),
    ).toHaveValue('creator-2');

    await user.click(
      screen.getByRole('switch', {
        name: 'module.billing.admin.entitlements.grant.fields.custom_domain_enabled',
      }),
    );
    await user.click(
      screen.getByRole('switch', {
        name: 'module.billing.admin.entitlements.grant.fields.custom_payment_enabled',
      }),
    );
    await user.click(
      screen.getByRole('button', {
        name: 'module.billing.admin.entitlements.grant.submit',
      }),
    );

    await waitFor(() =>
      expect(mockGrantAdminBillingEntitlement).toHaveBeenCalledWith({
        creator_bid: 'creator-2',
        branding_enabled: true,
        custom_domain_enabled: true,
        custom_wechat_enabled: false,
        custom_payment_enabled: true,
        clear_draft: false,
      }),
    );
  });

  test('identifies the course owner by email when the site uses email login', async () => {
    // The overseas site signs teachers in with Google, so the dialog must ask
    // for an email address and send it lowercased.
    mockEnvState.loginMethodsEnabled = ['google'];
    mockEnvState.defaultLoginMethod = 'google';
    mockGrantAdminBillingEntitlement.mockResolvedValue({
      creator_bid: 'creator-9',
      branding_enabled: true,
      custom_domain_enabled: false,
      custom_wechat_enabled: false,
      custom_payment_enabled: false,
    });
    const user = userEvent.setup();

    render(
      <SWRConfig
        value={{
          provider: () => new Map(),
        }}
      >
        <AdminBillingOperationsConsole />
      </SWRConfig>,
    );

    await user.click(
      screen.getByRole('tab', {
        name: 'module.billing.admin.tabs.entitlements',
      }),
    );
    await user.click(
      await screen.findByRole('button', {
        name: 'module.billing.admin.entitlements.grant.open',
      }),
    );

    expect(
      screen.queryByLabelText(
        'module.billing.admin.entitlements.grant.fields.creatorMobile',
      ),
    ).not.toBeInTheDocument();
    const contactInput = screen.getByLabelText(
      'module.billing.admin.entitlements.grant.fields.creatorEmail',
    );
    expect(contactInput).toHaveAttribute(
      'placeholder',
      'module.billing.admin.entitlements.grant.creatorEmailPlaceholder',
    );

    await user.type(contactInput, 'Teacher@Example.COM');
    await user.click(
      screen.getByRole('switch', {
        name: 'module.billing.admin.entitlements.grant.fields.branding_enabled',
      }),
    );
    await user.click(
      screen.getByRole('button', {
        name: 'module.billing.admin.entitlements.grant.submit',
      }),
    );

    await waitFor(() =>
      expect(mockGrantAdminBillingEntitlement).toHaveBeenCalledWith({
        creator_mobile: 'teacher@example.com',
        branding_enabled: true,
        custom_domain_enabled: false,
        custom_wechat_enabled: false,
        custom_payment_enabled: false,
        clear_draft: false,
      }),
    );
  });

  test('keeps a contact draft until dialog follow-up writes succeed', async () => {
    mockGrantAdminBillingEntitlement.mockResolvedValue({
      creator_bid: 'creator-from-contact',
      branding_enabled: true,
      custom_domain_enabled: false,
      custom_wechat_enabled: false,
      custom_payment_enabled: false,
    });
    const pendingFollowUp = createDeferred<Record<string, never>>();
    mockUpdateAdminBillingConfigStatus.mockReturnValue(pendingFollowUp.promise);
    mockGetAdminBillingCustomizationDraft.mockResolvedValue({
      creator_mobile: '13800138000',
      branding_enabled: true,
      custom_domain_enabled: false,
      custom_wechat_enabled: false,
      custom_payment_enabled: false,
      config_status: 'pending',
      note: 'setup note before payment verification',
      branding: {
        logo_wide_url: '',
        logo_square_url: '',
        favicon_url: '',
        home_url: '',
      },
      domain: { host: '' },
      integrations: {
        wechat_oauth: { public_config: {}, secret_config: {} },
        stripe: { public_config: {}, secret_config: {} },
        alipay: { public_config: {}, secret_config: {} },
        wechatpay: { public_config: {}, secret_config: {} },
      },
    });
    const user = userEvent.setup();

    const { unmount } = render(
      <SWRConfig
        value={{
          provider: () => new Map(),
        }}
      >
        <AdminBillingOperationsConsole />
      </SWRConfig>,
    );

    await user.click(
      screen.getByRole('tab', {
        name: 'module.billing.admin.tabs.entitlements',
      }),
    );
    await user.click(
      await screen.findByRole('button', {
        name: 'module.billing.admin.entitlements.grant.open',
      }),
    );
    await user.type(
      screen.getByLabelText(
        'module.billing.admin.entitlements.grant.fields.creatorMobile',
      ),
      '13800138000',
    );
    await user.click(
      screen.getByRole('button', {
        name: 'module.billing.admin.entitlements.grant.submit',
      }),
    );

    await waitFor(() =>
      expect(mockGrantAdminBillingEntitlement).toHaveBeenCalledWith({
        creator_mobile: '13800138000',
        branding_enabled: true,
        custom_domain_enabled: false,
        custom_wechat_enabled: false,
        custom_payment_enabled: false,
        clear_draft: false,
      }),
    );
    await waitFor(() =>
      expect(mockUpdateAdminBillingConfigStatus).toHaveBeenCalled(),
    );
    expect(mockDeleteAdminBillingCustomizationDraft).not.toHaveBeenCalled();
    unmount();

    render(
      <SWRConfig
        value={{
          provider: () => new Map(),
        }}
      >
        <AdminBillingOperationsConsole />
      </SWRConfig>,
    );
    await user.click(
      screen.getByRole('tab', {
        name: 'module.billing.admin.tabs.entitlements',
      }),
    );
    await user.click(
      await screen.findByRole('button', {
        name: 'module.billing.admin.entitlements.grant.open',
      }),
    );
    await user.type(
      screen.getByLabelText(
        'module.billing.admin.entitlements.grant.fields.creatorMobile',
      ),
      '13800138000',
    );

    await waitFor(() =>
      expect(mockGetAdminBillingCustomizationDraft).toHaveBeenCalledWith(
        { creator_mobile: '13800138000' },
        { skipErrorToast: true },
      ),
    );
    expect(
      await screen.findByDisplayValue('setup note before payment verification'),
    ).toBeInTheDocument();
    pendingFollowUp.resolve({});
  });

  test('clears a completed contact grant draft under the contact', async () => {
    mockGrantAdminBillingEntitlement.mockResolvedValue({
      creator_bid: 'creator-from-contact',
      branding_enabled: false,
      custom_domain_enabled: false,
      custom_wechat_enabled: false,
      custom_payment_enabled: false,
    });
    const user = userEvent.setup();

    render(
      <SWRConfig
        value={{
          provider: () => new Map(),
        }}
      >
        <AdminBillingOperationsConsole />
      </SWRConfig>,
    );

    await user.click(
      screen.getByRole('tab', {
        name: 'module.billing.admin.tabs.entitlements',
      }),
    );
    await user.click(
      await screen.findByRole('button', {
        name: 'module.billing.admin.entitlements.grant.open',
      }),
    );
    await user.type(
      screen.getByLabelText(
        'module.billing.admin.entitlements.grant.fields.creatorMobile',
      ),
      '13800138000',
    );
    await user.click(
      screen.getByRole('button', {
        name: 'module.billing.admin.entitlements.grant.submit',
      }),
    );

    await waitFor(() =>
      expect(mockDeleteAdminBillingCustomizationDraft).toHaveBeenCalledWith({
        creator_mobile: '13800138000',
      }),
    );
    expect(mockDeleteAdminBillingCustomizationDraft).not.toHaveBeenCalledWith({
      creator_bid: 'creator-from-contact',
    });
  });

  test('retries a contact grant by deleting the original contact draft', async () => {
    mockGrantAdminBillingEntitlement.mockResolvedValue({
      creator_bid: 'creator-from-contact',
      branding_enabled: false,
      custom_domain_enabled: false,
      custom_wechat_enabled: false,
      custom_payment_enabled: false,
    });
    mockUpdateAdminBillingConfigStatus
      .mockRejectedValueOnce(new Error('note write failed'))
      .mockResolvedValue({});
    const user = userEvent.setup();

    render(
      <SWRConfig
        value={{
          provider: () => new Map(),
        }}
      >
        <AdminBillingOperationsConsole />
      </SWRConfig>,
    );

    await user.click(
      screen.getByRole('tab', {
        name: 'module.billing.admin.tabs.entitlements',
      }),
    );
    await user.click(
      await screen.findByRole('button', {
        name: 'module.billing.admin.entitlements.grant.open',
      }),
    );
    await user.type(
      screen.getByLabelText(
        'module.billing.admin.entitlements.grant.fields.creatorMobile',
      ),
      '13800138000',
    );
    await user.click(
      screen.getByRole('button', {
        name: 'module.billing.admin.entitlements.grant.submit',
      }),
    );

    await waitFor(() =>
      expect(mockUpdateAdminBillingConfigStatus).toHaveBeenCalled(),
    );
    expect(mockDeleteAdminBillingCustomizationDraft).not.toHaveBeenCalled();

    const retrySubmit = await screen.findByRole('button', {
      name: 'module.billing.admin.entitlements.grant.submit',
    });
    await waitFor(() => expect(retrySubmit).toBeEnabled());
    await user.click(retrySubmit);

    await waitFor(() =>
      expect(mockDeleteAdminBillingCustomizationDraft).toHaveBeenCalledWith({
        creator_mobile: '13800138000',
      }),
    );
    expect(mockDeleteAdminBillingCustomizationDraft).not.toHaveBeenCalledWith({
      creator_bid: 'creator-from-contact',
    });
  });

  test('rejects a malformed owner contact before calling the backend', async () => {
    mockEnvState.loginMethodsEnabled = ['google'];
    mockEnvState.defaultLoginMethod = 'google';
    const user = userEvent.setup();

    render(
      <SWRConfig
        value={{
          provider: () => new Map(),
        }}
      >
        <AdminBillingOperationsConsole />
      </SWRConfig>,
    );

    await user.click(
      screen.getByRole('tab', {
        name: 'module.billing.admin.tabs.entitlements',
      }),
    );
    await user.click(
      await screen.findByRole('button', {
        name: 'module.billing.admin.entitlements.grant.open',
      }),
    );

    await user.type(
      screen.getByLabelText(
        'module.billing.admin.entitlements.grant.fields.creatorEmail',
      ),
      'not-an-email',
    );
    await user.click(
      screen.getByRole('button', {
        name: 'module.billing.admin.entitlements.grant.submit',
      }),
    );

    expect(mockGrantAdminBillingEntitlement).not.toHaveBeenCalled();
    expect(mockToast).toHaveBeenCalledWith({
      'data-failure-category': 'input',
      title:
        'module.billing.admin.entitlements.grant.errors.creatorEmailInvalid',
      variant: 'destructive',
    });
  });

  test('saves and verifies both WeChat Pay public key and Alipay payment integrations', async () => {
    mockSaveAdminBillingCustomizationIntegration
      .mockResolvedValueOnce({
        integration_bid: 'integration-wx-1',
        provider: 'wechatpay',
        status: 'draft',
      })
      .mockResolvedValueOnce({
        integration_bid: 'integration-ali-1',
        provider: 'alipay',
        status: 'draft',
      });
    mockVerifyAdminBillingCustomizationIntegration
      .mockResolvedValueOnce({
        integration_bid: 'integration-wx-1',
        provider: 'wechatpay',
        status: 'verified',
      })
      .mockResolvedValueOnce({
        integration_bid: 'integration-ali-1',
        provider: 'alipay',
        status: 'verified',
      });
    const user = userEvent.setup();

    render(
      <SWRConfig
        value={{
          provider: () => new Map(),
        }}
      >
        <AdminBillingOperationsConsole />
      </SWRConfig>,
    );

    await user.click(
      screen.getByRole('tab', {
        name: 'module.billing.admin.tabs.entitlements',
      }),
    );
    await user.click(
      await screen.findByRole('button', {
        name: 'module.billing.admin.entitlements.actions.viewDetail',
      }),
    );

    await user.click(
      screen.getByRole('switch', {
        name: 'module.billing.admin.entitlements.grant.fields.custom_payment_enabled',
      }),
    );

    await user.click(
      screen.getByRole('checkbox', {
        name: 'module.billing.customization.providers.wechatpay',
      }),
    );
    await user.click(
      screen.getByRole('checkbox', {
        name: 'module.billing.customization.providers.alipay',
      }),
    );

    const appIdInputs = screen.getAllByLabelText('app_id');
    fireEvent.change(appIdInputs[0], { target: { value: 'wx-creator-app' } });
    fireEvent.change(screen.getByLabelText('mch_id'), {
      target: { value: '1900000001' },
    });
    fireEvent.change(screen.getByLabelText('merchant_serial_no'), {
      target: { value: 'SERIAL01' },
    });
    fireEvent.change(screen.getByLabelText('public_key_id'), {
      target: { value: 'PUB_KEY_ID_0001' },
    });
    fireEvent.change(screen.getByLabelText('api_v3_key'), {
      target: { value: 'a'.repeat(32) },
    });
    fireEvent.change(screen.getByLabelText('private_key'), {
      target: { value: 'wx-private-pem' },
    });
    fireEvent.change(screen.getByLabelText('public_key'), {
      target: { value: 'wx-public-pem' },
    });

    fireEvent.change(appIdInputs[1], {
      target: { value: '2021000000000001' },
    });
    fireEvent.change(screen.getByLabelText('app_private_key'), {
      target: { value: 'ali-priv' },
    });
    fireEvent.change(screen.getByLabelText('alipay_public_key'), {
      target: { value: 'ali-pub' },
    });

    await user.click(
      screen.getByRole('button', {
        name: 'module.billing.admin.entitlements.grant.submit',
      }),
    );

    await waitFor(() =>
      expect(
        mockVerifyAdminBillingCustomizationIntegration,
      ).toHaveBeenCalledTimes(2),
    );
    expect(
      mockSaveAdminBillingCustomizationIntegration,
    ).toHaveBeenNthCalledWith(1, {
      creator_bid: 'creator-2',
      provider: 'wechatpay',
      public_config: {
        app_id: 'wx-creator-app',
        mch_id: '1900000001',
        merchant_serial_no: 'SERIAL01',
        public_key_id: 'PUB_KEY_ID_0001',
      },
      secret_config: {
        api_v3_key: 'a'.repeat(32),
        private_key: 'wx-private-pem',
        public_key: 'wx-public-pem',
      },
    });
    expect(
      mockVerifyAdminBillingCustomizationIntegration,
    ).toHaveBeenNthCalledWith(1, {
      creator_bid: 'creator-2',
      provider: 'wechatpay',
      integration_bid: 'integration-wx-1',
    });
    expect(
      mockSaveAdminBillingCustomizationIntegration,
    ).toHaveBeenNthCalledWith(2, {
      creator_bid: 'creator-2',
      provider: 'alipay',
      public_config: {
        app_id: '2021000000000001',
      },
      secret_config: {
        app_private_key: 'ali-priv',
        alipay_public_key: 'ali-pub',
      },
    });
    expect(
      mockVerifyAdminBillingCustomizationIntegration,
    ).toHaveBeenNthCalledWith(2, {
      creator_bid: 'creator-2',
      provider: 'alipay',
      integration_bid: 'integration-ali-1',
    });
    expect(mockTrackEvent).toHaveBeenCalledWith(
      'operator_payment_integration_action_attempt',
      {
        surface: 'admin_billing_entitlements',
        provider: 'wechatpay',
        action: 'activate',
        is_create_flow: false,
      },
    );
    expect(mockTrackEvent).toHaveBeenCalledWith(
      'operator_payment_integration_action_result',
      {
        surface: 'admin_billing_entitlements',
        provider: 'wechatpay',
        action: 'activate',
        is_create_flow: false,
        outcome: 'success',
        error_category: 'none',
      },
    );
    expect(mockTrackEvent).toHaveBeenCalledWith(
      'operator_payment_integration_action_attempt',
      {
        surface: 'admin_billing_entitlements',
        provider: 'alipay',
        action: 'activate',
        is_create_flow: false,
      },
    );
    expect(mockTrackEvent).toHaveBeenCalledWith(
      'operator_payment_integration_action_result',
      {
        surface: 'admin_billing_entitlements',
        provider: 'alipay',
        action: 'activate',
        is_create_flow: false,
        outcome: 'success',
        error_category: 'none',
      },
    );
    const serializedTracking = JSON.stringify(mockTrackEvent.mock.calls);
    expect(serializedTracking).not.toContain('wx-private-pem');
    expect(serializedTracking).not.toContain('ali-priv');
    expect(serializedTracking).not.toContain('1900000001');
    expect(serializedTracking).not.toContain('creator-2');
  });

  test('keeps the dialog open and surfaces verification errors when payment credentials fail validation', async () => {
    mockSaveAdminBillingCustomizationIntegration.mockResolvedValueOnce({
      integration_bid: 'integration-ali-bad',
      provider: 'alipay',
      status: 'draft',
    });
    mockVerifyAdminBillingCustomizationIntegration.mockResolvedValueOnce({
      integration_bid: 'integration-ali-bad',
      provider: 'alipay',
      status: 'failed',
      last_error_message: 'Private key is not a valid PEM key',
    });
    const user = userEvent.setup();

    render(
      <SWRConfig
        value={{
          provider: () => new Map(),
        }}
      >
        <AdminBillingOperationsConsole />
      </SWRConfig>,
    );

    await user.click(
      screen.getByRole('tab', {
        name: 'module.billing.admin.tabs.entitlements',
      }),
    );
    await user.click(
      await screen.findByRole('button', {
        name: 'module.billing.admin.entitlements.actions.viewDetail',
      }),
    );

    await user.click(
      screen.getByRole('switch', {
        name: 'module.billing.admin.entitlements.grant.fields.custom_payment_enabled',
      }),
    );
    await user.click(
      screen.getByRole('checkbox', {
        name: 'module.billing.customization.providers.alipay',
      }),
    );
    fireEvent.change(screen.getByLabelText('app_id'), {
      target: { value: '2021000000000001' },
    });
    fireEvent.change(screen.getByLabelText('app_private_key'), {
      target: { value: 'bad-key' },
    });
    fireEvent.change(screen.getByLabelText('alipay_public_key'), {
      target: { value: 'bad-pub' },
    });

    await user.click(
      screen.getByRole('button', {
        name: 'module.billing.admin.entitlements.grant.submit',
      }),
    );

    await waitFor(() =>
      expect(mockToast).toHaveBeenCalledWith({
        'data-failure-category': 'input',
        title: 'Private key is not a valid PEM key',
        variant: 'destructive',
      }),
    );
    expect(
      screen.getByRole('button', {
        name: 'module.billing.admin.entitlements.grant.submit',
      }),
    ).toBeInTheDocument();
    expect(mockDeleteAdminBillingCustomizationDraft).not.toHaveBeenCalled();
    expect(mockTrackEvent).toHaveBeenCalledWith(
      'operator_payment_integration_action_result',
      {
        surface: 'admin_billing_entitlements',
        provider: 'alipay',
        action: 'activate',
        is_create_flow: false,
        outcome: 'failed',
        error_category: 'invalid_config',
      },
    );
    expect(JSON.stringify(mockTrackEvent.mock.calls)).not.toContain(
      'Private key is not a valid PEM key',
    );
  });

  test('disables deselected active providers, clears saved verification secrets, and isolates tracking failures', async () => {
    mockTrackEvent.mockImplementation(() => {
      throw new Error('analytics unavailable');
    });
    mockGetAdminBillingEntitlements.mockResolvedValue({
      items: [
        {
          creator_bid: 'creator-2',
          creator_mobile: '13800138002',
          creator_email: '',
          creator_nickname: 'Teacher Two',
          creator_identify: '13800138002',
          source_kind: 'snapshot',
          source_type: 'manual',
          source_bid: '',
          product_bid: '',
          product_name_key: '',
          effective_from: null,
          effective_to: null,
          feature_payload: {},
          branding_enabled: false,
          custom_domain_enabled: false,
          custom_wechat_enabled: false,
          custom_payment_enabled: true,
          priority_class: 'standard',
          analytics_tier: 'basic',
          support_tier: 'self_serve',
        },
      ],
      page: 1,
      page_size: 20,
      total: 1,
      page_count: 1,
    });
    mockGetAdminBillingCustomization.mockResolvedValue({
      enabled: true,
      creator_bid: 'creator-2',
      capabilities: {
        branding: false,
        custom_domain: false,
        custom_wechat: false,
        custom_payment: true,
      },
      branding: {
        logo_wide_url: '',
        logo_square_url: '',
        favicon_url: '',
        home_url: '',
      },
      domains: {
        creator_bid: 'creator-2',
        custom_domain_enabled: false,
        items: [],
      },
      integrations: [
        {
          integration_bid: 'int-wx-active',
          provider: 'wechatpay',
          status: 'verified',
          public_config: {
            app_id: 'wx-app-test',
            mch_id: 'mch-test',
            merchant_serial_no: 'SERIAL_TEST',
            public_key_id: 'PUB_KEY_ID_0001',
          },
          secret_configured: true,
          secret_configured_fields: [
            'api_v3_key',
            'platform_cert',
            'private_key',
            'public_key',
          ],
          callback_url: '',
        },
        {
          integration_bid: 'int-ali-active',
          provider: 'alipay',
          status: 'verified',
          public_config: {
            app_id: 'alipay-app-test',
          },
          secret_configured: true,
          secret_configured_fields: ['alipay_public_key', 'app_private_key'],
          callback_url: '',
        },
      ],
    });
    const user = userEvent.setup();

    render(
      <SWRConfig
        value={{
          provider: () => new Map(),
        }}
      >
        <AdminBillingOperationsConsole />
      </SWRConfig>,
    );

    await user.click(
      screen.getByRole('tab', {
        name: 'module.billing.admin.tabs.entitlements',
      }),
    );
    await user.click(
      await screen.findByRole('button', {
        name: 'module.billing.admin.entitlements.actions.viewDetail',
      }),
    );

    await waitFor(() =>
      expect(
        screen.getByRole('checkbox', {
          name: 'module.billing.customization.providers.alipay',
        }),
      ).toHaveAttribute('aria-checked', 'true'),
    );

    await user.click(
      screen.getByRole('checkbox', {
        name: 'module.billing.customization.providers.alipay',
      }),
    );
    await user.click(
      screen.getByRole('button', {
        name: 'module.billing.customization.actions.clear platform_cert',
      }),
    );
    await user.click(
      screen.getByRole('button', {
        name: 'module.billing.admin.entitlements.grant.submit',
      }),
    );

    await waitFor(() =>
      expect(
        mockDisableAdminBillingCustomizationIntegration,
      ).toHaveBeenCalledWith({
        creator_bid: 'creator-2',
        provider: 'alipay',
      }),
    );
    expect(
      mockDisableAdminBillingCustomizationIntegration,
    ).toHaveBeenCalledTimes(1);
    expect(mockSaveAdminBillingCustomizationIntegration).toHaveBeenCalledWith({
      creator_bid: 'creator-2',
      provider: 'wechatpay',
      public_config: {
        app_id: 'wx-app-test',
        mch_id: 'mch-test',
        merchant_serial_no: 'SERIAL_TEST',
        public_key_id: 'PUB_KEY_ID_0001',
      },
      secret_config: {},
      clear_secret_fields: ['platform_cert'],
    });
    expect(mockTrackEvent).toHaveBeenCalledWith(
      'operator_payment_integration_action_attempt',
      {
        surface: 'admin_billing_entitlements',
        provider: 'alipay',
        action: 'disable',
        is_create_flow: false,
      },
    );
    expect(mockTrackEvent).toHaveBeenCalledWith(
      'operator_payment_integration_action_result',
      {
        surface: 'admin_billing_entitlements',
        provider: 'alipay',
        action: 'disable',
        is_create_flow: false,
        outcome: 'success',
        error_category: 'none',
      },
    );
  });

  test('disables an active provider whose latest version failed and does not re-disable on retry', async () => {
    mockGetAdminBillingEntitlements.mockResolvedValue({
      items: [
        {
          creator_bid: 'creator-2',
          creator_mobile: '13800138002',
          creator_email: '',
          creator_nickname: 'Teacher Two',
          creator_identify: '13800138002',
          source_kind: 'snapshot',
          source_type: 'manual',
          source_bid: '',
          product_bid: '',
          product_name_key: '',
          effective_from: null,
          effective_to: null,
          feature_payload: {},
          branding_enabled: false,
          custom_domain_enabled: false,
          custom_wechat_enabled: false,
          custom_payment_enabled: true,
          priority_class: 'standard',
          analytics_tier: 'basic',
          support_tier: 'self_serve',
        },
      ],
      page: 1,
      page_size: 20,
      total: 1,
      page_count: 1,
    });
    mockGetAdminBillingCustomization.mockResolvedValue({
      enabled: true,
      creator_bid: 'creator-2',
      capabilities: {
        branding: false,
        custom_domain: false,
        custom_wechat: false,
        custom_payment: true,
      },
      branding: {
        logo_wide_url: '',
        logo_square_url: '',
        favicon_url: '',
        home_url: '',
      },
      domains: {
        creator_bid: 'creator-2',
        custom_domain_enabled: false,
        items: [],
      },
      integrations: [
        {
          integration_bid: 'int-ali-failed-newer',
          provider: 'alipay',
          status: 'failed',
          has_active_integration: true,
          public_config: {
            app_id: 'alipay-app-test',
          },
          secret_configured: true,
          secret_configured_fields: ['alipay_public_key', 'app_private_key'],
          callback_url: '',
        },
      ],
    });
    mockSaveAdminBillingCustomizationIntegration
      .mockResolvedValueOnce({
        integration_bid: 'int-wx-try-1',
        provider: 'wechatpay',
        status: 'draft',
      })
      .mockResolvedValueOnce({
        integration_bid: 'int-wx-try-2',
        provider: 'wechatpay',
        status: 'draft',
      });
    mockVerifyAdminBillingCustomizationIntegration
      .mockResolvedValueOnce({
        integration_bid: 'int-wx-try-1',
        provider: 'wechatpay',
        status: 'failed',
        last_error_message: 'WeChat Pay API v3 key must be 32 bytes',
      })
      .mockResolvedValueOnce({
        integration_bid: 'int-wx-try-2',
        provider: 'wechatpay',
        status: 'verified',
      });
    const user = userEvent.setup();

    render(
      <SWRConfig
        value={{
          provider: () => new Map(),
        }}
      >
        <AdminBillingOperationsConsole />
      </SWRConfig>,
    );

    await user.click(
      screen.getByRole('tab', {
        name: 'module.billing.admin.tabs.entitlements',
      }),
    );
    await user.click(
      await screen.findByRole('button', {
        name: 'module.billing.admin.entitlements.actions.viewDetail',
      }),
    );

    await waitFor(() =>
      expect(
        screen.getByRole('checkbox', {
          name: 'module.billing.customization.providers.alipay',
        }),
      ).toHaveAttribute('aria-checked', 'true'),
    );

    // Uncheck active-but-latest-failed Alipay and enter invalid WeChat Pay first.
    await user.click(
      screen.getByRole('checkbox', {
        name: 'module.billing.customization.providers.alipay',
      }),
    );
    await user.click(
      screen.getByRole('checkbox', {
        name: 'module.billing.customization.providers.wechatpay',
      }),
    );
    fireEvent.change(screen.getByLabelText('app_id'), {
      target: { value: 'wx-app-test' },
    });
    fireEvent.change(screen.getByLabelText('api_v3_key'), {
      target: { value: 'short' },
    });
    await user.click(
      screen.getByRole('button', {
        name: 'module.billing.admin.entitlements.grant.submit',
      }),
    );

    await waitFor(() =>
      expect(mockToast).toHaveBeenCalledWith({
        'data-failure-category': 'input',
        title: 'WeChat Pay API v3 key must be 32 bytes',
        variant: 'destructive',
      }),
    );
    expect(
      mockDisableAdminBillingCustomizationIntegration,
    ).toHaveBeenCalledTimes(1);
    expect(
      mockDisableAdminBillingCustomizationIntegration,
    ).toHaveBeenCalledWith({
      creator_bid: 'creator-2',
      provider: 'alipay',
    });

    // Fix WeChat Pay and retry without closing the dialog: Alipay must not be disabled again.
    fireEvent.change(screen.getByLabelText('api_v3_key'), {
      target: { value: 'a'.repeat(32) },
    });
    await user.click(
      screen.getByRole('button', {
        name: 'module.billing.admin.entitlements.grant.submit',
      }),
    );

    await waitFor(() =>
      expect(
        mockVerifyAdminBillingCustomizationIntegration,
      ).toHaveBeenCalledTimes(2),
    );
    expect(
      mockDisableAdminBillingCustomizationIntegration,
    ).toHaveBeenCalledTimes(1);
  });

  test('keeps disabled providers unchecked on reopen and preserves cleared_secret_fields across draft reload', async () => {
    mockGetAdminBillingEntitlements.mockResolvedValue({
      items: [
        {
          creator_bid: 'creator-2',
          creator_mobile: '13800138002',
          creator_email: '',
          creator_nickname: 'Teacher Two',
          creator_identify: '13800138002',
          source_kind: 'snapshot',
          source_type: 'manual',
          source_bid: '',
          product_bid: '',
          product_name_key: '',
          effective_from: null,
          effective_to: null,
          feature_payload: {},
          branding_enabled: false,
          custom_domain_enabled: false,
          custom_wechat_enabled: false,
          custom_payment_enabled: true,
          priority_class: 'standard',
          analytics_tier: 'basic',
          support_tier: 'self_serve',
        },
      ],
      page: 1,
      page_size: 20,
      total: 1,
      page_count: 1,
    });
    mockGetAdminBillingCustomization.mockResolvedValue({
      enabled: true,
      creator_bid: 'creator-2',
      capabilities: {
        branding: false,
        custom_domain: false,
        custom_wechat: false,
        custom_payment: true,
      },
      branding: {
        logo_wide_url: '',
        logo_square_url: '',
        favicon_url: '',
        home_url: '',
      },
      domains: {
        creator_bid: 'creator-2',
        custom_domain_enabled: false,
        items: [],
      },
      integrations: [
        {
          integration_bid: 'int-wx-active',
          provider: 'wechatpay',
          status: 'verified',
          has_active_integration: true,
          public_config: {
            app_id: 'wx-app-test',
            mch_id: 'mch-test',
            merchant_serial_no: 'SERIAL_TEST',
            public_key_id: 'PUB_KEY_ID_0001',
          },
          secret_configured: true,
          secret_configured_fields: [
            'api_v3_key',
            'platform_cert',
            'private_key',
            'public_key',
          ],
          callback_url: '',
        },
        {
          integration_bid: 'int-ali-disabled',
          provider: 'alipay',
          status: 'disabled',
          has_active_integration: false,
          public_config: {
            app_id: 'alipay-app-test',
          },
          secret_configured: true,
          secret_configured_fields: ['alipay_public_key', 'app_private_key'],
          callback_url: '',
        },
      ],
    });
    const user = userEvent.setup();

    const { unmount } = render(
      <SWRConfig
        value={{
          provider: () => new Map(),
        }}
      >
        <AdminBillingOperationsConsole />
      </SWRConfig>,
    );

    await user.click(
      screen.getByRole('tab', {
        name: 'module.billing.admin.tabs.entitlements',
      }),
    );
    await user.click(
      await screen.findByRole('button', {
        name: 'module.billing.admin.entitlements.actions.viewDetail',
      }),
    );

    await waitFor(() =>
      expect(
        screen.getByRole('checkbox', {
          name: 'module.billing.customization.providers.wechatpay',
        }),
      ).toHaveAttribute('aria-checked', 'true'),
    );
    expect(
      screen.getByRole('checkbox', {
        name: 'module.billing.customization.providers.alipay',
      }),
    ).toHaveAttribute('aria-checked', 'false');

    await user.click(
      screen.getByRole('button', {
        name: 'module.billing.admin.entitlements.grant.submit',
      }),
    );

    await waitFor(() =>
      expect(
        mockSaveAdminBillingCustomizationIntegration,
      ).toHaveBeenCalledTimes(1),
    );
    expect(mockSaveAdminBillingCustomizationIntegration).toHaveBeenCalledWith(
      expect.objectContaining({ provider: 'wechatpay' }),
    );
    unmount();

    // Reopen with an autosaved draft carrying cleared_secret_fields for WeChat Pay.
    mockSaveAdminBillingCustomizationIntegration.mockClear();
    mockVerifyAdminBillingCustomizationIntegration.mockClear();
    mockGetAdminBillingCustomizationDraft.mockResolvedValue({
      creator_mobile: '',
      branding_enabled: false,
      custom_domain_enabled: false,
      custom_wechat_enabled: false,
      custom_payment_enabled: true,
      config_status: 'in_progress',
      note: '',
      branding: {
        logo_wide_url: '',
        logo_square_url: '',
        favicon_url: '',
        home_url: '',
      },
      domain: { host: '' },
      integrations: {
        wechat_oauth: { public_config: {}, secret_config: {} },
        stripe: { public_config: {}, secret_config: {} },
        alipay: { public_config: {}, secret_config: {} },
        wechatpay: {
          public_config: {
            app_id: 'wx-app-test',
            mch_id: 'mch-test',
            merchant_serial_no: 'SERIAL_TEST',
            public_key_id: 'PUB_KEY_ID_0001',
          },
          secret_config: {},
          cleared_secret_fields: ['platform_cert'],
        },
      },
    });

    render(
      <SWRConfig
        value={{
          provider: () => new Map(),
        }}
      >
        <AdminBillingOperationsConsole />
      </SWRConfig>,
    );

    await user.click(
      screen.getByRole('tab', {
        name: 'module.billing.admin.tabs.entitlements',
      }),
    );
    await user.click(
      await screen.findByRole('button', {
        name: 'module.billing.admin.entitlements.actions.viewDetail',
      }),
    );

    await waitFor(() =>
      expect(
        screen.getByRole('checkbox', {
          name: 'module.billing.customization.providers.wechatpay',
        }),
      ).toHaveAttribute('aria-checked', 'true'),
    );
    expect(
      screen.getByRole('checkbox', {
        name: 'module.billing.customization.providers.alipay',
      }),
    ).toHaveAttribute('aria-checked', 'false');

    await user.click(
      screen.getByRole('button', {
        name: 'module.billing.admin.entitlements.grant.submit',
      }),
    );

    await waitFor(() =>
      expect(mockSaveAdminBillingCustomizationIntegration).toHaveBeenCalledWith(
        {
          creator_bid: 'creator-2',
          provider: 'wechatpay',
          public_config: {
            app_id: 'wx-app-test',
            mch_id: 'mch-test',
            merchant_serial_no: 'SERIAL_TEST',
            public_key_id: 'PUB_KEY_ID_0001',
          },
          secret_config: {},
          clear_secret_fields: ['platform_cert'],
        },
      ),
    );
  });

  test('tracks request_error outcomes for rejected activate and disable calls and preserves clear intent after erasing a replacement', async () => {
    mockGetAdminBillingEntitlements.mockResolvedValue({
      items: [
        {
          creator_bid: 'creator-2',
          creator_mobile: '13800138002',
          creator_email: '',
          creator_nickname: 'Teacher Two',
          creator_identify: '13800138002',
          source_kind: 'snapshot',
          source_type: 'manual',
          source_bid: '',
          product_bid: '',
          product_name_key: '',
          effective_from: null,
          effective_to: null,
          feature_payload: {},
          branding_enabled: false,
          custom_domain_enabled: false,
          custom_wechat_enabled: false,
          custom_payment_enabled: true,
          priority_class: 'standard',
          analytics_tier: 'basic',
          support_tier: 'self_serve',
        },
      ],
      page: 1,
      page_size: 20,
      total: 1,
      page_count: 1,
    });
    mockGetAdminBillingCustomization.mockResolvedValue({
      enabled: true,
      creator_bid: 'creator-2',
      capabilities: {
        branding: false,
        custom_domain: false,
        custom_wechat: false,
        custom_payment: true,
      },
      branding: {
        logo_wide_url: '',
        logo_square_url: '',
        favicon_url: '',
        home_url: '',
      },
      domains: {
        creator_bid: 'creator-2',
        custom_domain_enabled: false,
        items: [],
      },
      integrations: [
        {
          integration_bid: 'int-wx-active',
          provider: 'wechatpay',
          status: 'verified',
          has_active_integration: true,
          public_config: {
            app_id: 'wx-app-test',
            mch_id: 'mch-test',
            merchant_serial_no: 'SERIAL_TEST',
            public_key_id: 'PUB_KEY_ID_0001',
          },
          secret_configured: true,
          secret_configured_fields: [
            'api_v3_key',
            'platform_cert',
            'private_key',
            'public_key',
          ],
          callback_url: '',
        },
        {
          integration_bid: 'int-ali-failed-inactive',
          provider: 'alipay',
          status: 'failed',
          has_active_integration: false,
          public_config: {
            app_id: 'alipay-app-test',
          },
          secret_configured: true,
          secret_configured_fields: ['alipay_public_key', 'app_private_key'],
          callback_url: '',
        },
      ],
    });
    mockDisableAdminBillingCustomizationIntegration.mockRejectedValueOnce(
      new Error('network error'),
    );
    mockSaveAdminBillingCustomizationIntegration.mockRejectedValueOnce(
      new Error('timeout'),
    );
    const user = userEvent.setup();

    render(
      <SWRConfig
        value={{
          provider: () => new Map(),
        }}
      >
        <AdminBillingOperationsConsole />
      </SWRConfig>,
    );

    await user.click(
      screen.getByRole('tab', {
        name: 'module.billing.admin.tabs.entitlements',
      }),
    );
    await user.click(
      await screen.findByRole('button', {
        name: 'module.billing.admin.entitlements.actions.viewDetail',
      }),
    );

    await waitFor(() =>
      expect(
        screen.getByRole('checkbox', {
          name: 'module.billing.customization.providers.wechatpay',
        }),
      ).toHaveAttribute('aria-checked', 'true'),
    );
    // Inactive failed Alipay must remain unchecked on reopen.
    expect(
      screen.getByRole('checkbox', {
        name: 'module.billing.customization.providers.alipay',
      }),
    ).toHaveAttribute('aria-checked', 'false');

    // Clear platform_cert, type a replacement, then erase it: clear intent must remain.
    await user.click(
      screen.getByRole('button', {
        name: 'module.billing.customization.actions.clear platform_cert',
      }),
    );
    fireEvent.change(screen.getByLabelText('platform_cert'), {
      target: { value: 'temp-cert' },
    });
    fireEvent.change(screen.getByLabelText('platform_cert'), {
      target: { value: '' },
    });

    // Reject activate and verify request_error analytics + re-enabled submit.
    const submitButton = screen.getByRole('button', {
      name: 'module.billing.admin.entitlements.grant.submit',
    });
    await user.click(submitButton);

    await waitFor(() =>
      expect(mockTrackEvent).toHaveBeenCalledWith(
        'operator_payment_integration_action_result',
        {
          surface: 'admin_billing_entitlements',
          provider: 'wechatpay',
          action: 'activate',
          is_create_flow: false,
          outcome: 'failed',
          error_category: 'request_error',
        },
      ),
    );
    expect(mockSaveAdminBillingCustomizationIntegration).toHaveBeenCalledWith(
      expect.objectContaining({
        provider: 'wechatpay',
        clear_secret_fields: ['platform_cert'],
      }),
    );
    await waitFor(() => expect(submitButton).not.toBeDisabled());

    // Now uncheck WeChat Pay so disable rejects and emits disable request_error.
    mockTrackEvent.mockClear();
    await user.click(
      screen.getByRole('checkbox', {
        name: 'module.billing.customization.providers.wechatpay',
      }),
    );
    await user.click(submitButton);

    await waitFor(() =>
      expect(mockTrackEvent).toHaveBeenCalledWith(
        'operator_payment_integration_action_attempt',
        {
          surface: 'admin_billing_entitlements',
          provider: 'wechatpay',
          action: 'disable',
          is_create_flow: false,
        },
      ),
    );
    expect(mockTrackEvent).toHaveBeenCalledWith(
      'operator_payment_integration_action_result',
      {
        surface: 'admin_billing_entitlements',
        provider: 'wechatpay',
        action: 'disable',
        is_create_flow: false,
        outcome: 'failed',
        error_category: 'request_error',
      },
    );
    await waitFor(() => expect(submitButton).not.toBeDisabled());
  });

  test('does not disable active providers when initial customization hydration fails and custom payments stay enabled', async () => {
    mockGetAdminBillingEntitlements.mockResolvedValue({
      items: [
        {
          creator_bid: 'creator-2',
          creator_mobile: '13800138002',
          creator_email: '',
          creator_nickname: 'Teacher Two',
          creator_identify: '13800138002',
          source_kind: 'snapshot',
          source_type: 'manual',
          source_bid: '',
          product_bid: '',
          product_name_key: '',
          effective_from: null,
          effective_to: null,
          feature_payload: {},
          branding_enabled: false,
          custom_domain_enabled: false,
          custom_wechat_enabled: false,
          custom_payment_enabled: true,
          priority_class: 'standard',
          analytics_tier: 'basic',
          support_tier: 'self_serve',
        },
      ],
      page: 1,
      page_size: 20,
      total: 1,
      page_count: 1,
    });
    mockGetAdminBillingCustomization.mockRejectedValue(
      new Error('temporary hydration error'),
    );
    const user = userEvent.setup();

    render(
      <SWRConfig
        value={{
          provider: () => new Map(),
        }}
      >
        <AdminBillingOperationsConsole />
      </SWRConfig>,
    );

    await user.click(
      screen.getByRole('tab', {
        name: 'module.billing.admin.tabs.entitlements',
      }),
    );
    await user.click(
      await screen.findByRole('button', {
        name: 'module.billing.admin.entitlements.actions.viewDetail',
      }),
    );

    const submitButton = screen.getByRole('button', {
      name: 'module.billing.admin.entitlements.grant.submit',
    });
    await waitFor(() =>
      expect(mockGetAdminBillingCustomization).toHaveBeenCalledWith(
        { creator_bid: 'creator-2' },
        { skipErrorToast: true },
      ),
    );
    await waitFor(() => expect(submitButton).not.toBeDisabled());
    fireEvent.change(
      screen.getByLabelText(
        'module.billing.admin.entitlements.grant.fields.note',
      ),
      { target: { value: 'updated note after failed hydration' } },
    );
    await new Promise(resolve => window.setTimeout(resolve, 600));
    expect(mockSaveAdminBillingCustomizationDraft).not.toHaveBeenCalled();
    await user.click(submitButton);

    await waitFor(() =>
      expect(mockGrantAdminBillingEntitlement).toHaveBeenCalledTimes(1),
    );
    expect(
      mockDisableAdminBillingCustomizationIntegration,
    ).not.toHaveBeenCalled();
  });
});
