import { useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import api from '@/api';
import { useBillingQrPolling } from '@/hooks/use-billing-qr-polling';
import { toast } from '@/hooks/use-toast';
import { useTracking } from '@/hooks/use-tracking';
import {
  extractBillingQrCode,
  openBillingCheckoutUrl,
  resolveBillingProductPayableAmount,
  resolveBillingProductTitle,
} from '@/lib/billing';
import {
  buildCreatorBillingAttemptAnalytics,
  buildCreatorBillingResultAnalytics,
  buildCreatorBillingStatusAnalytics,
  CREATOR_BILLING_ANALYTICS_EVENTS,
  resolveCreatorBillingSyncObservation,
  trackCreatorBillingEventSafely,
  type CreatorBillingAnalyticsBaseInput,
  type CreatorBillingFailureCategory,
  type CreatorBillingStatus,
} from '@/lib/billing-analytics';
import {
  buildBillingCheckoutTargetKey,
  isQrBillingProvider,
  resolveCheckoutDescriptionKey,
  resolveDefaultBillingQrChannel,
  type BillingCheckoutTarget,
  type BillingStripeRedirectState,
} from '@/lib/billing-checkout';
import {
  rememberStripeBillingOrderForAnalytics,
  rememberStripeCheckoutSession,
} from '@/lib/stripe-storage';
import { requestFailureCategory } from '@/lib/toast-variant';
import type {
  BillingCheckoutResult,
  BillingProvider,
  BillingQrChannel,
  BillingSyncResult,
} from '@/types/billing';

export type BillingQrCheckoutState = {
  analyticsBase: CreatorBillingAnalyticsBaseInput;
  amountInMinor: number;
  billingOrderBid: string;
  currency: string;
  description: string;
  expiresInSeconds?: number | null;
  productName: string;
  provider: BillingProvider;
  qrUrl: string;
  selectedChannel: BillingQrChannel;
  prepaidOffsetAmount?: number;
};

type UseBillingCheckoutOptions = {
  // Reloads what a finished payment changes: overview, catalog and wallet.
  refreshBillingData: () => Promise<void>;
  // A plan already waits behind the running one.
  hasWaitingPlan?: boolean;
};

// The domestic checkout from a chosen product to a settled order: the
// confirmation dialog, the Stripe redirect or the native QR code with its
// polling, and the analytics of each step.
export function useBillingCheckout({
  refreshBillingData,
  hasWaitingPlan = false,
}: UseBillingCheckoutOptions) {
  const { t } = useTranslation();
  const { trackEvent } = useTracking();
  const [checkoutTarget, setCheckoutTarget] =
    useState<BillingCheckoutTarget | null>(null);
  const [checkoutLoadingKey, setCheckoutLoadingKey] = useState('');
  const [qrCheckout, setQrCheckout] = useState<BillingQrCheckoutState | null>(
    null,
  );
  const [checkoutAgreed, setCheckoutAgreed] = useState(false);
  const [stripeRedirect, setStripeRedirect] =
    useState<BillingStripeRedirectState | null>(null);
  // An order reports each status once and one terminal result, however many
  // times the dialog, the polling and a channel switch observe it.
  const reportedAnalyticsKeysRef = useRef(new Set<string>());

  function reportCheckoutResult(
    analyticsBase: CreatorBillingAnalyticsBaseInput,
    outcome: 'success' | 'failed' | 'cancelled',
    failureCategory?: CreatorBillingFailureCategory,
  ) {
    const resultKey = analyticsBase.billOrderBid
      ? `result:${analyticsBase.billOrderBid}`
      : '';
    if (resultKey && reportedAnalyticsKeysRef.current.has(resultKey)) {
      return;
    }
    if (resultKey) {
      reportedAnalyticsKeysRef.current.add(resultKey);
    }
    trackCreatorBillingEventSafely(
      trackEvent,
      CREATOR_BILLING_ANALYTICS_EVENTS.result,
      buildCreatorBillingResultAnalytics({
        ...analyticsBase,
        outcome,
        failureCategory,
      }),
    );
  }

  function reportCheckoutStatus(
    analyticsBase: CreatorBillingAnalyticsBaseInput,
    status: CreatorBillingStatus,
  ) {
    const statusKey = analyticsBase.billOrderBid
      ? `status:${analyticsBase.billOrderBid}:${status}`
      : '';
    if (statusKey && reportedAnalyticsKeysRef.current.has(statusKey)) {
      return;
    }
    if (statusKey) {
      reportedAnalyticsKeysRef.current.add(statusKey);
    }
    trackCreatorBillingEventSafely(
      trackEvent,
      CREATOR_BILLING_ANALYTICS_EVENTS.status,
      buildCreatorBillingStatusAnalytics({
        ...analyticsBase,
        status,
      }),
    );
  }

  function reportCheckoutSyncObservation(
    analyticsBase: CreatorBillingAnalyticsBaseInput,
    status: string,
  ) {
    const observation = resolveCreatorBillingSyncObservation(status);
    if (observation.event === 'result') {
      reportCheckoutResult(
        analyticsBase,
        observation.outcome,
        observation.failureCategory,
      );
      return true;
    }
    reportCheckoutStatus(analyticsBase, observation.status);
    return false;
  }

  useBillingQrPolling({
    open: Boolean(qrCheckout),
    billingOrderBid: qrCheckout?.billingOrderBid || '',
    onResolved: async result => {
      if (qrCheckout?.analyticsBase) {
        const resolvedAnalyticsBase = {
          ...qrCheckout.analyticsBase,
          billOrderBid: result.bill_order_bid,
        };
        reportCheckoutSyncObservation(resolvedAnalyticsBase, result.status);
      }
      await refreshBillingData();
      if (result.status !== 'pending') {
        setQrCheckout(null);
        setCheckoutAgreed(false);
      }
    },
  });

  async function handleCheckout() {
    if (!checkoutTarget) {
      return;
    }

    const checkoutChannel = isQrBillingProvider(checkoutTarget.provider)
      ? resolveDefaultBillingQrChannel(checkoutTarget.provider)
      : undefined;
    const analyticsBase: CreatorBillingAnalyticsBaseInput = {
      billingMarket: 'domestic',
      productType: checkoutTarget.kind,
      productBid: checkoutTarget.product.product_bid,
      productCode: checkoutTarget.product.product_code,
      billingInterval:
        checkoutTarget.kind === 'plan'
          ? checkoutTarget.product.billing_interval
          : 'one_time',
      priceAmount: resolveBillingProductPayableAmount(checkoutTarget.product),
      currency: checkoutTarget.product.currency,
      creditAmount: checkoutTarget.product.credit_amount,
      paymentProvider: checkoutTarget.provider,
      paymentChannel: checkoutChannel,
      checkoutAction:
        checkoutTarget.kind === 'topup'
          ? 'topup'
          : checkoutTarget.action || 'subscribe',
      sourceSurface: 'billing_overview',
      sourceTab: checkoutTarget.kind === 'plan' ? 'plans' : 'topup',
    };
    trackCreatorBillingEventSafely(
      trackEvent,
      CREATOR_BILLING_ANALYTICS_EVENTS.attempt,
      buildCreatorBillingAttemptAnalytics(analyticsBase),
    );

    const isStripeCheckout = checkoutTarget.provider === 'stripe';
    setCheckoutLoadingKey(buildBillingCheckoutTargetKey(checkoutTarget));
    if (isStripeCheckout) {
      setStripeRedirect({ phase: 'creating' });
    }
    let catchFailureCategory: CreatorBillingFailureCategory =
      'checkout_request_failed';
    let catchAnalyticsBase = analyticsBase;
    let terminalResultReported = false;
    try {
      let result: BillingCheckoutResult;

      if (checkoutTarget.kind === 'plan') {
        result = (await api.checkoutBillingSubscription({
          action: checkoutTarget.action,
          channel: checkoutChannel,
          payment_provider: checkoutTarget.provider,
          product_bid: checkoutTarget.product.product_bid,
        })) as BillingCheckoutResult;
      } else {
        result = (await api.checkoutBillingTopup({
          channel: checkoutChannel,
          payment_provider: checkoutTarget.provider,
          product_bid: checkoutTarget.product.product_bid,
        })) as BillingCheckoutResult;
      }

      const resolvedAnalyticsBase: CreatorBillingAnalyticsBaseInput = {
        ...analyticsBase,
        paymentProvider: result.provider,
        billOrderBid: result.bill_order_bid,
      };
      catchAnalyticsBase = resolvedAnalyticsBase;

      if (result.status === 'unsupported') {
        reportCheckoutResult(resolvedAnalyticsBase, 'failed', 'unsupported');
        terminalResultReported = true;
        setStripeRedirect(null);
        toast({
          'data-failure-category': 'billing',
          title: t('module.billing.checkout.unsupported'),
          variant: 'destructive',
        });
        setCheckoutTarget(null);
        setCheckoutAgreed(false);
        return;
      }

      if (result.status === 'paid') {
        reportCheckoutResult(resolvedAnalyticsBase, 'success');
        terminalResultReported = true;
        await refreshBillingData();
        setStripeRedirect(null);
        toast({
          title: t('module.billing.checkout.completed'),
        });
        setCheckoutTarget(null);
        setCheckoutAgreed(false);
        return;
      }
      if (result.status === 'failed') {
        reportCheckoutResult(resolvedAnalyticsBase, 'failed', 'payment_failed');
        terminalResultReported = true;
      }

      const resolvedProvider = result.provider;
      if (resolvedProvider === 'stripe' && result.redirect_url) {
        setStripeRedirect({
          phase: 'redirecting',
          retryUrl: result.redirect_url,
        });
        rememberStripeBillingOrderForAnalytics(result.bill_order_bid);
        if (result.checkout_session_id) {
          rememberStripeCheckoutSession(
            result.checkout_session_id,
            result.bill_order_bid,
          );
        }
        setCheckoutTarget(null);
        setCheckoutAgreed(false);
        catchFailureCategory = 'redirect_failed';
        reportCheckoutStatus(resolvedAnalyticsBase, 'pending');
        openBillingCheckoutUrl(result.redirect_url);
        return;
      }
      if (resolvedProvider === 'stripe') {
        reportCheckoutResult(
          resolvedAnalyticsBase,
          'failed',
          'missing_redirect',
        );
        terminalResultReported = true;
        setStripeRedirect(null);
        toast({
          'data-failure-category': 'billing',
          title: t('module.billing.checkout.unsupported'),
          variant: 'destructive',
        });
        setCheckoutTarget(null);
        setCheckoutAgreed(false);
        return;
      }

      if (isQrBillingProvider(resolvedProvider)) {
        setStripeRedirect(null);
        const preferredChannel =
          checkoutChannel || resolveDefaultBillingQrChannel(resolvedProvider);
        const qrCode = extractBillingQrCode(result, preferredChannel);
        if (!qrCode) {
          reportCheckoutStatus(
            {
              ...resolvedAnalyticsBase,
              paymentChannel: preferredChannel,
            },
            'confirmation_failed',
          );
          setStripeRedirect(null);
          toast({
            'data-failure-category': 'billing',
            title: t('module.billing.checkout.unsupported'),
            variant: 'destructive',
          });
          return;
        }

        setQrCheckout({
          analyticsBase: {
            ...resolvedAnalyticsBase,
            paymentChannel: qrCode.channel,
          },
          amountInMinor:
            result.payable_amount ??
            resolveBillingProductPayableAmount(checkoutTarget.product),
          billingOrderBid: result.bill_order_bid,
          currency: result.currency || checkoutTarget.product.currency,
          description: t(
            resolveCheckoutDescriptionKey(checkoutTarget, hasWaitingPlan),
          ),
          expiresInSeconds: result.expires_in_seconds,
          productName: resolveBillingProductTitle(t, checkoutTarget.product),
          provider: resolvedProvider,
          qrUrl: qrCode.url,
          selectedChannel: qrCode.channel,
          prepaidOffsetAmount: result.prepaid_offset_amount || 0,
        });
        reportCheckoutStatus(
          {
            ...resolvedAnalyticsBase,
            paymentChannel: qrCode.channel,
          },
          'pending',
        );
        setCheckoutTarget(null);
        return;
      }

      reportCheckoutResult(resolvedAnalyticsBase, 'failed', 'unsupported');
      terminalResultReported = true;
      setStripeRedirect(null);
      toast({
        'data-failure-category': 'billing',
        title: t('module.billing.checkout.unsupported'),
        variant: 'destructive',
      });
      setCheckoutTarget(null);
      setCheckoutAgreed(false);
    } catch (error: any) {
      if (!terminalResultReported) {
        reportCheckoutResult(
          catchAnalyticsBase,
          'failed',
          catchFailureCategory,
        );
      }
      setStripeRedirect(null);
      toast({
        'data-failure-category': requestFailureCategory(
          error,
          error?.message ? 'operation' : 'unknown',
        ),
        title: error?.message || t('common.core.unknownError'),
        variant: 'destructive',
      });
    } finally {
      setCheckoutLoadingKey('');
    }
  }

  async function handleQrChannelChange(channel: BillingQrChannel) {
    if (!qrCheckout) {
      return;
    }

    setCheckoutLoadingKey(`qr:${qrCheckout.billingOrderBid}:${channel}`);
    let terminalResultReported = false;
    try {
      const syncResult = (await api.syncBillingOrder({
        bill_order_bid: qrCheckout.billingOrderBid,
      })) as BillingSyncResult;
      if (syncResult.status !== 'pending') {
        const resolvedAnalyticsBase = {
          ...qrCheckout.analyticsBase,
          billOrderBid: syncResult.bill_order_bid,
        };
        terminalResultReported = reportCheckoutSyncObservation(
          resolvedAnalyticsBase,
          syncResult.status,
        );
        await refreshBillingData();
        if (syncResult.status === 'paid') {
          toast({
            title: t('module.billing.checkout.completed'),
          });
        }
        setQrCheckout(null);
        setCheckoutAgreed(false);
        return;
      }

      const result = (await api.checkoutBillingOrder({
        bill_order_bid: qrCheckout.billingOrderBid,
        channel,
      })) as BillingCheckoutResult;
      if (result.status === 'paid') {
        reportCheckoutResult(
          {
            ...qrCheckout.analyticsBase,
            paymentProvider: result.provider,
            paymentChannel: channel,
            billOrderBid: result.bill_order_bid,
          },
          'success',
        );
        terminalResultReported = true;
        await refreshBillingData();
        toast({
          title: t('module.billing.checkout.completed'),
        });
        setQrCheckout(null);
        setCheckoutAgreed(false);
        return;
      }
      const refreshedAnalyticsBase = {
        ...qrCheckout.analyticsBase,
        paymentProvider: result.provider,
        paymentChannel: channel,
        billOrderBid: result.bill_order_bid,
      };
      if (result.status === 'failed' || result.status === 'unsupported') {
        reportCheckoutResult(
          refreshedAnalyticsBase,
          'failed',
          result.status === 'failed' ? 'payment_failed' : 'unsupported',
        );
        terminalResultReported = true;
      }
      const qrCode = extractBillingQrCode(result, channel);
      if (!qrCode) {
        reportCheckoutStatus(refreshedAnalyticsBase, 'confirmation_failed');
        toast({
          'data-failure-category': 'billing',
          title: t('module.billing.checkout.unsupported'),
          variant: 'destructive',
        });
        return;
      }

      setQrCheckout(current =>
        current
          ? {
              ...current,
              analyticsBase: {
                ...current.analyticsBase,
                paymentProvider: result.provider,
                paymentChannel: qrCode.channel,
                billOrderBid: result.bill_order_bid,
              },
              billingOrderBid: result.bill_order_bid,
              expiresInSeconds: result.expires_in_seconds,
              provider: result.provider,
              qrUrl: qrCode.url,
              selectedChannel: qrCode.channel,
            }
          : current,
      );
      reportCheckoutStatus(
        {
          ...qrCheckout.analyticsBase,
          paymentProvider: result.provider,
          paymentChannel: qrCode.channel,
          billOrderBid: result.bill_order_bid,
        },
        'pending',
      );
    } catch (error: any) {
      if (!terminalResultReported) {
        reportCheckoutStatus(qrCheckout.analyticsBase, 'confirmation_failed');
      }
      toast({
        'data-failure-category': requestFailureCategory(
          error,
          error?.message ? 'operation' : 'unknown',
        ),
        title: error?.message || t('common.core.unknownError'),
        variant: 'destructive',
      });
    } finally {
      setCheckoutLoadingKey('');
    }
  }

  function openCheckout(target: BillingCheckoutTarget) {
    setCheckoutAgreed(false);
    setCheckoutTarget(target);
  }

  function closeCheckout() {
    setCheckoutTarget(null);
    setCheckoutAgreed(false);
  }

  function closeQrCheckout() {
    void refreshBillingData();
    setQrCheckout(null);
    setCheckoutAgreed(false);
  }

  function retryStripeRedirect() {
    if (stripeRedirect?.retryUrl) {
      openBillingCheckoutUrl(stripeRedirect.retryUrl);
    }
  }

  return {
    checkoutTarget,
    checkoutAgreed,
    checkoutLoadingKey,
    qrCheckout,
    stripeRedirect,
    setCheckoutAgreed,
    openCheckout,
    closeCheckout,
    confirmCheckout: handleCheckout,
    changeQrChannel: handleQrChannelChange,
    closeQrCheckout,
    retryStripeRedirect,
  };
}
