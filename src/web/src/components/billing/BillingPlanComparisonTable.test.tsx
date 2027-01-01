import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import type {
  BillingPlan,
  BillingProvider,
  BillingSubscription,
} from '@/types/billing';
import {
  BillingPlanComparisonTable,
  type BillingPlanComparisonTableProps,
} from './BillingPlanComparisonTable';

jest.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string) => key,
    i18n: { language: 'en-US' },
  }),
}));

jest.mock('@/components/ui/Button', () => ({
  __esModule: true,
  Button: ({
    variant,
    ...props
  }: React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: string }) => (
    <button
      data-variant={variant}
      {...props}
    />
  ),
}));

jest.mock('@/components/ui/Tooltip', () => ({
  __esModule: true,
  TooltipProvider: ({ children }: { children: React.ReactNode }) => (
    <>{children}</>
  ),
  Tooltip: ({ children }: { children: React.ReactNode }) => (
    <span data-tooltip-root=''>{children}</span>
  ),
  TooltipTrigger: ({ children }: { children: React.ReactNode }) => (
    <>{children}</>
  ),
  TooltipContent: ({ children }: { children: React.ReactNode }) => (
    <span role='tooltip'>{children}</span>
  ),
}));

const ACTIONS = 'module.billing.package.actions';
const SUBSCRIBE = `${ACTIONS}.subscribeNow`;
const UPGRADE = `${ACTIONS}.upgradeNow`;
const RENEW = `${ACTIONS}.preorderRenewal`;
const DOWNGRADE = `${ACTIONS}.preorderDowngrade`;
const UNSUPPORTED_TOOLTIP = `${ACTIONS}.preorderProviderUnsupportedTooltip`;
const PROCESSING = 'module.billing.catalog.actions.processing';

const NOW = new Date('2026-06-15T04:00:00Z');
const DAY_MS = 24 * 60 * 60 * 1000;

function daysFromNow(days: number): string {
  return new Date(NOW.getTime() + days * DAY_MS).toISOString();
}

function plan(bid: string, overrides: Partial<BillingPlan> = {}): BillingPlan {
  return {
    product_bid: bid,
    product_code: `code-${bid}`,
    product_type: 'plan',
    display_name: `title-${bid}`,
    description: '',
    billing_interval: 'month',
    billing_interval_count: 1,
    currency: 'CNY',
    price_amount: 1000,
    credit_amount: 10,
    auto_renew_enabled: true,
    ...overrides,
  };
}

const LITE = plan('lite', { plan_tier: 10 });
const PRO = plan('pro', { plan_tier: 20 });
const MAX = plan('max', {
  plan_tier: 30,
  billing_interval: 'year',
});
const PLANS = [LITE, PRO, MAX];

function subscription(
  overrides: Partial<BillingSubscription> = {},
): BillingSubscription {
  return {
    subscription_bid: 'sub-1',
    product_bid: PRO.product_bid,
    product_code: PRO.product_code,
    status: 'active',
    billing_provider: 'wechatpay',
    current_period_start_at: daysFromNow(-20),
    current_period_end_at: daysFromNow(10),
    grace_period_end_at: null,
    cancel_at_period_end: false,
    next_product_bid: null,
    last_renewed_at: null,
    last_failed_at: null,
    ...overrides,
  };
}

type Providers = Partial<Record<'stripe' | 'alipay' | 'wechatpay', boolean>>;

type Scenario = {
  plans?: BillingPlan[];
  orderedPlans?: BillingPlan[];
  currentPlan?: BillingPlan | null;
  subscription?: BillingSubscription | null;
  isTrialCurrentPlan?: boolean;
  available?: Providers;
  checkoutLoadingKey?: string;
};

type Tone = 'primary' | 'current' | 'muted';
type Checkout = [provider: BillingProvider, action?: string];

type Observed = {
  label: string;
  disabled: boolean;
  tone: Tone;
  tooltip: string | null;
  checkout: Checkout | null;
};

// A subscriber is on PRO through WeChat Pay unless the scenario says otherwise.
function subscriber(overrides: Scenario = {}): Scenario {
  return {
    currentPlan: PRO,
    subscription: subscription(),
    available: { wechatpay: true },
    ...overrides,
  };
}

function observe(scenario: Scenario): Record<string, Observed> {
  const plans = scenario.plans ?? PLANS;
  const onSelectPlanCheckout = jest.fn();
  const props: BillingPlanComparisonTableProps = {
    trialOffer: null,
    paidPlans: plans,
    orderedPlans: scenario.orderedPlans ?? plans,
    currentPlan: scenario.currentPlan ?? null,
    currentSubscription: scenario.subscription ?? null,
    hasActiveSubscription: Boolean(scenario.subscription),
    isTrialCurrentPlan: Boolean(scenario.isTrialCurrentPlan),
    renderFreeColumn: false,
    checkoutLoadingKey: scenario.checkoutLoadingKey ?? '',
    stripeAvailable: Boolean(scenario.available?.stripe),
    alipayAvailable: Boolean(scenario.available?.alipay),
    wechatpayAvailable: Boolean(scenario.available?.wechatpay),
    onSelectPlanCheckout,
  };
  const { unmount } = render(<BillingPlanComparisonTable {...props} />);

  const observed: Record<string, Observed> = {};
  plans.forEach(item => {
    const button = screen.getByTestId(
      `billing-plan-card-${item.product_bid}-action`,
    ) as HTMLButtonElement;
    const variant = button.getAttribute('data-variant');
    const tone: Tone =
      variant === 'secondary'
        ? 'muted'
        : button.className.includes('disabled:opacity-100')
          ? 'current'
          : 'primary';
    const tooltip =
      button.closest('[data-tooltip-root]')?.querySelector('[role="tooltip"]')
        ?.textContent ?? null;

    onSelectPlanCheckout.mockClear();
    fireEvent.click(button);
    const call = onSelectPlanCheckout.mock.calls[0] as
      | [BillingPlan, BillingProvider, string | undefined]
      | undefined;
    if (call) {
      expect(call[0]).toBe(item);
    }

    observed[item.product_bid] = {
      label: button.textContent ?? '',
      disabled: button.disabled,
      tone,
      tooltip,
      checkout: call ? [call[1], call[2]] : null,
    };
  });
  unmount();
  return observed;
}

function open(
  label: string,
  provider: BillingProvider,
  action?: string,
): Observed {
  return {
    label,
    disabled: false,
    tone: 'primary',
    tooltip: null,
    checkout: [provider, action],
  };
}

function closed(
  label: string,
  tone: Tone,
  tooltip: string | null = null,
): Observed {
  return { label, disabled: true, tone, tooltip, checkout: null };
}

describe('BillingPlanComparisonTable plan actions', () => {
  beforeEach(() => {
    jest.useFakeTimers();
    jest.setSystemTime(NOW);
  });

  afterEach(() => {
    jest.useRealTimers();
  });

  describe('without an active subscription', () => {
    test.each<[string, Providers, BillingProvider]>([
      [
        'Stripe first',
        { stripe: true, alipay: true, wechatpay: true },
        'stripe',
      ],
      ['then Alipay', { alipay: true, wechatpay: true }, 'alipay'],
      ['then WeChat Pay', { wechatpay: true }, 'wechatpay'],
    ])('every plan can be subscribed, %s', (_name, available, provider) => {
      expect(observe({ available })).toEqual({
        lite: open(SUBSCRIBE, provider),
        pro: open(SUBSCRIBE, provider),
        max: open(SUBSCRIBE, provider),
      });
    });

    test('no plan can be subscribed without a payment provider', () => {
      expect(observe({ available: {} })).toEqual({
        lite: closed(SUBSCRIBE, 'primary'),
        pro: closed(SUBSCRIBE, 'primary'),
        max: closed(SUBSCRIBE, 'primary'),
      });
    });

    test('a pending preorder on an inactive subscription is ignored', () => {
      expect(
        observe({
          available: { stripe: true },
          subscription: null,
          currentPlan: null,
        }),
      ).toEqual({
        lite: open(SUBSCRIBE, 'stripe'),
        pro: open(SUBSCRIBE, 'stripe'),
        max: open(SUBSCRIBE, 'stripe'),
      });
    });
  });

  describe('with an active subscription', () => {
    test.each<BillingProvider>(['alipay', 'wechatpay'])(
      'a %s subscriber preorders a lower or the same plan and upgrades to a higher one',
      provider => {
        expect(
          observe(
            subscriber({
              subscription: subscription({ billing_provider: provider }),
              available: { stripe: true, [provider]: true },
            }),
          ),
        ).toEqual({
          lite: open(DOWNGRADE, provider, 'preorder'),
          pro: open(RENEW, provider, 'preorder'),
          max: open(UPGRADE, provider, 'upgrade_immediate'),
        });
      },
    );

    test('a Stripe subscriber can upgrade but not preorder', () => {
      expect(
        observe(
          subscriber({
            subscription: subscription({ billing_provider: 'stripe' }),
            available: { stripe: true, wechatpay: true },
          }),
        ),
      ).toEqual({
        lite: closed(DOWNGRADE, 'muted', UNSUPPORTED_TOOLTIP),
        pro: closed(RENEW, 'muted', UNSUPPORTED_TOOLTIP),
        max: open(UPGRADE, 'stripe', 'upgrade_immediate'),
      });
    });

    test('nothing is offered when the provider of the subscription is unavailable', () => {
      expect(
        observe(
          subscriber({
            subscription: subscription({ billing_provider: 'alipay' }),
            available: { stripe: true, wechatpay: true },
          }),
        ),
      ).toEqual({
        lite: closed(DOWNGRADE, 'muted', UNSUPPORTED_TOOLTIP),
        pro: closed(RENEW, 'muted', UNSUPPORTED_TOOLTIP),
        max: closed(UPGRADE, 'primary'),
      });
    });

    test('a Stripe subscriber cannot upgrade while Stripe is unavailable', () => {
      expect(
        observe(
          subscriber({
            subscription: subscription({ billing_provider: 'stripe' }),
            available: { alipay: true, wechatpay: true },
          }),
        ),
      ).toEqual({
        lite: closed(DOWNGRADE, 'muted', UNSUPPORTED_TOOLTIP),
        pro: closed(RENEW, 'muted', UNSUPPORTED_TOOLTIP),
        max: closed(UPGRADE, 'primary'),
      });
    });

    test.each<[string, Providers, BillingProvider]>([
      ['Alipay first', { alipay: true, wechatpay: true }, 'alipay'],
      ['then WeChat Pay', { stripe: true, wechatpay: true }, 'wechatpay'],
    ])(
      'a manually granted subscriber stacks plans with a native provider, %s',
      (_name, available, provider) => {
        const observed = observe(
          subscriber({
            subscription: subscription({ billing_provider: 'manual' }),
            available,
          }),
        );

        expect(observed.lite).toEqual(open(DOWNGRADE, provider, 'preorder'));
        expect(observed.pro).toEqual(open(RENEW, provider, 'preorder'));
      },
    );

    test('a manually granted subscriber upgrades with the first available provider', () => {
      expect(
        observe(
          subscriber({
            subscription: subscription({ billing_provider: 'manual' }),
            available: { alipay: true, wechatpay: true },
          }),
        ).max,
      ).toEqual(open(UPGRADE, 'alipay', 'upgrade_immediate'));
      expect(
        observe(
          subscriber({
            subscription: subscription({ billing_provider: 'manual' }),
            available: { stripe: true, wechatpay: true },
          }),
        ).max,
      ).toEqual(open(UPGRADE, 'stripe', 'upgrade_immediate'));
    });

    test('a manually granted subscriber cannot stack a plan through Stripe', () => {
      expect(
        observe(
          subscriber({
            subscription: subscription({ billing_provider: 'manual' }),
            available: { stripe: true },
          }),
        ),
      ).toEqual({
        lite: closed(DOWNGRADE, 'muted', UNSUPPORTED_TOOLTIP),
        pro: closed(RENEW, 'muted', UNSUPPORTED_TOOLTIP),
        max: open(UPGRADE, 'stripe', 'upgrade_immediate'),
      });
    });

    test('a manually granted subscriber cannot upgrade without a provider', () => {
      expect(
        observe(
          subscriber({
            subscription: subscription({ billing_provider: 'manual' }),
            available: {},
          }),
        ).max,
      ).toEqual(closed(UPGRADE, 'primary'));
    });

    test('a trial subscriber upgrades to every plan with the first available provider', () => {
      expect(
        observe({
          currentPlan: null,
          subscription: subscription({
            billing_provider: 'manual',
            product_bid: 'trial',
            product_code: 'trial',
          }),
          isTrialCurrentPlan: true,
          available: { stripe: true, wechatpay: true },
        }),
      ).toEqual({
        lite: open(UPGRADE, 'stripe', 'upgrade_immediate'),
        pro: open(UPGRADE, 'stripe', 'upgrade_immediate'),
        max: open(UPGRADE, 'stripe', 'upgrade_immediate'),
      });
    });

    test('a trial on a paid provider still upgrades with the first available provider', () => {
      expect(
        observe(
          subscriber({
            currentPlan: null,
            isTrialCurrentPlan: true,
            available: { stripe: true, wechatpay: true },
          }),
        ).max,
      ).toEqual(open(UPGRADE, 'stripe', 'upgrade_immediate'));
    });

    test.each<[string, Providers, BillingProvider]>([
      [
        'Alipay first',
        { stripe: true, alipay: true, wechatpay: true },
        'alipay',
      ],
      ['then WeChat Pay', { stripe: true, wechatpay: true }, 'wechatpay'],
    ])(
      'a retired Ping++ subscriber continues with a native provider, %s',
      (_name, available, provider) => {
        expect(
          observe(
            subscriber({
              subscription: subscription({ billing_provider: 'pingxx' }),
              available,
            }),
          ),
        ).toEqual({
          lite: open(DOWNGRADE, provider, 'preorder'),
          pro: open(RENEW, provider, 'preorder'),
          max: open(UPGRADE, provider, 'upgrade_immediate'),
        });
      },
    );

    test('a retired Ping++ subscriber is never moved to Stripe', () => {
      expect(
        observe(
          subscriber({
            subscription: subscription({ billing_provider: 'pingxx' }),
            available: { stripe: true },
          }),
        ),
      ).toEqual({
        lite: closed(DOWNGRADE, 'muted', UNSUPPORTED_TOOLTIP),
        pro: closed(RENEW, 'muted', UNSUPPORTED_TOOLTIP),
        max: closed(UPGRADE, 'primary'),
      });
    });
  });

  describe('plan tiers', () => {
    test('the tier number decides, not the position in the catalog', () => {
      const first = plan('first', { plan_tier: 30 });
      const second = plan('second', { plan_tier: 20 });
      const third = plan('third', { plan_tier: 10 });

      expect(
        observe(
          subscriber({
            plans: [first, second, third],
            currentPlan: second,
            subscription: subscription({ product_bid: 'second' }),
          }),
        ),
      ).toEqual({
        first: open(UPGRADE, 'wechatpay', 'upgrade_immediate'),
        second: open(RENEW, 'wechatpay', 'preorder'),
        third: open(DOWNGRADE, 'wechatpay', 'preorder'),
      });
    });

    test('plans without a tier number rank by their position in the catalog', () => {
      const first = plan('first');
      const second = plan('second');
      const third = plan('third');

      expect(
        observe(
          subscriber({
            plans: [first, second, third],
            currentPlan: second,
            subscription: subscription({ product_bid: 'second' }),
          }),
        ),
      ).toEqual({
        first: open(DOWNGRADE, 'wechatpay', 'preorder'),
        second: open(RENEW, 'wechatpay', 'preorder'),
        third: open(UPGRADE, 'wechatpay', 'upgrade_immediate'),
      });
    });

    test('another plan of the same tier is a preorder, not an upgrade', () => {
      const proYearly = plan('pro-yearly', {
        plan_tier: 20,
        billing_interval: 'year',
      });

      expect(
        observe(subscriber({ plans: [LITE, PRO, proYearly] }))['pro-yearly'],
      ).toEqual(open(DOWNGRADE, 'wechatpay', 'preorder'));
    });

    test('a plan whose tier cannot be compared is offered as an upgrade', () => {
      const unranked = plan('unranked');

      expect(
        observe(
          subscriber({
            plans: [LITE, PRO, unranked],
            orderedPlans: [LITE, PRO],
          }),
        ).unranked,
      ).toEqual(open(UPGRADE, 'wechatpay', 'upgrade_immediate'));
    });
  });

  describe('however far the paid period reaches', () => {
    test.each<[string, BillingPlan, number]>([
      ['a monthly plan paid 10 days ahead', PRO, 10],
      ['a monthly plan paid 45 days ahead', PRO, 45],
      ['a yearly plan paid 400 days ahead', MAX, 400],
      [
        'a 7-day plan paid 10 days ahead',
        plan('week', {
          plan_tier: 5,
          billing_interval: 'day',
          billing_interval_count: 7,
        }),
        10,
      ],
    ])('%s can be stacked again', (_name, current, daysAhead) => {
      expect(
        observe(
          subscriber({
            plans: [current],
            currentPlan: current,
            subscription: subscription({
              product_bid: current.product_bid,
              current_period_end_at: daysFromNow(daysAhead),
            }),
          }),
        )[current.product_bid],
      ).toEqual(open(RENEW, 'wechatpay', 'preorder'));
    });

    test.each<[string, string | null]>([
      ['no period end', null],
      ['an unreadable period end', 'not a date'],
    ])('the current plan can be stacked with %s', (_name, periodEnd) => {
      expect(
        observe(
          subscriber({
            subscription: subscription({ current_period_end_at: periodEnd }),
          }),
        ).pro,
      ).toEqual(open(RENEW, 'wechatpay', 'preorder'));
    });

    test('a Stripe subscriber still cannot stack the current plan', () => {
      expect(
        observe(
          subscriber({
            subscription: subscription({
              billing_provider: 'stripe',
              current_period_end_at: daysFromNow(45),
            }),
            available: { stripe: true },
          }),
        ).pro,
      ).toEqual(closed(RENEW, 'muted', UNSUPPORTED_TOOLTIP));
    });
  });

  describe('with a plan already waiting', () => {
    test.each<[string, string]>([
      ['a lower plan', 'lite'],
      ['the current plan', 'pro'],
      ['a higher plan', 'max'],
    ])('%s that waits locks no button', (_name, waiting) => {
      expect(
        observe(
          subscriber({
            subscription: subscription({ next_product_bid: waiting }),
          }),
        ),
      ).toEqual({
        lite: open(DOWNGRADE, 'wechatpay', 'preorder'),
        pro: open(RENEW, 'wechatpay', 'preorder'),
        max: open(UPGRADE, 'wechatpay', 'upgrade_immediate'),
      });
    });

    test('every button is closed when the provider of the subscription is unavailable', () => {
      expect(
        observe(
          subscriber({
            subscription: subscription({ next_product_bid: 'lite' }),
            available: { stripe: true },
          }),
        ),
      ).toEqual({
        lite: closed(DOWNGRADE, 'muted', UNSUPPORTED_TOOLTIP),
        pro: closed(RENEW, 'muted', UNSUPPORTED_TOOLTIP),
        max: closed(UPGRADE, 'primary'),
      });
    });

    test('a manually granted subscriber upgrades natively, never through Stripe', () => {
      const waiting = subscription({
        billing_provider: 'manual',
        next_product_bid: 'lite',
      });

      expect(
        observe(
          subscriber({
            subscription: waiting,
            available: { stripe: true, wechatpay: true },
          }),
        ).max,
      ).toEqual(open(UPGRADE, 'wechatpay', 'upgrade_immediate'));
      // Stripe would take the cycle over and strand the waiting plan.
      expect(
        observe(
          subscriber({ subscription: waiting, available: { stripe: true } }),
        ).max,
      ).toEqual(closed(UPGRADE, 'primary'));
    });

    test('a trial subscriber upgrades natively, never through Stripe', () => {
      expect(
        observe(
          subscriber({
            currentPlan: null,
            isTrialCurrentPlan: true,
            subscription: subscription({
              billing_provider: 'manual',
              product_bid: 'trial',
              next_product_bid: 'lite',
            }),
            available: { stripe: true, wechatpay: true },
          }),
        ),
      ).toEqual({
        lite: open(UPGRADE, 'wechatpay', 'upgrade_immediate'),
        pro: open(UPGRADE, 'wechatpay', 'upgrade_immediate'),
        max: open(UPGRADE, 'wechatpay', 'upgrade_immediate'),
      });
    });

    test('a retired Ping++ subscriber upgrades over a waiting plan natively', () => {
      expect(
        observe(
          subscriber({
            subscription: subscription({
              billing_provider: 'pingxx',
              next_product_bid: 'lite',
            }),
            available: { stripe: true, alipay: true },
          }),
        ).max,
      ).toEqual(open(UPGRADE, 'alipay', 'upgrade_immediate'));
    });
  });

  describe('while a checkout is being created', () => {
    test.each<[string, Scenario, string, string]>([
      [
        'a first subscription',
        { available: { stripe: true } },
        'plan:stripe:pro:subscription',
        'pro',
      ],
      [
        'a renewal preorder',
        subscriber(),
        'plan:wechatpay:pro:preorder',
        'pro',
      ],
      [
        'an upgrade',
        subscriber(),
        'plan:wechatpay:max:upgrade_immediate',
        'max',
      ],
    ])(
      'the button of %s shows progress and is disabled',
      (_name, scenario, checkoutLoadingKey, bid) => {
        const idle = observe(scenario);
        const loading = observe({ ...scenario, checkoutLoadingKey });

        expect(loading[bid]).toEqual({
          ...idle[bid],
          label: PROCESSING,
          disabled: true,
          checkout: null,
        });
        Object.keys(idle)
          .filter(other => other !== bid)
          .forEach(other => expect(loading[other]).toEqual(idle[other]));
      },
    );

    test('a checkout for another provider or action does not match', () => {
      const idle = observe(subscriber());

      expect(
        observe(subscriber({ checkoutLoadingKey: 'plan:alipay:pro:preorder' })),
      ).toEqual(idle);
      expect(
        observe(
          subscriber({ checkoutLoadingKey: 'plan:wechatpay:pro:subscription' }),
        ),
      ).toEqual(idle);
    });
  });
});
