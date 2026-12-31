import { resolveFirstAvailableBillingProvider } from '@/lib/billing';
import { buildBillingPlanCheckoutKey } from '@/lib/billing-checkout';
import type {
  BillingPlan,
  BillingPlanInterval,
  BillingProvider,
  BillingSubscription,
  BillingSubscriptionCheckoutAction,
} from '@/types/billing';

// What the action button of one plan column says and does. The two pricing
// surfaces have their own rules: the domestic one preorders and upgrades with
// several providers, the global one only upgrades through Stripe.

const SAME_PLAN_RENEWAL_LIMIT_TOLERANCE_MS = 24 * 60 * 60 * 1000;
const DAY_MS = 24 * 60 * 60 * 1000;

export type BillingPlanActionTone = 'primary' | 'current' | 'muted';

export type BillingPlanActionContext = {
  orderedPlans: BillingPlan[];
  currentPlan: BillingPlan | null;
  currentSubscription: BillingSubscription | null;
  hasActiveSubscription: boolean;
  isTrialCurrentPlan: boolean;
  stripeAvailable: boolean;
  alipayAvailable: boolean;
  wechatpayAvailable: boolean;
};

export type BillingPlanAction = {
  labelKey: string;
  tone: BillingPlanActionTone;
  tooltipKey?: string;
  // Null when the plan cannot be bought now: the button is then disabled.
  checkout: {
    provider: BillingProvider;
    action?: BillingSubscriptionCheckoutAction;
    key: string;
  } | null;
};

function planRankIn(ordered: BillingPlan[], productBid: string | null): number {
  if (!productBid) return -1;
  return ordered.findIndex(plan => plan.product_bid === productBid);
}

function planTierIn(ordered: BillingPlan[], plan: BillingPlan | null): number {
  if (!plan) return Number.NaN;
  if (typeof plan.plan_tier === 'number') return plan.plan_tier;
  const rank = planRankIn(ordered, plan.product_bid);
  return rank >= 0 ? rank : Number.NaN;
}

function isProviderAvailable(
  provider: BillingProvider | null | undefined,
  context: BillingPlanActionContext,
): provider is BillingProvider {
  if (provider === 'stripe') return context.stripeAvailable;
  if (provider === 'alipay') return context.alipayAvailable;
  if (provider === 'wechatpay') return context.wechatpayAvailable;
  return false;
}

function isSelfManagedPreorderProvider(
  provider: BillingProvider | null | undefined,
): provider is BillingProvider {
  return provider === 'alipay' || provider === 'wechatpay';
}

// Ping++ is retired: its subscriptions renew, preorder and upgrade with an
// available native provider, never Stripe. Other providers are kept.
function resolveSubscriptionCheckoutProvider(
  storedProvider: BillingProvider | null,
  context: BillingPlanActionContext,
): BillingProvider | null {
  if (storedProvider !== 'pingxx') return storedProvider;
  if (context.alipayAvailable) return 'alipay';
  if (context.wechatpayAvailable) return 'wechatpay';
  return null;
}

function resolveImmediateUpgradeProvider(
  currentProvider: BillingProvider | null,
  fallbackProvider: BillingProvider | null,
  options: {
    isTrialCurrentPlan: boolean;
    hasPendingPreorder: boolean;
  },
): BillingProvider | null {
  if (options.isTrialCurrentPlan) return fallbackProvider;
  if (currentProvider === 'manual' && !options.hasPendingPreorder) {
    return fallbackProvider;
  }
  return currentProvider;
}

function endOfLocalDay(value: Date): Date {
  const end = new Date(value.getTime());
  end.setHours(23, 59, 59, 0);
  return end;
}

function calculateSelfManagedCycleEndFromNow(
  plan: BillingPlan,
  now: Date,
): Date | null {
  const intervalCount = Math.max(plan.billing_interval_count || 0, 0);
  if (intervalCount <= 0) return null;

  if (plan.billing_interval === 'day') {
    return endOfLocalDay(
      new Date(now.getTime() + (intervalCount - 1) * DAY_MS),
    );
  }

  if (plan.billing_interval === 'month') {
    return endOfLocalDay(
      new Date(now.getTime() + (30 * intervalCount - 1) * DAY_MS),
    );
  }

  if (plan.billing_interval === 'year') {
    const end = new Date(now.getTime());
    end.setFullYear(end.getFullYear() + intervalCount);
    return endOfLocalDay(end);
  }

  return null;
}

// A self-managed subscription can hold one prepaid cycle beyond the running
// one. The renewal is closed once the paid period already reaches further
// than a cycle bought now would.
function isSamePlanRenewalLimitReached(
  currentSubscription: BillingSubscription | null,
  plan: BillingPlan,
  now: Date,
): boolean {
  const currentPeriodEndAt = currentSubscription?.current_period_end_at;
  if (!currentPeriodEndAt) return false;

  const currentPeriodEnd = new Date(currentPeriodEndAt);
  if (Number.isNaN(currentPeriodEnd.getTime())) return false;

  const maxSinglePrepaidEnd = calculateSelfManagedCycleEndFromNow(plan, now);
  if (!maxSinglePrepaidEnd) return false;

  return (
    currentPeriodEnd.getTime() - maxSinglePrepaidEnd.getTime() >
    SAME_PLAN_RENEWAL_LIMIT_TOLERANCE_MS
  );
}

function checkoutPlanAction(
  plan: BillingPlan,
  labelKey: string,
  provider: BillingProvider | null,
  action?: BillingSubscriptionCheckoutAction,
): BillingPlanAction {
  return {
    labelKey,
    tone: 'primary',
    checkout: provider
      ? {
          provider,
          action,
          key: buildBillingPlanCheckoutKey(provider, plan.product_bid, action),
        }
      : null,
  };
}

function closedPlanAction(
  labelKey: string,
  tone: BillingPlanActionTone,
  tooltipKey?: string,
): BillingPlanAction {
  return { labelKey, tone, tooltipKey, checkout: null };
}

export function resolveBillingPlanAction(
  plan: BillingPlan,
  context: BillingPlanActionContext,
  now: Date = new Date(),
): BillingPlanAction {
  const {
    orderedPlans,
    currentPlan,
    currentSubscription,
    hasActiveSubscription,
    isTrialCurrentPlan,
  } = context;
  const firstAvailableProvider = resolveFirstAvailableBillingProvider(
    context.stripeAvailable,
    context.alipayAvailable,
    context.wechatpayAvailable,
  );

  if (!hasActiveSubscription) {
    return checkoutPlanAction(
      plan,
      'module.billing.package.actions.subscribeNow',
      firstAvailableProvider,
    );
  }

  const isCurrentPlan = currentPlan?.product_bid === plan.product_bid;
  const currentTier = planTierIn(orderedPlans, currentPlan);
  const targetTier = planTierIn(orderedPlans, plan);
  const isSameOrLowerTier =
    Number.isFinite(currentTier) &&
    Number.isFinite(targetTier) &&
    targetTier <= currentTier;
  const currentProvider = resolveSubscriptionCheckoutProvider(
    currentSubscription?.billing_provider || null,
    context,
  );
  const pendingPreorderProductBid =
    currentSubscription?.next_product_bid || null;
  const hasPendingPreorder = Boolean(pendingPreorderProductBid);

  const upgradeAction = (): BillingPlanAction => {
    const upgradeProvider = resolveImmediateUpgradeProvider(
      currentProvider,
      firstAvailableProvider,
      { isTrialCurrentPlan, hasPendingPreorder },
    );
    return checkoutPlanAction(
      plan,
      'module.billing.package.actions.upgradeNow',
      isProviderAvailable(upgradeProvider, context) ? upgradeProvider : null,
      'upgrade_immediate',
    );
  };

  if (hasPendingPreorder) {
    if (pendingPreorderProductBid === plan.product_bid) {
      return closedPlanAction(
        'module.billing.package.actions.preorderScheduled',
        'muted',
        'module.billing.package.actions.preorderLockedTooltip',
      );
    }
    if (!isSameOrLowerTier) {
      return upgradeAction();
    }
    return isCurrentPlan
      ? closedPlanAction(
          'module.billing.package.actions.currentSubscription',
          'current',
        )
      : closedPlanAction(
          'module.billing.package.actions.preorderLocked',
          'muted',
          'module.billing.package.actions.preorderLockedTooltip',
        );
  }

  if (!isSameOrLowerTier) {
    return upgradeAction();
  }

  if (
    isCurrentPlan &&
    isSamePlanRenewalLimitReached(currentSubscription, plan, now)
  ) {
    return closedPlanAction(
      'module.billing.package.actions.preorderScheduled',
      'muted',
      'module.billing.package.actions.preorderLockedTooltip',
    );
  }

  const preorderLabelKey = isCurrentPlan
    ? 'module.billing.package.actions.preorderRenewal'
    : 'module.billing.package.actions.preorderDowngrade';
  if (
    isSelfManagedPreorderProvider(currentProvider) &&
    isProviderAvailable(currentProvider, context)
  ) {
    return checkoutPlanAction(
      plan,
      preorderLabelKey,
      currentProvider,
      'preorder',
    );
  }
  return closedPlanAction(
    preorderLabelKey,
    'muted',
    'module.billing.package.actions.preorderProviderUnsupportedTooltip',
  );
}

export type GlobalBillingCycle = 'monthly' | 'annual';

export type GlobalBillingPlanActionInput = {
  cycle: GlobalBillingCycle;
  // False for a tier that is sold monthly only.
  hasAnnualProduct: boolean;
  isCurrentPlan: boolean;
  targetTierRank: number;
  activeSubscription: {
    // Negative for a subscription that is not on the global price list.
    tierRank: number;
    billingInterval?: BillingPlanInterval;
  } | null;
};

export type GlobalBillingPlanAction =
  | { kind: 'current'; labelKey: string }
  | { kind: 'unavailable'; labelKey: string }
  | { kind: 'view_monthly'; labelKey: string }
  | {
      kind: 'checkout';
      labelKey: string;
      checkoutAction?: BillingSubscriptionCheckoutAction;
    };

export function resolveGlobalBillingPlanAction({
  cycle,
  hasAnnualProduct,
  isCurrentPlan,
  targetTierRank,
  activeSubscription,
}: GlobalBillingPlanActionInput): GlobalBillingPlanAction {
  if (isCurrentPlan) {
    return {
      kind: 'current',
      labelKey: 'module.billing.package.actions.currentSubscription',
    };
  }

  const currentTierRank = activeSubscription ? activeSubscription.tierRank : -1;
  const hasComparableTier = currentTierRank >= 0 && targetTierRank >= 0;

  if (cycle === 'monthly' && activeSubscription?.billingInterval === 'year') {
    return {
      kind: 'unavailable',
      labelKey:
        targetTierRank < currentTierRank
          ? 'module.billing.package.actions.downgradeDisabled'
          : 'module.billing.package.actions.monthlySwitchDisabled',
    };
  }

  if (
    cycle === 'annual' &&
    activeSubscription?.billingInterval === 'month' &&
    hasComparableTier &&
    targetTierRank === currentTierRank
  ) {
    return {
      kind: 'unavailable',
      labelKey: 'module.billing.globalPricing.actions.cycleSwitchDisabled',
    };
  }

  const monthlyOnly = cycle === 'annual' && !hasAnnualProduct;
  // A subscription from outside the global price list may move to any plan.
  const canCheckout =
    !activeSubscription ||
    currentTierRank < 0 ||
    (hasComparableTier && targetTierRank > currentTierRank);

  if (!monthlyOnly && !canCheckout) {
    return {
      kind: 'unavailable',
      labelKey: 'module.billing.package.actions.downgradeDisabled',
    };
  }

  if (monthlyOnly) {
    return {
      kind: 'view_monthly',
      labelKey: 'module.billing.globalPricing.actions.viewMonthly',
    };
  }

  return activeSubscription
    ? {
        kind: 'checkout',
        labelKey: 'module.billing.package.actions.upgradeNow',
        checkoutAction: 'upgrade_immediate',
      }
    : {
        kind: 'checkout',
        labelKey: 'module.billing.globalPricing.actions.choosePlan',
      };
}
