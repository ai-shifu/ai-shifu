import { act, renderHook } from '@testing-library/react';
import api from '@/api';
import { openBillingCheckoutUrl } from '@/lib/billing';
import type { BillingCheckoutTarget } from '@/lib/billing-checkout';
import {
  rememberStripeBillingOrderForAnalytics,
  rememberStripeCheckoutSession,
} from '@/lib/stripe-storage';
import type {
  BillingPlan,
  BillingSyncResult,
  BillingTopupProduct,
} from '@/types/billing';
import { useBillingCheckout } from './use-billing-checkout';

const mockTrackEvent = jest.fn();
const mockToast = jest.fn();
const mockPolling: {
  current: {
    open: boolean;
    billingOrderBid: string;
    onResolved?: (result: BillingSyncResult) => void | Promise<void>;
  } | null;
} = { current: null };

jest.mock('@/hooks/use-tracking', () => ({
  useTracking: () => ({ trackEvent: mockTrackEvent }),
}));

jest.mock('@/hooks/use-toast', () => ({
  toast: (...args: unknown[]) => mockToast(...args),
}));

jest.mock('@/hooks/use-billing-qr-polling', () => ({
  useBillingQrPolling: (options: (typeof mockPolling)['current']) => {
    mockPolling.current = options;
  },
}));

jest.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

jest.mock('@/api', () => ({
  __esModule: true,
  default: {
    checkoutBillingOrder: jest.fn(),
    checkoutBillingSubscription: jest.fn(),
    checkoutBillingTopup: jest.fn(),
    syncBillingOrder: jest.fn(),
  },
}));

jest.mock('@/lib/billing', () => ({
  ...jest.requireActual('@/lib/billing'),
  openBillingCheckoutUrl: jest.fn(),
}));

jest.mock('@/lib/stripe-storage', () => ({
  rememberStripeBillingOrderForAnalytics: jest.fn(),
  rememberStripeCheckoutSession: jest.fn(),
}));

const mockCheckoutOrder = api.checkoutBillingOrder as jest.Mock;
const mockCheckoutSubscription = api.checkoutBillingSubscription as jest.Mock;
const mockCheckoutTopup = api.checkoutBillingTopup as jest.Mock;
const mockSyncOrder = api.syncBillingOrder as jest.Mock;
const mockOpenCheckoutUrl = openBillingCheckoutUrl as jest.Mock;
const mockRememberOrder = rememberStripeBillingOrderForAnalytics as jest.Mock;
const mockRememberSession = rememberStripeCheckoutSession as jest.Mock;

const ATTEMPT = 'creator_billing_checkout_attempt';
const RESULT = 'creator_billing_checkout_result';
const STATUS = 'creator_billing_checkout_status';
const UNSUPPORTED_TOAST = {
  'data-failure-category': 'billing',
  title: 'module.billing.checkout.unsupported',
  variant: 'destructive',
};
const COMPLETED_TOAST = { title: 'module.billing.checkout.completed' };

const PLAN: BillingPlan = {
  product_bid: 'plan-1',
  product_code: 'creator-plan',
  product_type: 'plan',
  display_name: 'Plan',
  description: '',
  billing_interval: 'month',
  billing_interval_count: 1,
  currency: 'CNY',
  price_amount: 1000,
  credit_amount: 10,
  auto_renew_enabled: true,
};

const TOPUP: BillingTopupProduct = {
  product_bid: 'topup-1',
  product_code: 'creator-topup',
  product_type: 'topup',
  display_name: 'Top-up',
  description: '',
  currency: 'CNY',
  price_amount: 500,
  credit_amount: 5,
};

const STRIPE_PLAN: BillingCheckoutTarget = {
  kind: 'plan',
  product: PLAN,
  provider: 'stripe',
};
const WECHAT_PLAN: BillingCheckoutTarget = {
  kind: 'plan',
  product: PLAN,
  provider: 'wechatpay',
  action: 'preorder',
};
const ALIPAY_TOPUP: BillingCheckoutTarget = {
  kind: 'topup',
  product: TOPUP,
  provider: 'alipay',
};

function events(name: string): Array<Record<string, unknown>> {
  return mockTrackEvent.mock.calls
    .filter(call => call[0] === name)
    .map(call => call[1]);
}

function setup(options: { hasWaitingPlan?: boolean } = {}) {
  const refreshBillingData = jest.fn().mockResolvedValue(undefined);
  const view = renderHook(() =>
    useBillingCheckout({ refreshBillingData, ...options }),
  );
  return { ...view, refreshBillingData };
}

type Checkout = ReturnType<typeof setup>['result'];

async function confirm(result: Checkout, target: BillingCheckoutTarget) {
  act(() => {
    result.current.openCheckout(target);
    result.current.setCheckoutAgreed(true);
  });
  await act(async () => {
    await result.current.confirmCheckout();
  });
}

// Leaves the hook with an open WeChat Pay QR code for order-1.
async function openQrCheckout(result: Checkout) {
  mockCheckoutSubscription.mockResolvedValue({
    bill_order_bid: 'order-1',
    provider: 'wechatpay',
    payment_mode: 'subscription',
    status: 'pending',
    payable_amount: 900,
    payment_payload: { credential: { wx_pub_qr: 'https://qr.test/wechat' } },
  });
  await confirm(result, WECHAT_PLAN);
  mockTrackEvent.mockClear();
  mockToast.mockClear();
}

function expectConfirmationClosed(result: Checkout) {
  expect(result.current.checkoutTarget).toBeNull();
  expect(result.current.checkoutAgreed).toBe(false);
  expect(result.current.checkoutLoadingKey).toBe('');
  expect(result.current.stripeRedirect).toBeNull();
}

describe('useBillingCheckout', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockOpenCheckoutUrl.mockReset();
    mockPolling.current = null;
  });

  describe('choosing a product', () => {
    test('opening a checkout asks for the agreement again', () => {
      const { result } = setup();

      act(() => result.current.setCheckoutAgreed(true));
      act(() => result.current.openCheckout(ALIPAY_TOPUP));

      expect(result.current.checkoutTarget).toBe(ALIPAY_TOPUP);
      expect(result.current.checkoutAgreed).toBe(false);
    });

    test('closing the confirmation forgets the product and the agreement', () => {
      const { result } = setup();

      act(() => {
        result.current.openCheckout(ALIPAY_TOPUP);
        result.current.setCheckoutAgreed(true);
      });
      act(() => result.current.closeCheckout());

      expect(result.current.checkoutTarget).toBeNull();
      expect(result.current.checkoutAgreed).toBe(false);
    });

    test('confirming without a product does nothing', async () => {
      const { result } = setup();

      await act(async () => {
        await result.current.confirmCheckout();
      });

      expect(mockCheckoutSubscription).not.toHaveBeenCalled();
      expect(mockCheckoutTopup).not.toHaveBeenCalled();
      expect(mockTrackEvent).not.toHaveBeenCalled();
    });
  });

  describe('the checkout request', () => {
    test('a plan and a top-up go to their own endpoints with the QR channel of the provider', async () => {
      const { result } = setup();
      mockCheckoutSubscription.mockResolvedValue({
        bill_order_bid: 'order-1',
        provider: 'wechatpay',
        payment_mode: 'subscription',
        status: 'unsupported',
      });
      mockCheckoutTopup.mockResolvedValue({
        bill_order_bid: 'order-2',
        provider: 'alipay',
        payment_mode: 'one_time',
        status: 'unsupported',
      });

      await confirm(result, WECHAT_PLAN);
      await confirm(result, ALIPAY_TOPUP);

      expect(mockCheckoutSubscription).toHaveBeenCalledWith({
        action: 'preorder',
        channel: 'wx_pub_qr',
        payment_provider: 'wechatpay',
        product_bid: 'plan-1',
      });
      expect(mockCheckoutTopup).toHaveBeenCalledWith({
        channel: 'alipay_qr',
        payment_provider: 'alipay',
        product_bid: 'topup-1',
      });
      expect(events(ATTEMPT)).toEqual([
        {
          billing_market: 'domestic',
          product_type: 'plan',
          product_bid: 'plan-1',
          product_code: 'creator-plan',
          billing_interval: 'month',
          price_amount: 1000,
          currency: 'CNY',
          credit_amount: 10,
          payment_provider: 'wechatpay',
          payment_channel: 'wx_pub_qr',
          checkout_action: 'preorder',
          source_surface: 'billing_overview',
          source_tab: 'plans',
        },
        {
          billing_market: 'domestic',
          product_type: 'topup',
          product_bid: 'topup-1',
          product_code: 'creator-topup',
          billing_interval: 'one_time',
          price_amount: 500,
          currency: 'CNY',
          credit_amount: 5,
          payment_provider: 'alipay',
          payment_channel: 'alipay_qr',
          checkout_action: 'topup',
          source_surface: 'billing_overview',
          source_tab: 'topup',
        },
      ]);
    });

    test('the button that started the checkout is marked while the request runs', async () => {
      const { result } = setup();
      let finish: (value: unknown) => void = () => {};
      mockCheckoutSubscription.mockReturnValue(
        new Promise(resolve => {
          finish = resolve;
        }),
      );

      act(() => result.current.openCheckout(STRIPE_PLAN));
      let pending: Promise<void> = Promise.resolve();
      act(() => {
        pending = result.current.confirmCheckout();
      });

      expect(result.current.checkoutLoadingKey).toBe(
        'plan:stripe:plan-1:subscription',
      );
      expect(result.current.stripeRedirect).toEqual({ phase: 'creating' });

      await act(async () => {
        finish({
          bill_order_bid: 'order-1',
          provider: 'stripe',
          payment_mode: 'subscription',
          status: 'unsupported',
        });
        await pending;
      });

      expect(result.current.checkoutLoadingKey).toBe('');
    });

    test('an unsupported checkout fails and closes the confirmation', async () => {
      const { result, refreshBillingData } = setup();
      mockCheckoutSubscription.mockResolvedValue({
        bill_order_bid: 'order-1',
        provider: 'stripe',
        payment_mode: 'subscription',
        status: 'unsupported',
      });

      await confirm(result, STRIPE_PLAN);

      expect(events(RESULT)).toEqual([
        expect.objectContaining({
          outcome: 'failed',
          failure_category: 'unsupported',
          bill_order_bid: 'order-1',
          payment_provider: 'stripe',
        }),
      ]);
      expect(events(STATUS)).toEqual([]);
      expect(mockToast).toHaveBeenCalledWith(UNSUPPORTED_TOAST);
      expect(refreshBillingData).not.toHaveBeenCalled();
      expectConfirmationClosed(result);
    });

    test('a checkout that is paid at once succeeds and reloads the billing data', async () => {
      const { result, refreshBillingData } = setup();
      mockCheckoutTopup.mockResolvedValue({
        bill_order_bid: 'order-1',
        provider: 'alipay',
        payment_mode: 'one_time',
        status: 'paid',
      });

      await confirm(result, ALIPAY_TOPUP);

      expect(events(RESULT)).toEqual([
        expect.objectContaining({
          outcome: 'success',
          bill_order_bid: 'order-1',
        }),
      ]);
      expect(events(RESULT)[0]).not.toHaveProperty('failure_category');
      expect(refreshBillingData).toHaveBeenCalledTimes(1);
      expect(mockToast).toHaveBeenCalledWith(COMPLETED_TOAST);
      expect(result.current.qrCheckout).toBeNull();
      expectConfirmationClosed(result);
    });

    test('a rejected request fails without an order and keeps the confirmation open', async () => {
      const { result } = setup();
      mockCheckoutSubscription.mockRejectedValue(new Error('boom'));

      await confirm(result, STRIPE_PLAN);

      expect(events(RESULT)).toEqual([
        expect.objectContaining({
          outcome: 'failed',
          failure_category: 'checkout_request_failed',
        }),
      ]);
      expect(events(RESULT)[0]).not.toHaveProperty('bill_order_bid');
      expect(mockToast).toHaveBeenCalledWith(
        expect.objectContaining({ title: 'boom', variant: 'destructive' }),
      );
      expect(result.current.checkoutTarget).toBe(STRIPE_PLAN);
      expect(result.current.checkoutLoadingKey).toBe('');
      expect(result.current.stripeRedirect).toBeNull();
    });

    test('a provider without a payment step fails as unsupported', async () => {
      const { result } = setup();
      mockCheckoutSubscription.mockResolvedValue({
        bill_order_bid: 'order-1',
        provider: 'manual',
        payment_mode: 'subscription',
        status: 'pending',
      });

      await confirm(result, STRIPE_PLAN);

      expect(events(RESULT)).toEqual([
        expect.objectContaining({
          outcome: 'failed',
          failure_category: 'unsupported',
          payment_provider: 'manual',
        }),
      ]);
      expect(mockToast).toHaveBeenCalledWith(UNSUPPORTED_TOAST);
      expectConfirmationClosed(result);
    });
  });

  describe('a Stripe checkout', () => {
    test('opens the checkout page and can open it again', async () => {
      const { result } = setup();
      mockCheckoutSubscription.mockResolvedValue({
        bill_order_bid: 'order-1',
        provider: 'stripe',
        payment_mode: 'subscription',
        status: 'pending',
        redirect_url: 'https://stripe.test/pay',
        checkout_session_id: 'session-1',
      });

      await confirm(result, STRIPE_PLAN);

      expect(mockOpenCheckoutUrl).toHaveBeenCalledWith(
        'https://stripe.test/pay',
      );
      expect(mockRememberOrder).toHaveBeenCalledWith('order-1');
      expect(mockRememberSession).toHaveBeenCalledWith('session-1', 'order-1');
      expect(events(STATUS)).toEqual([
        expect.objectContaining({
          status: 'pending',
          bill_order_bid: 'order-1',
        }),
      ]);
      expect(events(RESULT)).toEqual([]);
      expect(result.current.checkoutTarget).toBeNull();
      expect(result.current.stripeRedirect).toEqual({
        phase: 'redirecting',
        retryUrl: 'https://stripe.test/pay',
      });

      act(() => result.current.retryStripeRedirect());

      expect(mockOpenCheckoutUrl).toHaveBeenCalledTimes(2);
      expect(mockOpenCheckoutUrl).toHaveBeenLastCalledWith(
        'https://stripe.test/pay',
      );
    });

    test('a session is remembered only when Stripe returned one', async () => {
      const { result } = setup();
      mockCheckoutSubscription.mockResolvedValue({
        bill_order_bid: 'order-1',
        provider: 'stripe',
        payment_mode: 'subscription',
        status: 'pending',
        redirect_url: 'https://stripe.test/pay',
      });

      await confirm(result, STRIPE_PLAN);

      expect(mockRememberOrder).toHaveBeenCalledWith('order-1');
      expect(mockRememberSession).not.toHaveBeenCalled();
    });

    test('a page that cannot be opened fails the redirect', async () => {
      const { result } = setup();
      mockCheckoutSubscription.mockResolvedValue({
        bill_order_bid: 'order-1',
        provider: 'stripe',
        payment_mode: 'subscription',
        status: 'pending',
        redirect_url: 'https://stripe.test/pay',
      });
      mockOpenCheckoutUrl.mockImplementation(() => {
        throw new Error('blocked');
      });

      await confirm(result, STRIPE_PLAN);

      expect(events(RESULT)).toEqual([
        expect.objectContaining({
          outcome: 'failed',
          failure_category: 'redirect_failed',
          bill_order_bid: 'order-1',
        }),
      ]);
      expect(result.current.stripeRedirect).toBeNull();
    });

    test('retrying does nothing before a checkout page exists', () => {
      const { result } = setup();

      act(() => result.current.retryStripeRedirect());

      expect(mockOpenCheckoutUrl).not.toHaveBeenCalled();
    });

    test('a missing checkout page fails and closes the confirmation', async () => {
      const { result } = setup();
      mockCheckoutSubscription.mockResolvedValue({
        bill_order_bid: 'order-1',
        provider: 'stripe',
        payment_mode: 'subscription',
        status: 'pending',
      });

      await confirm(result, STRIPE_PLAN);

      expect(events(RESULT)).toEqual([
        expect.objectContaining({
          outcome: 'failed',
          failure_category: 'missing_redirect',
          bill_order_bid: 'order-1',
        }),
      ]);
      expect(mockOpenCheckoutUrl).not.toHaveBeenCalled();
      expect(mockToast).toHaveBeenCalledWith(UNSUPPORTED_TOAST);
      expectConfirmationClosed(result);
    });

    test('a failed order reports one result, the payment failure', async () => {
      const { result } = setup();
      mockCheckoutSubscription.mockResolvedValue({
        bill_order_bid: 'order-1',
        provider: 'stripe',
        payment_mode: 'subscription',
        status: 'failed',
      });

      await confirm(result, STRIPE_PLAN);

      expect(events(RESULT)).toEqual([
        expect.objectContaining({
          outcome: 'failed',
          failure_category: 'payment_failed',
          bill_order_bid: 'order-1',
        }),
      ]);
      expect(mockToast).toHaveBeenCalledWith(UNSUPPORTED_TOAST);
      expectConfirmationClosed(result);
    });
  });

  describe('a native QR checkout', () => {
    test.each([
      [true, 'module.billing.checkout.upgradeWithPreorderDescription'],
      [false, 'module.billing.checkout.upgradeDescription'],
    ])(
      'the payment screen of an upgrade says whether a waiting plan moves (%s)',
      async (hasWaitingPlan, description) => {
        const { result } = setup({ hasWaitingPlan });
        mockCheckoutSubscription.mockResolvedValue({
          bill_order_bid: 'order-upgrade',
          provider: 'wechatpay',
          payment_mode: 'subscription',
          status: 'pending',
          payable_amount: 900,
          currency: 'CNY',
          expires_in_seconds: 300,
          // Nothing is deducted: the flag does not come from the offset.
          prepaid_offset_amount: 0,
          payment_payload: {
            credential: { wx_pub_qr: 'https://qr.test/wechat' },
          },
        });

        await confirm(result, { ...WECHAT_PLAN, action: 'upgrade_immediate' });

        expect(result.current.qrCheckout).toEqual(
          expect.objectContaining({
            billingOrderBid: 'order-upgrade',
            description,
          }),
        );
      },
    );

    test('shows the QR code of the order and starts watching it', async () => {
      const { result } = setup();
      mockCheckoutSubscription.mockResolvedValue({
        bill_order_bid: 'order-1',
        provider: 'wechatpay',
        payment_mode: 'subscription',
        status: 'pending',
        payable_amount: 900,
        currency: 'CNY',
        expires_in_seconds: 300,
        prepaid_offset_amount: 100,
        payment_payload: {
          credential: { wx_pub_qr: 'https://qr.test/wechat' },
        },
      });

      await confirm(result, WECHAT_PLAN);

      expect(result.current.qrCheckout).toEqual(
        expect.objectContaining({
          amountInMinor: 900,
          billingOrderBid: 'order-1',
          currency: 'CNY',
          description: 'module.billing.checkout.preorderDescription',
          expiresInSeconds: 300,
          prepaidOffsetAmount: 100,
          provider: 'wechatpay',
          qrUrl: 'https://qr.test/wechat',
          selectedChannel: 'wx_pub_qr',
        }),
      );
      expect(result.current.checkoutTarget).toBeNull();
      expect(result.current.stripeRedirect).toBeNull();
      expect(mockPolling.current).toEqual(
        expect.objectContaining({ open: true, billingOrderBid: 'order-1' }),
      );
      expect(events(STATUS)).toEqual([
        expect.objectContaining({
          status: 'pending',
          bill_order_bid: 'order-1',
          payment_channel: 'wx_pub_qr',
        }),
      ]);
      expect(events(RESULT)).toEqual([]);
    });

    test('the amount and currency fall back to the product', async () => {
      const { result } = setup();
      mockCheckoutTopup.mockResolvedValue({
        bill_order_bid: 'order-1',
        provider: 'alipay',
        payment_mode: 'one_time',
        status: 'pending',
        payment_payload: { credential: { alipay_qr: 'https://qr.test/ali' } },
      });

      await confirm(result, ALIPAY_TOPUP);

      expect(result.current.qrCheckout).toEqual(
        expect.objectContaining({
          amountInMinor: 500,
          currency: 'CNY',
          description: 'module.billing.checkout.topupDescription',
          prepaidOffsetAmount: 0,
          selectedChannel: 'alipay_qr',
        }),
      );
    });

    test('an order without a QR code is not final and keeps the confirmation open', async () => {
      const { result } = setup();
      mockCheckoutSubscription.mockResolvedValue({
        bill_order_bid: 'order-1',
        provider: 'wechatpay',
        payment_mode: 'subscription',
        status: 'pending',
        payment_payload: {},
      });

      await confirm(result, WECHAT_PLAN);

      expect(events(RESULT)).toEqual([]);
      expect(events(STATUS)).toEqual([
        expect.objectContaining({
          status: 'confirmation_failed',
          bill_order_bid: 'order-1',
          payment_channel: 'wx_pub_qr',
        }),
      ]);
      expect(mockToast).toHaveBeenCalledWith(UNSUPPORTED_TOAST);
      expect(result.current.qrCheckout).toBeNull();
      expect(result.current.checkoutTarget).toBe(WECHAT_PLAN);
      expect(result.current.checkoutLoadingKey).toBe('');
    });

    test('closing the QR code reloads the billing data', async () => {
      const { result, refreshBillingData } = setup();
      await openQrCheckout(result);
      act(() => result.current.setCheckoutAgreed(true));

      act(() => result.current.closeQrCheckout());

      expect(refreshBillingData).toHaveBeenCalledTimes(1);
      expect(result.current.qrCheckout).toBeNull();
      expect(result.current.checkoutAgreed).toBe(false);
      expect(mockPolling.current).toEqual(
        expect.objectContaining({ open: false, billingOrderBid: '' }),
      );
    });

    test('a paid order seen by the polling succeeds once and closes the QR code', async () => {
      const { result, refreshBillingData } = setup();
      await openQrCheckout(result);
      const paid = { bill_order_bid: 'order-1', status: 'paid' };

      await act(async () => {
        await mockPolling.current?.onResolved?.(paid as BillingSyncResult);
        await mockPolling.current?.onResolved?.(paid as BillingSyncResult);
      });

      expect(events(RESULT)).toEqual([
        expect.objectContaining({
          outcome: 'success',
          bill_order_bid: 'order-1',
          payment_channel: 'wx_pub_qr',
        }),
      ]);
      expect(refreshBillingData).toHaveBeenCalled();
      expect(result.current.qrCheckout).toBeNull();
    });

    test('an order the polling still sees as pending stays open', async () => {
      const { result, refreshBillingData } = setup();
      await openQrCheckout(result);

      await act(async () => {
        await mockPolling.current?.onResolved?.({
          bill_order_bid: 'order-1',
          status: 'pending',
        } as BillingSyncResult);
      });

      // The pending status of this order was reported when the QR code opened.
      expect(mockTrackEvent).not.toHaveBeenCalled();
      expect(refreshBillingData).toHaveBeenCalledTimes(1);
      expect(result.current.qrCheckout).not.toBeNull();
    });
  });

  describe('switching the QR channel', () => {
    test('does nothing without an open QR code', async () => {
      const { result } = setup();

      await act(async () => {
        await result.current.changeQrChannel('alipay_qr');
      });

      expect(mockSyncOrder).not.toHaveBeenCalled();
      expect(mockCheckoutOrder).not.toHaveBeenCalled();
    });

    test('an order that was paid meanwhile succeeds without a new QR code', async () => {
      const { result, refreshBillingData } = setup();
      await openQrCheckout(result);
      mockSyncOrder.mockResolvedValue({
        bill_order_bid: 'order-1',
        status: 'paid',
      });

      await act(async () => {
        await result.current.changeQrChannel('alipay_qr');
      });

      expect(mockSyncOrder).toHaveBeenCalledWith({ bill_order_bid: 'order-1' });
      expect(mockCheckoutOrder).not.toHaveBeenCalled();
      expect(events(RESULT)).toEqual([
        expect.objectContaining({
          outcome: 'success',
          bill_order_bid: 'order-1',
        }),
      ]);
      expect(refreshBillingData).toHaveBeenCalledTimes(1);
      expect(mockToast).toHaveBeenCalledWith(COMPLETED_TOAST);
      expect(result.current.qrCheckout).toBeNull();
      expect(result.current.checkoutLoadingKey).toBe('');
    });

    test('an order that timed out meanwhile closes the QR code without a result', async () => {
      const { result } = setup();
      await openQrCheckout(result);
      mockSyncOrder.mockResolvedValue({
        bill_order_bid: 'order-1',
        status: 'timeout',
      });

      await act(async () => {
        await result.current.changeQrChannel('alipay_qr');
      });

      expect(events(RESULT)).toEqual([]);
      expect(events(STATUS)).toEqual([
        expect.objectContaining({ status: 'confirmation_failed' }),
      ]);
      expect(mockToast).not.toHaveBeenCalled();
      expect(result.current.qrCheckout).toBeNull();
    });

    test('a pending order gets the QR code of the new channel', async () => {
      const { result } = setup();
      await openQrCheckout(result);
      mockSyncOrder.mockResolvedValue({
        bill_order_bid: 'order-1',
        status: 'pending',
      });
      mockCheckoutOrder.mockResolvedValue({
        bill_order_bid: 'order-1',
        provider: 'alipay',
        payment_mode: 'subscription',
        status: 'pending',
        expires_in_seconds: 120,
        payment_payload: { credential: { alipay_qr: 'https://qr.test/ali' } },
      });

      let pending: Promise<void> = Promise.resolve();
      act(() => {
        pending = result.current.changeQrChannel('alipay_qr');
      });
      expect(result.current.checkoutLoadingKey).toBe('qr:order-1:alipay_qr');
      await act(async () => {
        await pending;
      });

      expect(mockCheckoutOrder).toHaveBeenCalledWith({
        bill_order_bid: 'order-1',
        channel: 'alipay_qr',
      });
      expect(result.current.qrCheckout).toEqual(
        expect.objectContaining({
          billingOrderBid: 'order-1',
          expiresInSeconds: 120,
          provider: 'alipay',
          qrUrl: 'https://qr.test/ali',
          selectedChannel: 'alipay_qr',
          // What the order is for does not change with the channel.
          amountInMinor: 900,
          description: 'module.billing.checkout.preorderDescription',
        }),
      );
      // The order reported its pending status when the first QR code opened.
      expect(mockTrackEvent).not.toHaveBeenCalled();
      expect(result.current.checkoutLoadingKey).toBe('');
    });

    test('a channel that needs a new order follows and reports that order', async () => {
      const { result } = setup();
      await openQrCheckout(result);
      mockSyncOrder.mockResolvedValue({
        bill_order_bid: 'order-1',
        status: 'pending',
      });
      mockCheckoutOrder.mockResolvedValue({
        bill_order_bid: 'order-2',
        provider: 'alipay',
        payment_mode: 'subscription',
        status: 'pending',
        payment_payload: { credential: { alipay_qr: 'https://qr.test/ali' } },
      });

      await act(async () => {
        await result.current.changeQrChannel('alipay_qr');
      });

      expect(result.current.qrCheckout).toEqual(
        expect.objectContaining({
          billingOrderBid: 'order-2',
          selectedChannel: 'alipay_qr',
        }),
      );
      expect(mockPolling.current).toEqual(
        expect.objectContaining({ open: true, billingOrderBid: 'order-2' }),
      );
      expect(events(STATUS)).toEqual([
        expect.objectContaining({
          status: 'pending',
          bill_order_bid: 'order-2',
          payment_provider: 'alipay',
          payment_channel: 'alipay_qr',
        }),
      ]);
      expect(events(RESULT)).toEqual([]);
    });

    test('an order paid while the channel changes succeeds on the new channel', async () => {
      const { result, refreshBillingData } = setup();
      await openQrCheckout(result);
      mockSyncOrder.mockResolvedValue({
        bill_order_bid: 'order-1',
        status: 'pending',
      });
      mockCheckoutOrder.mockResolvedValue({
        bill_order_bid: 'order-1',
        provider: 'alipay',
        payment_mode: 'subscription',
        status: 'paid',
      });

      await act(async () => {
        await result.current.changeQrChannel('alipay_qr');
      });

      expect(events(RESULT)).toEqual([
        expect.objectContaining({
          outcome: 'success',
          bill_order_bid: 'order-1',
          payment_provider: 'alipay',
          payment_channel: 'alipay_qr',
        }),
      ]);
      expect(refreshBillingData).toHaveBeenCalledTimes(1);
      expect(mockToast).toHaveBeenCalledWith(COMPLETED_TOAST);
      expect(result.current.qrCheckout).toBeNull();
    });

    test.each<['failed' | 'unsupported', string]>([
      ['failed', 'payment_failed'],
      ['unsupported', 'unsupported'],
    ])(
      'a %s order fails and keeps the QR code that is shown',
      async (status, failureCategory) => {
        const { result } = setup();
        await openQrCheckout(result);
        mockSyncOrder.mockResolvedValue({
          bill_order_bid: 'order-1',
          status: 'pending',
        });
        mockCheckoutOrder.mockResolvedValue({
          bill_order_bid: 'order-1',
          provider: 'alipay',
          payment_mode: 'subscription',
          status,
        });

        await act(async () => {
          await result.current.changeQrChannel('alipay_qr');
        });

        expect(events(RESULT)).toEqual([
          expect.objectContaining({
            outcome: 'failed',
            failure_category: failureCategory,
            bill_order_bid: 'order-1',
            payment_channel: 'alipay_qr',
          }),
        ]);
        expect(mockToast).toHaveBeenCalledWith(UNSUPPORTED_TOAST);
        expect(result.current.qrCheckout).toEqual(
          expect.objectContaining({
            qrUrl: 'https://qr.test/wechat',
            selectedChannel: 'wx_pub_qr',
          }),
        );
      },
    );

    test('a failed sync is not final and keeps the QR code that is shown', async () => {
      const { result } = setup();
      await openQrCheckout(result);
      mockSyncOrder.mockRejectedValue(new Error('offline'));

      await act(async () => {
        await result.current.changeQrChannel('alipay_qr');
      });

      expect(events(RESULT)).toEqual([]);
      expect(events(STATUS)).toEqual([
        expect.objectContaining({
          status: 'confirmation_failed',
          bill_order_bid: 'order-1',
        }),
      ]);
      expect(mockToast).toHaveBeenCalledWith(
        expect.objectContaining({ title: 'offline', variant: 'destructive' }),
      );
      expect(result.current.qrCheckout).toEqual(
        expect.objectContaining({ selectedChannel: 'wx_pub_qr' }),
      );
      expect(result.current.checkoutLoadingKey).toBe('');
    });

    test('a result is reported once for an order, whoever sees it first', async () => {
      const { result } = setup();
      await openQrCheckout(result);
      mockSyncOrder.mockResolvedValue({
        bill_order_bid: 'order-1',
        status: 'paid',
      });
      const onResolved = mockPolling.current?.onResolved;

      await act(async () => {
        await result.current.changeQrChannel('alipay_qr');
      });
      await act(async () => {
        await onResolved?.({
          bill_order_bid: 'order-1',
          status: 'paid',
        } as BillingSyncResult);
      });

      expect(events(RESULT)).toHaveLength(1);
    });
  });

  test('a tracking failure does not change the checkout', async () => {
    const { result } = setup();
    mockTrackEvent.mockImplementation(() => {
      throw new Error('analytics down');
    });
    mockCheckoutSubscription.mockResolvedValue({
      bill_order_bid: 'order-1',
      provider: 'stripe',
      payment_mode: 'subscription',
      status: 'pending',
      redirect_url: 'https://stripe.test/pay',
    });

    await confirm(result, STRIPE_PLAN);

    expect(mockOpenCheckoutUrl).toHaveBeenCalledWith('https://stripe.test/pay');
    expect(result.current.stripeRedirect).toEqual({
      phase: 'redirecting',
      retryUrl: 'https://stripe.test/pay',
    });
  });
});
