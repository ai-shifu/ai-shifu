import type { BillingPlan, BillingSubscription } from '@/types/billing';
import {
  resolveBillingPlanAction,
  resolveGlobalBillingPlanAction,
  type BillingPlanActionContext,
  type GlobalBillingPlanActionInput,
} from './billing-plan-actions';

// The domestic rules are pinned through the comparison table in
// components/billing/BillingPlanComparisonTable.test.tsx. This file covers
// what a rendered table cannot state exactly: the checkout key, and that a
// plan already waiting never closes a button.

function plan(bid: string, overrides: Partial<BillingPlan> = {}): BillingPlan {
  return {
    product_bid: bid,
    product_code: `code-${bid}`,
    product_type: 'plan',
    display_name: bid,
    description: '',
    billing_interval: 'month',
    billing_interval_count: 1,
    currency: 'CNY',
    price_amount: 1000,
    credit_amount: 10,
    plan_tier: 20,
    auto_renew_enabled: true,
    ...overrides,
  };
}

function renewalContext(
  current: BillingPlan,
  periodEnd: Date,
  subscriptionOverrides: Partial<BillingSubscription> = {},
): BillingPlanActionContext {
  const subscription: BillingSubscription = {
    subscription_bid: 'sub-1',
    product_bid: current.product_bid,
    product_code: current.product_code,
    status: 'active',
    billing_provider: 'alipay',
    current_period_start_at: null,
    current_period_end_at: periodEnd.toISOString(),
    grace_period_end_at: null,
    cancel_at_period_end: false,
    next_product_bid: null,
    last_renewed_at: null,
    last_failed_at: null,
    ...subscriptionOverrides,
  };
  return {
    orderedPlans: [current],
    currentPlan: current,
    currentSubscription: subscription,
    hasActiveSubscription: true,
    isTrialCurrentPlan: false,
    stripeAvailable: false,
    alipayAvailable: true,
    wechatpayAvailable: false,
  };
}

const ACTIONS = 'module.billing.package.actions';

function stackedCheckout(productBid: string, provider = 'alipay') {
  return {
    provider,
    action: 'preorder',
    key: `plan:${provider}:${productBid}:preorder`,
  };
}

describe('resolveBillingPlanAction', () => {
  test.each<[string, Date]>([
    ['ends soon', new Date(2026, 5, 20, 23, 59, 59)],
    // Far beyond one cycle bought today: several periods are already paid.
    ['reaches a year ahead', new Date(2027, 5, 20, 23, 59, 59)],
  ])(
    'the current plan can be stacked again when the paid period %s',
    (_name, periodEnd) => {
      const current = plan('current');

      expect(
        resolveBillingPlanAction(current, renewalContext(current, periodEnd)),
      ).toEqual({
        labelKey: `${ACTIONS}.preorderRenewal`,
        tone: 'primary',
        checkout: stackedCheckout('current'),
      });
    },
  );

  test('a plan that already waits closes no button', () => {
    const lite = plan('lite', { plan_tier: 10 });
    const standard = plan('standard', { plan_tier: 20 });
    const pro = plan('pro', { plan_tier: 30 });
    const context = {
      ...renewalContext(standard, new Date(2026, 5, 20), {
        next_product_bid: 'lite',
      }),
      orderedPlans: [lite, standard, pro],
    };

    // The waiting plan itself can be stacked once more.
    expect(resolveBillingPlanAction(lite, context)).toEqual({
      labelKey: `${ACTIONS}.preorderDowngrade`,
      tone: 'primary',
      checkout: stackedCheckout('lite'),
    });
    expect(resolveBillingPlanAction(standard, context)).toEqual({
      labelKey: `${ACTIONS}.preorderRenewal`,
      tone: 'primary',
      checkout: stackedCheckout('standard'),
    });
    expect(resolveBillingPlanAction(pro, context)).toEqual({
      labelKey: `${ACTIONS}.upgradeNow`,
      tone: 'primary',
      checkout: {
        provider: 'alipay',
        action: 'upgrade_immediate',
        key: 'plan:alipay:pro:upgrade_immediate',
      },
    });
  });

  test.each<[string, Partial<BillingSubscription>]>([
    ['is set to end with its period', { cancel_at_period_end: true }],
    ['is past due', { status: 'past_due' }],
    ['is paused', { status: 'paused' }],
  ])(
    'no plan can be stacked behind a subscription that %s',
    (_name, subscriptionOverrides) => {
      const lite = plan('lite', { plan_tier: 10 });
      const standard = plan('standard', { plan_tier: 20 });
      const pro = plan('pro', { plan_tier: 30 });
      const context = {
        ...renewalContext(
          standard,
          new Date(2026, 5, 20),
          subscriptionOverrides,
        ),
        orderedPlans: [lite, standard, pro],
      };
      const closed = (labelKey: string) => ({
        labelKey,
        tone: 'muted',
        tooltipKey: `${ACTIONS}.preorderUnavailableTooltip`,
        checkout: null,
      });

      expect(resolveBillingPlanAction(lite, context)).toEqual(
        closed(`${ACTIONS}.preorderDowngrade`),
      );
      expect(resolveBillingPlanAction(standard, context)).toEqual(
        closed(`${ACTIONS}.preorderRenewal`),
      );
      // A higher tier starts now and is not held behind the running plan.
      expect(resolveBillingPlanAction(pro, context).checkout).toEqual({
        provider: 'alipay',
        action: 'upgrade_immediate',
        key: 'plan:alipay:pro:upgrade_immediate',
      });
    },
  );

  test('a plan in another currency cannot be stacked behind the running one', () => {
    const current = plan('current', { currency: 'USD' });
    const sameCurrency = plan('lite-usd', { plan_tier: 10, currency: 'USD' });
    const otherCurrency = plan('lite-cny', { plan_tier: 10, currency: 'CNY' });
    const context = {
      ...renewalContext(current, new Date(2026, 5, 20), {
        billing_provider: 'manual',
      }),
      orderedPlans: [sameCurrency, otherCurrency, current],
    };

    expect(resolveBillingPlanAction(otherCurrency, context)).toEqual({
      labelKey: `${ACTIONS}.preorderDowngrade`,
      tone: 'muted',
      tooltipKey: `${ACTIONS}.preorderProviderUnsupportedTooltip`,
      checkout: null,
    });
    expect(resolveBillingPlanAction(sameCurrency, context)).toEqual({
      labelKey: `${ACTIONS}.preorderDowngrade`,
      tone: 'primary',
      checkout: stackedCheckout('lite-usd'),
    });
  });

  test('a provider-managed subscription set to end names its provider as the reason', () => {
    const current = plan('current');
    const context = {
      ...renewalContext(current, new Date(2026, 5, 20), {
        billing_provider: 'stripe',
        cancel_at_period_end: true,
      }),
      stripeAvailable: true,
    };

    expect(resolveBillingPlanAction(current, context)).toEqual({
      labelKey: `${ACTIONS}.preorderRenewal`,
      tone: 'muted',
      tooltipKey: `${ACTIONS}.preorderProviderUnsupportedTooltip`,
      checkout: null,
    });
  });

  test('a plan the platform granted is stacked and overlapped through a native provider', () => {
    const lite = plan('lite', { plan_tier: 10 });
    const standard = plan('standard', { plan_tier: 20 });
    const pro = plan('pro', { plan_tier: 30 });
    const granted = {
      ...renewalContext(standard, new Date(2026, 5, 20), {
        billing_provider: 'manual',
        // An operator stacked a plan behind the granted one.
        next_product_bid: 'standard',
      }),
      orderedPlans: [lite, standard, pro],
      alipayAvailable: false,
      wechatpayAvailable: true,
    };

    expect(resolveBillingPlanAction(lite, granted).checkout).toEqual(
      stackedCheckout('lite', 'wechatpay'),
    );
    expect(resolveBillingPlanAction(pro, granted).checkout).toEqual({
      provider: 'wechatpay',
      action: 'upgrade_immediate',
      key: 'plan:wechatpay:pro:upgrade_immediate',
    });

    // Stripe cannot take a plan that waits behind a self-managed one, and it
    // may not take the cycle over while a plan waits.
    const stripeOnly = {
      ...granted,
      stripeAvailable: true,
      wechatpayAvailable: false,
    };
    expect(resolveBillingPlanAction(lite, stripeOnly)).toEqual({
      labelKey: `${ACTIONS}.preorderDowngrade`,
      tone: 'muted',
      tooltipKey: `${ACTIONS}.preorderProviderUnsupportedTooltip`,
      checkout: null,
    });
    expect(resolveBillingPlanAction(pro, stripeOnly).checkout).toBeNull();
    expect(
      resolveBillingPlanAction(pro, {
        ...stripeOnly,
        currentSubscription: {
          ...stripeOnly.currentSubscription!,
          next_product_bid: null,
        },
      }).checkout,
    ).toEqual({
      provider: 'stripe',
      action: 'upgrade_immediate',
      key: 'plan:stripe:pro:upgrade_immediate',
    });
  });

  describe('a higher tier measured against the running period', () => {
    const monthly = plan('monthly', { plan_tier: 10 });
    const monthlyPro = plan('monthly-pro', { plan_tier: 30 });
    const yearly = plan('yearly', {
      plan_tier: 20,
      billing_interval: 'year',
    });
    const yearlyPro = plan('yearly-pro', {
      plan_tier: 40,
      billing_interval: 'year',
    });
    // 12:00 on March 10 in UTC+8. A month counted from it ends with April 9.
    const now = Date.UTC(2026, 2, 10, 4, 0, 0);
    const monthFromNow = new Date(Date.UTC(2026, 3, 9, 15, 59, 59));
    const upgradeNow = (productBid: string, provider = 'alipay') => ({
      labelKey: `${ACTIONS}.upgradeNow`,
      tone: 'primary',
      checkout: {
        provider,
        action: 'upgrade_immediate',
        key: `plan:${provider}:${productBid}:upgrade_immediate`,
      },
    });
    const onYearly = (overrides: Partial<BillingPlanActionContext> = {}) => ({
      ...renewalContext(yearly, new Date(Date.UTC(2026, 8, 30, 15, 59, 59))),
      orderedPlans: [monthly, yearly, monthlyPro, yearlyPro],
      now,
      ...overrides,
    });

    test('a month on most of a year is stacked, a year starts now', () => {
      expect(resolveBillingPlanAction(monthlyPro, onYearly())).toEqual({
        labelKey: `${ACTIONS}.preorderUpgrade`,
        tone: 'primary',
        checkout: stackedCheckout('monthly-pro'),
      });
      expect(resolveBillingPlanAction(yearlyPro, onYearly())).toEqual(
        upgradeNow('yearly-pro'),
      );
    });

    test('a plan as long as the running one starts now, to the day', () => {
      const onMonthly = (periodEnd: Date) => ({
        ...renewalContext(monthly, periodEnd),
        orderedPlans: [monthly, monthlyPro],
        now,
      });

      expect(
        resolveBillingPlanAction(monthlyPro, onMonthly(monthFromNow)),
      ).toEqual(upgradeNow('monthly-pro'));
      expect(
        resolveBillingPlanAction(
          monthlyPro,
          onMonthly(new Date(monthFromNow.getTime() + 24 * 60 * 60 * 1000)),
        ).labelKey,
      ).toBe(`${ACTIONS}.preorderUpgrade`);
    });

    test('a trial and a Stripe checkout are not held to the period', () => {
      expect(
        resolveBillingPlanAction(
          monthlyPro,
          onYearly({ isTrialCurrentPlan: true }),
        ),
      ).toEqual(upgradeNow('monthly-pro'));

      const granted = onYearly({ stripeAvailable: true });
      granted.currentSubscription!.billing_provider = 'manual';
      expect(resolveBillingPlanAction(monthlyPro, granted)).toEqual(
        upgradeNow('monthly-pro', 'stripe'),
      );
    });

    test.each([false, true])(
      'uses the actual queue to choose a provider for an upgrade (trial: %s)',
      isTrialCurrentPlan => {
        const context = onYearly({ stripeAvailable: true, isTrialCurrentPlan });
        const subscription = context.currentSubscription!;
        subscription.billing_provider = 'manual';
        subscription.next_product_bid = 'monthly';
        subscription.has_waiting_plan = false;
        expect(resolveBillingPlanAction(yearlyPro, context)).toEqual(
          upgradeNow('yearly-pro', 'stripe'),
        );
        subscription.next_product_bid = null;
        subscription.has_waiting_plan = true;
        expect(resolveBillingPlanAction(yearlyPro, context)).toEqual(
          upgradeNow('yearly-pro', 'alipay'),
        );
      },
    );

    test('a stacked upgrade needs a provider that can stack', () => {
      const granted = onYearly({ alipayAvailable: false });
      granted.currentSubscription!.billing_provider = 'manual';
      granted.currentSubscription!.next_product_bid = 'yearly';

      expect(resolveBillingPlanAction(monthlyPro, granted)).toEqual({
        labelKey: `${ACTIONS}.preorderUpgrade`,
        tone: 'muted',
        tooltipKey: `${ACTIONS}.preorderProviderUnsupportedTooltip`,
        checkout: null,
      });
    });
  });

  test('the checkout key names the provider, the plan and the action', () => {
    const lite = plan('lite', { plan_tier: 10 });
    const pro = plan('pro', { plan_tier: 20 });
    const base = {
      orderedPlans: [lite, pro],
      isTrialCurrentPlan: false,
      stripeAvailable: true,
      alipayAvailable: true,
      wechatpayAvailable: false,
    };

    expect(
      resolveBillingPlanAction(pro, {
        ...base,
        currentPlan: null,
        currentSubscription: null,
        hasActiveSubscription: false,
      }).checkout,
    ).toEqual({
      provider: 'stripe',
      action: undefined,
      key: 'plan:stripe:pro:subscription',
    });
    expect(
      resolveBillingPlanAction(pro, {
        ...renewalContext(lite, new Date(2026, 5, 20)),
        ...base,
      }).checkout,
    ).toEqual({
      provider: 'alipay',
      action: 'upgrade_immediate',
      key: 'plan:alipay:pro:upgrade_immediate',
    });
  });
});

describe('resolveGlobalBillingPlanAction', () => {
  // Tier ranks of the global price list: Studio is sold monthly only.
  const STUDIO = 0;
  const GROWTH = 1;
  const BUSINESS = 2;
  const SCALE = 3;

  const CURRENT = {
    kind: 'current',
    labelKey: 'module.billing.package.actions.currentSubscription',
  };
  const CHOOSE = {
    kind: 'checkout',
    labelKey: 'module.billing.globalPricing.actions.choosePlan',
  };
  const UPGRADE = {
    kind: 'checkout',
    labelKey: 'module.billing.package.actions.upgradeNow',
    checkoutAction: 'upgrade_immediate',
  };
  const VIEW_MONTHLY = {
    kind: 'view_monthly',
    labelKey: 'module.billing.globalPricing.actions.viewMonthly',
  };
  const NO_DOWNGRADE = {
    kind: 'unavailable',
    labelKey: 'module.billing.package.actions.downgradeDisabled',
  };
  const NO_MONTHLY_SWITCH = {
    kind: 'unavailable',
    labelKey: 'module.billing.package.actions.monthlySwitchDisabled',
  };
  const NO_CYCLE_SWITCH = {
    kind: 'unavailable',
    labelKey: 'module.billing.globalPricing.actions.cycleSwitchDisabled',
  };

  function column(
    cycle: GlobalBillingPlanActionInput['cycle'],
    targetTierRank: number,
    activeSubscription: GlobalBillingPlanActionInput['activeSubscription'],
    isCurrentPlan = false,
  ) {
    return resolveGlobalBillingPlanAction({
      cycle,
      // Studio has no annual product.
      hasAnnualProduct: targetTierRank !== STUDIO,
      isCurrentPlan,
      targetTierRank,
      activeSubscription,
    });
  }

  test('without a subscription every plan can be chosen', () => {
    expect(column('monthly', STUDIO, null)).toEqual(CHOOSE);
    expect(column('monthly', SCALE, null)).toEqual(CHOOSE);
    expect(column('annual', GROWTH, null)).toEqual(CHOOSE);
  });

  test('a monthly-only tier points to the monthly prices in the annual view', () => {
    expect(column('annual', STUDIO, null)).toEqual(VIEW_MONTHLY);
    expect(
      column('annual', STUDIO, { tierRank: GROWTH, billingInterval: 'year' }),
    ).toEqual(VIEW_MONTHLY);
  });

  test('the plan of the subscription is marked as current', () => {
    expect(
      column(
        'monthly',
        GROWTH,
        { tierRank: GROWTH, billingInterval: 'month' },
        true,
      ),
    ).toEqual(CURRENT);
    expect(
      column(
        'annual',
        GROWTH,
        { tierRank: GROWTH, billingInterval: 'year' },
        true,
      ),
    ).toEqual(CURRENT);
  });

  test('a monthly subscriber upgrades to a higher tier in either cycle', () => {
    const growthMonthly = {
      tierRank: GROWTH,
      billingInterval: 'month' as const,
    };

    expect(column('monthly', BUSINESS, growthMonthly)).toEqual(UPGRADE);
    expect(column('monthly', SCALE, growthMonthly)).toEqual(UPGRADE);
    expect(column('annual', BUSINESS, growthMonthly)).toEqual(UPGRADE);
  });

  test('a monthly subscriber cannot downgrade or move the same tier to annual', () => {
    const businessMonthly = {
      tierRank: BUSINESS,
      billingInterval: 'month' as const,
    };

    expect(column('monthly', STUDIO, businessMonthly)).toEqual(NO_DOWNGRADE);
    expect(column('monthly', GROWTH, businessMonthly)).toEqual(NO_DOWNGRADE);
    expect(column('annual', GROWTH, businessMonthly)).toEqual(NO_DOWNGRADE);
    expect(column('annual', BUSINESS, businessMonthly)).toEqual(
      NO_CYCLE_SWITCH,
    );
  });

  test('an annual subscriber cannot take any monthly plan', () => {
    const businessAnnual = {
      tierRank: BUSINESS,
      billingInterval: 'year' as const,
    };

    expect(column('monthly', GROWTH, businessAnnual)).toEqual(NO_DOWNGRADE);
    expect(column('monthly', BUSINESS, businessAnnual)).toEqual(
      NO_MONTHLY_SWITCH,
    );
    expect(column('monthly', SCALE, businessAnnual)).toEqual(NO_MONTHLY_SWITCH);
  });

  test('an annual subscriber upgrades to a higher annual tier only', () => {
    const businessAnnual = {
      tierRank: BUSINESS,
      billingInterval: 'year' as const,
    };

    expect(column('annual', SCALE, businessAnnual)).toEqual(UPGRADE);
    expect(column('annual', GROWTH, businessAnnual)).toEqual(NO_DOWNGRADE);
  });

  test('another product of the same tier and cycle cannot be bought', () => {
    expect(
      column('annual', GROWTH, { tierRank: GROWTH, billingInterval: 'year' }),
    ).toEqual(NO_DOWNGRADE);
    expect(
      column('monthly', GROWTH, { tierRank: GROWTH, billingInterval: 'month' }),
    ).toEqual(NO_DOWNGRADE);
    // The cycle of the subscription is unknown: no cycle switch is implied.
    expect(column('annual', GROWTH, { tierRank: GROWTH })).toEqual(
      NO_DOWNGRADE,
    );
  });

  test('a subscription the platform manages cannot upgrade over a waiting plan', () => {
    const NO_UPGRADE_OVER_WAITING_PLAN = {
      kind: 'unavailable',
      labelKey:
        'module.billing.globalPricing.actions.waitingPlanUpgradeDisabled',
    };
    const growthMonthly = {
      tierRank: GROWTH,
      billingInterval: 'month',
    } as const;

    for (const billingProvider of ['alipay', 'wechatpay', 'manual'] as const) {
      const waiting = {
        ...growthMonthly,
        billingProvider,
        hasWaitingPlan: true,
      };
      expect(column('monthly', BUSINESS, waiting)).toEqual(
        NO_UPGRADE_OVER_WAITING_PLAN,
      );
      expect(column('annual', SCALE, waiting)).toEqual(
        NO_UPGRADE_OVER_WAITING_PLAN,
      );
      // The other rules keep their own wording.
      expect(column('monthly', STUDIO, waiting)).toEqual(NO_DOWNGRADE);
      expect(column('annual', STUDIO, waiting)).toEqual(VIEW_MONTHLY);
      // Nothing waits: the upgrade is offered.
      expect(
        column('monthly', BUSINESS, { ...waiting, hasWaitingPlan: false }),
      ).toEqual(UPGRADE);
    }
    // Stripe keeps its own scheduled change and still upgrades.
    expect(
      column('monthly', BUSINESS, {
        ...growthMonthly,
        billingProvider: 'stripe',
        hasWaitingPlan: true,
      }),
    ).toEqual(UPGRADE);
  });

  test('a subscription from outside the price list may move to any plan', () => {
    const retired = { tierRank: -1 };

    expect(column('monthly', STUDIO, retired)).toEqual(UPGRADE);
    expect(column('monthly', SCALE, retired)).toEqual(UPGRADE);
    expect(column('annual', GROWTH, retired)).toEqual(UPGRADE);
    expect(column('annual', STUDIO, retired)).toEqual(VIEW_MONTHLY);
  });
});
