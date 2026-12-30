import { act, renderHook } from '@testing-library/react';
import api from '@/api';
import { openBillingCheckoutUrl } from '@/lib/billing';
import type { BillingPlan, BillingTopupProduct } from '@/types/billing';
import { useGlobalBillingCheckout } from './use-global-billing-checkout';

// The pricing page covers the paths a user can reach in
// app/admin/billing/components/GlobalBillingPricing.test.tsx. This file
// covers what the page cannot reach or does not look at.

const mockTrackEvent = jest.fn();
const mockToast = jest.fn();

jest.mock('@/hooks/use-tracking', () => ({
  useTracking: () => ({ trackEvent: mockTrackEvent }),
}));

jest.mock('@/hooks/use-toast', () => ({
  toast: (...args: unknown[]) => mockToast(...args),
}));

jest.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

jest.mock('@/api', () => ({
  __esModule: true,
  default: {
    checkoutBillingSubscription: jest.fn(),
    checkoutBillingTopup: jest.fn(),
  },
}));

jest.mock('@/lib/billing', () => ({
  ...jest.requireActual('@/lib/billing'),
  openBillingCheckoutUrl: jest.fn(),
}));

jest.mock('@/lib/stripe-storage', () => ({
  rememberStripeBillingOrderForAnalytics: jest.fn(),
}));

const mockCheckoutSubscription = api.checkoutBillingSubscription as jest.Mock;
const mockCheckoutTopup = api.checkoutBillingTopup as jest.Mock;
const mockOpenCheckoutUrl = openBillingCheckoutUrl as jest.Mock;

const RESULT = 'creator_billing_checkout_result';

const PLAN: BillingPlan = {
  product_bid: 'plan-1',
  product_code: 'creator-global-growth-monthly',
  product_type: 'plan',
  display_name: 'Growth',
  description: '',
  billing_interval: 'month',
  billing_interval_count: 1,
  currency: 'USD',
  price_amount: 22900,
  credit_amount: 4000,
  auto_renew_enabled: true,
};

const CREDIT_PACK: BillingTopupProduct = {
  product_bid: 'pack-1',
  product_code: 'creator-global-credits-250',
  product_type: 'topup',
  display_name: 'Credits',
  description: '',
  currency: 'USD',
  price_amount: 2900,
  credit_amount: 250,
};

function events(name: string): Array<Record<string, unknown>> {
  return mockTrackEvent.mock.calls
    .filter(call => call[0] === name)
    .map(call => call[1]);
}

describe('useGlobalBillingCheckout', () => {
  beforeEach(() => {
    jest.clearAllMocks();
  });

  test('a plan checkout waits for the billing overview', async () => {
    const { result } = renderHook(() =>
      useGlobalBillingCheckout({ hasResolvedOverview: false }),
    );

    await act(async () => {
      await result.current.startCheckout({ product: PLAN, sourceTab: 'plans' });
    });

    expect(mockCheckoutSubscription).not.toHaveBeenCalled();
    expect(mockTrackEvent).not.toHaveBeenCalled();
    expect(mockToast).toHaveBeenCalledWith({
      title: 'common.core.requestFailed',
      variant: 'destructive',
    });
    expect(result.current.checkoutLoadingKey).toBe('');
    expect(result.current.stripeRedirect).toBeNull();
  });

  test('a credit pack checkout does not wait for the billing overview', async () => {
    const { result } = renderHook(() =>
      useGlobalBillingCheckout({ hasResolvedOverview: false }),
    );
    mockCheckoutTopup.mockResolvedValue({
      bill_order_bid: 'order-1',
      provider: 'stripe',
      payment_mode: 'one_time',
      status: 'pending',
      redirect_url: 'https://stripe.test/pack',
    });

    await act(async () => {
      await result.current.startCheckout({
        product: CREDIT_PACK,
        sourceTab: 'credit_packs',
      });
    });

    expect(mockCheckoutTopup).toHaveBeenCalledWith({
      payment_provider: 'stripe',
      product_bid: 'pack-1',
    });
    expect(mockOpenCheckoutUrl).toHaveBeenCalledWith(
      'https://stripe.test/pack',
    );
  });

  test('the button of the product is marked while the request runs', async () => {
    const { result } = renderHook(() =>
      useGlobalBillingCheckout({ hasResolvedOverview: true }),
    );
    mockCheckoutSubscription.mockReturnValue(new Promise(() => {}));

    act(() => {
      void result.current.startCheckout({ product: PLAN, sourceTab: 'plans' });
    });

    expect(result.current.checkoutLoadingKey).toBe('plan:plan-1');
    expect(result.current.stripeRedirect).toEqual({ phase: 'creating' });
  });

  test('a pending order without a checkout page fails as a missing redirect', async () => {
    const { result } = renderHook(() =>
      useGlobalBillingCheckout({ hasResolvedOverview: true }),
    );
    mockCheckoutSubscription.mockResolvedValue({
      bill_order_bid: 'order-1',
      provider: 'stripe',
      payment_mode: 'subscription',
      status: 'pending',
    });

    await act(async () => {
      await result.current.startCheckout({ product: PLAN, sourceTab: 'plans' });
    });

    expect(events(RESULT)).toEqual([
      expect.objectContaining({
        billing_market: 'global',
        outcome: 'failed',
        failure_category: 'missing_redirect',
        bill_order_bid: 'order-1',
      }),
    ]);
    expect(mockOpenCheckoutUrl).not.toHaveBeenCalled();
    expect(mockToast).toHaveBeenCalledWith({
      'data-failure-category': 'billing',
      title: 'module.billing.checkout.unsupported',
      variant: 'destructive',
    });
    expect(result.current.stripeRedirect).toBeNull();
    expect(result.current.checkoutLoadingKey).toBe('');
  });

  test('the checkout page can be opened again once it exists', async () => {
    const { result } = renderHook(() =>
      useGlobalBillingCheckout({ hasResolvedOverview: true }),
    );
    mockCheckoutSubscription.mockResolvedValue({
      bill_order_bid: 'order-1',
      provider: 'stripe',
      payment_mode: 'subscription',
      status: 'pending',
      redirect_url: 'https://stripe.test/plan',
    });

    act(() => result.current.retryStripeRedirect());
    expect(mockOpenCheckoutUrl).not.toHaveBeenCalled();

    await act(async () => {
      await result.current.startCheckout({
        product: PLAN,
        sourceTab: 'plans',
        checkoutAction: 'upgrade_immediate',
      });
    });
    act(() => result.current.retryStripeRedirect());

    expect(mockCheckoutSubscription).toHaveBeenCalledWith({
      action: 'upgrade_immediate',
      payment_provider: 'stripe',
      product_bid: 'plan-1',
    });
    expect(mockOpenCheckoutUrl).toHaveBeenCalledTimes(2);
    expect(mockOpenCheckoutUrl).toHaveBeenLastCalledWith(
      'https://stripe.test/plan',
    );
  });
});
