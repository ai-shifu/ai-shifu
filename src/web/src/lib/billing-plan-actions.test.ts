import type { BillingPlan, BillingSubscription } from '@/types/billing';
import {
  resolveBillingPlanAction,
  resolveGlobalBillingPlanAction,
  type BillingPlanActionContext,
  type GlobalBillingPlanActionInput,
} from './billing-plan-actions';

// The domestic rules are pinned through the comparison table in
// components/billing/BillingPlanComparisonTable.test.tsx. This file covers
// what a rendered table cannot state exactly: the clock and the checkout key.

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

const RENEWAL_OPEN = 'module.billing.package.actions.preorderRenewal';
const RENEWAL_CLOSED = 'module.billing.package.actions.preorderScheduled';

describe('resolveBillingPlanAction', () => {
  // Local noon on 15 June 2026: no daylight-saving change is near the dates
  // below in any time zone.
  const now = new Date(2026, 5, 15, 12, 0, 0);

  test.each<[string, Partial<BillingPlan>, Date]>([
    // A month is 30 days counted to the end of the last local day (14 July),
    // and the paid period may reach one more day.
    ['a monthly plan', {}, new Date(2026, 6, 15, 23, 59, 59)],
    [
      'a two-month plan',
      { billing_interval_count: 2 },
      new Date(2026, 7, 14, 23, 59, 59),
    ],
    [
      'a 7-day plan',
      { billing_interval: 'day', billing_interval_count: 7 },
      new Date(2026, 5, 22, 23, 59, 59),
    ],
    // A year ends on the same calendar day of the next year.
    [
      'a yearly plan',
      { billing_interval: 'year' },
      new Date(2027, 5, 16, 23, 59, 59),
    ],
  ])(
    'the renewal of %s closes right after the last second it may reach',
    (_name, overrides, lastOpenPeriodEnd) => {
      const current = plan('current', overrides);

      expect(
        resolveBillingPlanAction(
          current,
          renewalContext(current, lastOpenPeriodEnd),
          now,
        ),
      ).toEqual({
        labelKey: RENEWAL_OPEN,
        tone: 'primary',
        checkout: {
          provider: 'alipay',
          action: 'preorder',
          key: 'plan:alipay:current:preorder',
        },
      });
      expect(
        resolveBillingPlanAction(
          current,
          renewalContext(current, new Date(lastOpenPeriodEnd.getTime() + 1000)),
          now,
        ),
      ).toEqual({
        labelKey: RENEWAL_CLOSED,
        tone: 'muted',
        tooltipKey: 'module.billing.package.actions.preorderLockedTooltip',
        checkout: null,
      });
    },
  );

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

  test('a subscription from outside the price list may move to any plan', () => {
    const retired = { tierRank: -1 };

    expect(column('monthly', STUDIO, retired)).toEqual(UPGRADE);
    expect(column('monthly', SCALE, retired)).toEqual(UPGRADE);
    expect(column('annual', GROWTH, retired)).toEqual(UPGRADE);
    expect(column('annual', STUDIO, retired)).toEqual(VIEW_MONTHLY);
  });
});
