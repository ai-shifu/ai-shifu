import {
  hasQueuedBillingPlan,
  resolveFirstAvailableBillingProvider,
} from '@/lib/billing';
import { buildBillingPlanCheckoutKey } from '@/lib/billing-checkout';
import type {
  BillingPlan,
  BillingPlanInterval,
  BillingProvider,
  BillingSubscription,
  BillingSubscriptionCheckoutAction,
} from '@/types/billing';

// What the action button of one plan column says and does. The two pricing
// surfaces have their own rules: the domestic one stacks plans and upgrades
// with several providers, the global one only upgrades through Stripe.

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
  // Milliseconds since the epoch. Defaults to the current time.
  now?: number;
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

function resolveNativeProvider(
  context: BillingPlanActionContext,
): BillingProvider | null {
  if (context.alipayAvailable) return 'alipay';
  if (context.wechatpayAvailable) return 'wechatpay';
  return null;
}

// A plan the platform handed out has no payment provider of its own: a plan
// stacked behind it is paid with an available native provider.
function resolveStackedPlanProvider(
  currentProvider: BillingProvider | null,
  context: BillingPlanActionContext,
): BillingProvider | null {
  if (currentProvider === 'alipay' || currentProvider === 'wechatpay') {
    return currentProvider;
  }
  if (currentProvider !== 'manual') return null;
  return resolveNativeProvider(context);
}

// Self-managed cycles end with the last second of a day in UTC+8, which has
// no daylight saving time.
const SELF_MANAGED_CYCLE_UTC_OFFSET_MS = 8 * 60 * 60 * 1000;

// Where one full cycle of the plan ends when it is counted from today. This
// mirrors the upgrade check of the checkout API, which has the final say.
function resolveFullCycleEndMs(
  plan: BillingPlan,
  nowMs: number,
): number | null {
  const count = Math.trunc(Number(plan.billing_interval_count) || 0);
  if (count <= 0) return null;
  const local = new Date(nowMs + SELF_MANAGED_CYCLE_UTC_OFFSET_MS);
  if (plan.billing_interval === 'day') {
    local.setUTCDate(local.getUTCDate() + count);
  } else if (plan.billing_interval === 'month') {
    local.setUTCDate(local.getUTCDate() + 30 * count);
  } else if (plan.billing_interval === 'year') {
    // February 29 lands on March 1 in a year without it, as on the server.
    local.setUTCFullYear(local.getUTCFullYear() + count);
  } else {
    return null;
  }
  local.setUTCHours(23, 59, 59, 0);
  return local.getTime() - SELF_MANAGED_CYCLE_UTC_OFFSET_MS;
}

// A higher tier that would end before the running period cannot start now:
// it would run for the rest of a longer plan at the price of a shorter one.
function endsBeforeRunningPeriod(
  plan: BillingPlan,
  context: BillingPlanActionContext,
): boolean {
  const periodEndAt = context.currentSubscription?.current_period_end_at;
  const periodEndMs = periodEndAt ? Date.parse(periodEndAt) : Number.NaN;
  const fullCycleEndMs = resolveFullCycleEndMs(plan, context.now ?? Date.now());
  return (
    Number.isFinite(periodEndMs) &&
    fullCycleEndMs !== null &&
    fullCycleEndMs < periodEndMs
  );
}

// A trial or a plan the platform handed out is replaced through the first
// available provider. Stripe would take over the cycle and strand the plans
// that wait behind the running one, so with a waiting plan only a native
// provider replaces it.
function resolveImmediateUpgradeProvider(
  currentProvider: BillingProvider | null,
  fallbackProvider: BillingProvider | null,
  isTrialCurrentPlan: boolean,
  hasWaitingPlan: boolean,
  context: BillingPlanActionContext,
): BillingProvider | null {
  if (!isTrialCurrentPlan && currentProvider !== 'manual') {
    return currentProvider;
  }
  return hasWaitingPlan ? resolveNativeProvider(context) : fallbackProvider;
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

  // A higher tier starts now, on top of the running plan, unless it would
  // end before the running period does. That one, and the same or a lower
  // tier, is stacked behind every plan already held. Plans that wait never
  // lock either choice.
  let preorderLabelKey = isCurrentPlan
    ? 'module.billing.package.actions.preorderRenewal'
    : 'module.billing.package.actions.preorderDowngrade';
  if (!isSameOrLowerTier) {
    const upgradeProvider = resolveImmediateUpgradeProvider(
      currentProvider,
      firstAvailableProvider,
      isTrialCurrentPlan,
      hasQueuedBillingPlan(currentSubscription),
      context,
    );
    // Stripe and a running trial are not held to the length of the period.
    const mustBeStacked =
      !isTrialCurrentPlan &&
      upgradeProvider !== 'stripe' &&
      endsBeforeRunningPeriod(plan, context);
    if (!mustBeStacked) {
      return checkoutPlanAction(
        plan,
        'module.billing.package.actions.upgradeNow',
        isProviderAvailable(upgradeProvider, context) ? upgradeProvider : null,
        'upgrade_immediate',
      );
    }
    preorderLabelKey = 'module.billing.package.actions.preorderUpgrade';
  }

  const stackedPlanProvider = resolveStackedPlanProvider(
    currentProvider,
    context,
  );
  // A waiting plan is paid in the currency of the running plan. The checkout
  // API refuses another currency with the same message as another provider.
  const isOtherCurrency =
    currentPlan !== null && currentPlan.currency !== plan.currency;
  if (!isProviderAvailable(stackedPlanProvider, context) || isOtherCurrency) {
    return closedPlanAction(
      preorderLabelKey,
      'muted',
      'module.billing.package.actions.preorderProviderUnsupportedTooltip',
    );
  }
  // A subscription that ends with its period, or is not active, takes no
  // plan behind it: that plan would never start. The checkout API refuses
  // it, so the button is closed here.
  if (
    currentSubscription &&
    (currentSubscription.cancel_at_period_end ||
      currentSubscription.status !== 'active')
  ) {
    return closedPlanAction(
      preorderLabelKey,
      'muted',
      'module.billing.package.actions.preorderUnavailableTooltip',
    );
  }
  return checkoutPlanAction(
    plan,
    preorderLabelKey,
    stackedPlanProvider,
    'preorder',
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
    billingProvider?: BillingProvider | null;
    // A plan waits behind the running one.
    hasWaitingPlan?: boolean;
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

  // The global price list sells through Stripe, which would take over the
  // cycle of a subscription the platform manages and strand the plans that
  // wait behind it. The checkout API refuses that upgrade.
  if (
    activeSubscription?.hasWaitingPlan &&
    activeSubscription.billingProvider !== 'stripe'
  ) {
    return {
      kind: 'unavailable',
      labelKey:
        'module.billing.globalPricing.actions.waitingPlanUpgradeDisabled',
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
