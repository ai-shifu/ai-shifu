import type {
  BillingPlan,
  BillingProvider,
  BillingQrChannel,
  BillingSubscriptionCheckoutAction,
  BillingTopupProduct,
} from '@/types/billing';

export type BillingCheckoutTarget =
  | {
      kind: 'plan';
      product: BillingPlan;
      provider: BillingProvider;
      action?: BillingSubscriptionCheckoutAction;
    }
  | {
      kind: 'topup';
      product: BillingTopupProduct;
      provider: BillingProvider;
    };

// The checkout that is being created and the button that started it are
// matched by this key, so both sides must build it here.
export function buildBillingPlanCheckoutKey(
  provider: BillingProvider,
  productBid: string,
  action?: BillingSubscriptionCheckoutAction,
): string {
  return `plan:${provider}:${productBid}:${action || 'subscription'}`;
}

export function buildBillingTopupCheckoutKey(
  provider: BillingProvider,
  productBid: string,
): string {
  return `topup:${provider}:${productBid}`;
}

export function buildBillingCheckoutTargetKey(
  target: BillingCheckoutTarget,
): string {
  return target.kind === 'plan'
    ? buildBillingPlanCheckoutKey(
        target.provider,
        target.product.product_bid,
        target.action,
      )
    : buildBillingTopupCheckoutKey(target.provider, target.product.product_bid);
}

const QR_BILLING_PROVIDERS = new Set<BillingProvider>(['alipay', 'wechatpay']);

export function isQrBillingProvider(provider: BillingProvider): boolean {
  return QR_BILLING_PROVIDERS.has(provider);
}

export function resolveDefaultBillingQrChannel(
  provider: BillingProvider,
): BillingQrChannel {
  return provider === 'alipay' ? 'alipay_qr' : 'wx_pub_qr';
}

// `hasWaitingPlan`: a plan already waits behind the running one, so starting
// another plan now moves it behind the new period.
export function resolvePlanCheckoutDescriptionKey(
  action?: BillingSubscriptionCheckoutAction,
  hasWaitingPlan = false,
): string {
  if (action === 'preorder') {
    return 'module.billing.checkout.preorderDescription';
  }
  if (action === 'upgrade_immediate') {
    if (hasWaitingPlan) {
      return 'module.billing.checkout.upgradeWithPreorderDescription';
    }
    return 'module.billing.checkout.upgradeDescription';
  }
  return 'module.billing.checkout.planDescription';
}

export function resolveCheckoutDescriptionKey(
  target: BillingCheckoutTarget,
  hasWaitingPlan: boolean,
): string {
  return target.kind === 'plan'
    ? resolvePlanCheckoutDescriptionKey(target.action, hasWaitingPlan)
    : 'module.billing.checkout.topupDescription';
}

// Shown over the page while a Stripe checkout is created and opened.
export type BillingStripeRedirectState = {
  phase: 'creating' | 'redirecting';
  retryUrl?: string;
};

export type GlobalBillingProduct = BillingPlan | BillingTopupProduct;

// The global price list only sells through Stripe, so its key has no provider.
export function buildGlobalBillingCheckoutKey(
  product: GlobalBillingProduct,
): string {
  return `${product.product_type}:${product.product_bid}`;
}
