import { useCallback, useState } from 'react';
import { useTranslation } from 'react-i18next';
import api from '@/api';
import { toast } from '@/hooks/use-toast';
import { useTracking } from '@/hooks/use-tracking';
import { openBillingCheckoutUrl } from '@/lib/billing';
import {
  buildCreatorBillingAttemptAnalytics,
  buildCreatorBillingResultAnalytics,
  buildCreatorBillingStatusAnalytics,
  CREATOR_BILLING_ANALYTICS_EVENTS,
  trackCreatorBillingEventSafely,
  type CreatorBillingAnalyticsBaseInput,
  type CreatorBillingFailureCategory,
} from '@/lib/billing-analytics';
import {
  buildGlobalBillingCheckoutKey,
  type BillingStripeRedirectState,
  type GlobalBillingProduct,
} from '@/lib/billing-checkout';
import { rememberStripeBillingOrderForAnalytics } from '@/lib/stripe-storage';
import type {
  BillingCheckoutResult,
  BillingSubscriptionCheckoutAction,
} from '@/types/billing';

export type GlobalBillingCheckoutSourceTab = 'plans' | 'credit_packs';

const STRIPE_PAYMENT_PROVIDER = 'stripe' as const;

type UseGlobalBillingCheckoutOptions = {
  // A plan checkout depends on the current subscription, so it waits for the
  // billing overview; a credit pack does not.
  hasResolvedOverview: boolean;
};

// The global checkout: every product is paid through a Stripe redirect.
export function useGlobalBillingCheckout({
  hasResolvedOverview,
}: UseGlobalBillingCheckoutOptions) {
  const { t } = useTranslation();
  const { trackEvent } = useTracking();
  const [checkoutLoadingKey, setCheckoutLoadingKey] = useState('');
  const [stripeRedirect, setStripeRedirect] =
    useState<BillingStripeRedirectState | null>(null);

  const startCheckout = useCallback(
    async ({
      product,
      sourceTab,
      checkoutAction,
    }: {
      product: GlobalBillingProduct;
      sourceTab: GlobalBillingCheckoutSourceTab;
      checkoutAction?: BillingSubscriptionCheckoutAction;
    }) => {
      if (product.product_type === 'plan' && !hasResolvedOverview) {
        toast({
          title: t('common.core.requestFailed'),
          variant: 'destructive',
        });
        return;
      }

      const analyticsBase: CreatorBillingAnalyticsBaseInput = {
        billingMarket: 'global',
        productType: product.product_type,
        productBid: product.product_bid,
        productCode: product.product_code,
        billingInterval:
          product.product_type === 'plan'
            ? product.billing_interval
            : 'one_time',
        priceAmount: product.price_amount,
        currency: product.currency,
        creditAmount: product.credit_amount,
        paymentProvider: STRIPE_PAYMENT_PROVIDER,
        checkoutAction:
          product.product_type === 'topup'
            ? 'topup'
            : checkoutAction || 'subscribe',
        sourceSurface: 'global_pricing',
        sourceTab,
      };
      const attemptPayload = buildCreatorBillingAttemptAnalytics(analyticsBase);
      trackCreatorBillingEventSafely(
        trackEvent,
        CREATOR_BILLING_ANALYTICS_EVENTS.attempt,
        attemptPayload,
      );

      setCheckoutLoadingKey(buildGlobalBillingCheckoutKey(product));
      setStripeRedirect({ phase: 'creating' });
      let failureCategory: CreatorBillingFailureCategory =
        'checkout_request_failed';
      let catchAnalyticsBase = analyticsBase;
      let terminalResultReported = false;
      try {
        let result: BillingCheckoutResult;
        if (product.product_type === 'plan') {
          result = (await api.checkoutBillingSubscription({
            ...(checkoutAction ? { action: checkoutAction } : {}),
            payment_provider: STRIPE_PAYMENT_PROVIDER,
            product_bid: product.product_bid,
          })) as BillingCheckoutResult;
        } else {
          result = (await api.checkoutBillingTopup({
            payment_provider: STRIPE_PAYMENT_PROVIDER,
            product_bid: product.product_bid,
          })) as BillingCheckoutResult;
        }

        const resolvedAnalyticsBase = {
          ...analyticsBase,
          paymentProvider: result.provider,
          billOrderBid: result.bill_order_bid,
        };
        catchAnalyticsBase = resolvedAnalyticsBase;

        if (result.status === 'paid') {
          trackCreatorBillingEventSafely(
            trackEvent,
            CREATOR_BILLING_ANALYTICS_EVENTS.result,
            buildCreatorBillingResultAnalytics({
              ...resolvedAnalyticsBase,
              outcome: 'success',
            }),
          );
          terminalResultReported = true;
        } else if (
          result.status === 'unsupported' ||
          result.status === 'failed'
        ) {
          trackCreatorBillingEventSafely(
            trackEvent,
            CREATOR_BILLING_ANALYTICS_EVENTS.result,
            buildCreatorBillingResultAnalytics({
              ...resolvedAnalyticsBase,
              outcome: 'failed',
              failureCategory:
                result.status === 'unsupported'
                  ? 'unsupported'
                  : 'payment_failed',
            }),
          );
          terminalResultReported = true;
        } else if (!result.redirect_url) {
          trackCreatorBillingEventSafely(
            trackEvent,
            CREATOR_BILLING_ANALYTICS_EVENTS.result,
            buildCreatorBillingResultAnalytics({
              ...resolvedAnalyticsBase,
              outcome: 'failed',
              failureCategory: 'missing_redirect',
            }),
          );
          terminalResultReported = true;
        }

        if (result.status === 'unsupported' || !result.redirect_url) {
          setStripeRedirect(null);
          toast({
            'data-failure-category': 'billing',
            title: t('module.billing.checkout.unsupported'),
            variant: 'destructive',
          });
          return;
        }

        setStripeRedirect({
          phase: 'redirecting',
          retryUrl: result.redirect_url,
        });
        if (result.provider === 'stripe') {
          rememberStripeBillingOrderForAnalytics(result.bill_order_bid);
        }
        failureCategory = 'redirect_failed';
        trackCreatorBillingEventSafely(
          trackEvent,
          CREATOR_BILLING_ANALYTICS_EVENTS.status,
          buildCreatorBillingStatusAnalytics({
            ...resolvedAnalyticsBase,
            status: 'pending',
          }),
        );
        openBillingCheckoutUrl(result.redirect_url);
      } catch (error: any) {
        if (!terminalResultReported) {
          trackCreatorBillingEventSafely(
            trackEvent,
            CREATOR_BILLING_ANALYTICS_EVENTS.result,
            buildCreatorBillingResultAnalytics({
              ...catchAnalyticsBase,
              outcome: 'failed',
              failureCategory,
            }),
          );
        }
        setStripeRedirect(null);
        toast({
          title: error?.message || t('common.core.requestFailed'),
          variant: 'destructive',
        });
      } finally {
        setCheckoutLoadingKey('');
      }
    },
    [hasResolvedOverview, t, trackEvent],
  );

  function retryStripeRedirect() {
    if (stripeRedirect?.retryUrl) {
      openBillingCheckoutUrl(stripeRedirect.retryUrl);
    }
  }

  return {
    checkoutLoadingKey,
    stripeRedirect,
    startCheckout,
    retryStripeRedirect,
  };
}
