import type { BillingPlan, BillingTopupProduct } from '@/types/billing';
import {
  buildBillingCheckoutTargetKey,
  buildBillingPlanCheckoutKey,
  buildBillingTopupCheckoutKey,
  buildGlobalBillingCheckoutKey,
  isQrBillingProvider,
  resolveCheckoutDescriptionKey,
  resolveDefaultBillingQrChannel,
} from './billing-checkout';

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

describe('billing checkout keys', () => {
  test('a plan key names the provider, the plan and the action', () => {
    expect(buildBillingPlanCheckoutKey('stripe', 'plan-1')).toBe(
      'plan:stripe:plan-1:subscription',
    );
    expect(buildBillingPlanCheckoutKey('alipay', 'plan-1', 'preorder')).toBe(
      'plan:alipay:plan-1:preorder',
    );
    expect(
      buildBillingPlanCheckoutKey('wechatpay', 'plan-1', 'upgrade_immediate'),
    ).toBe('plan:wechatpay:plan-1:upgrade_immediate');
  });

  test('a top-up key names the provider and the product', () => {
    expect(buildBillingTopupCheckoutKey('wechatpay', 'topup-1')).toBe(
      'topup:wechatpay:topup-1',
    );
  });

  test('the key of a checkout target is the key of its button', () => {
    expect(
      buildBillingCheckoutTargetKey({
        kind: 'plan',
        product: PLAN,
        provider: 'alipay',
        action: 'preorder',
      }),
    ).toBe(buildBillingPlanCheckoutKey('alipay', 'plan-1', 'preorder'));
    expect(
      buildBillingCheckoutTargetKey({
        kind: 'plan',
        product: PLAN,
        provider: 'stripe',
      }),
    ).toBe(buildBillingPlanCheckoutKey('stripe', 'plan-1'));
    expect(
      buildBillingCheckoutTargetKey({
        kind: 'topup',
        product: TOPUP,
        provider: 'wechatpay',
      }),
    ).toBe(buildBillingTopupCheckoutKey('wechatpay', 'topup-1'));
  });

  test('a global key names the product only', () => {
    expect(buildGlobalBillingCheckoutKey(PLAN)).toBe('plan:plan-1');
    expect(buildGlobalBillingCheckoutKey(TOPUP)).toBe('topup:topup-1');
  });
});

describe('native QR providers', () => {
  test('Alipay and WeChat Pay pay with a QR code', () => {
    expect(isQrBillingProvider('alipay')).toBe(true);
    expect(isQrBillingProvider('wechatpay')).toBe(true);
    expect(isQrBillingProvider('stripe')).toBe(false);
    expect(isQrBillingProvider('manual')).toBe(false);
    expect(isQrBillingProvider('pingxx')).toBe(false);
  });

  test('each provider starts on its own QR channel', () => {
    expect(resolveDefaultBillingQrChannel('alipay')).toBe('alipay_qr');
    expect(resolveDefaultBillingQrChannel('wechatpay')).toBe('wx_pub_qr');
  });
});

describe('resolveCheckoutDescriptionKey', () => {
  const planTarget = (action?: 'preorder' | 'upgrade_immediate') => ({
    kind: 'plan' as const,
    product: PLAN,
    provider: 'alipay' as const,
    action,
  });

  test.each<
    [string, 'preorder' | 'upgrade_immediate' | undefined, boolean, string]
  >([
    ['a first subscription', undefined, false, 'planDescription'],
    ['a first subscription', undefined, true, 'planDescription'],
    ['a preorder', 'preorder', false, 'preorderDescription'],
    ['a preorder', 'preorder', true, 'preorderDescription'],
    ['an upgrade', 'upgrade_immediate', false, 'upgradeDescription'],
    [
      'an upgrade over a prepaid cycle',
      'upgrade_immediate',
      true,
      'upgradeWithPreorderDescription',
    ],
  ])('%s (prepaid offset: %s)', (_name, action, hasPrepaidOffset, key) => {
    expect(
      resolveCheckoutDescriptionKey(planTarget(action), hasPrepaidOffset),
    ).toBe(`module.billing.checkout.${key}`);
  });

  test('a top-up has one description', () => {
    const target = {
      kind: 'topup' as const,
      product: TOPUP,
      provider: 'wechatpay' as const,
    };

    expect(resolveCheckoutDescriptionKey(target, false)).toBe(
      'module.billing.checkout.topupDescription',
    );
    expect(resolveCheckoutDescriptionKey(target, true)).toBe(
      'module.billing.checkout.topupDescription',
    );
  });
});
