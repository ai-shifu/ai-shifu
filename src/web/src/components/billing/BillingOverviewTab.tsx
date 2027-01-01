import { requestFailureCategory } from '@/lib/toast-variant';
import { useState } from 'react';
import useSWR, { mutate as mutateSWRCache } from 'swr';
import { useTranslation } from 'react-i18next';
import { useShallow } from 'zustand/react/shallow';
import api from '@/api';
import { useEnvStore } from '@/store';
import { EnvStoreState } from '@/types/store';
import { toast } from '@/hooks/use-toast';
import { useBillingCheckout } from '@/hooks/use-billing-checkout';
import { useBillingOverview } from '@/hooks/use-billing-data';
import type {
  BillingAlert,
  BillingCatalog,
  BillingSubscription,
} from '@/types/billing';
import {
  BILLING_CATALOG_SWR_KEY,
  BILLING_PASSIVE_REQUEST_CONFIG,
  BILLING_WALLET_BUCKETS_SWR_KEY,
  buildBillingSwrKey,
  formatBillingCredits,
  formatBillingDateTime,
  formatBillingPrice,
  getBillingProductCampaignBonusCredits,
  hasBillingProductBonusCampaign,
  hasQueuedBillingPlan,
  isBillingSubscriptionActive,
  resolveBillingProductPayableAmount,
  resolveFirstAvailableBillingProvider,
  registerBillingTranslationUsage,
  resolveBillingQrChannelLabel,
  resolveBillingProductTitle,
  resolveBillingProviderLabel,
} from '@/lib/billing';
import {
  resolveCheckoutDescriptionKey,
  type BillingCheckoutTarget,
} from '@/lib/billing-checkout';
import { BillingAlertsBanner } from './BillingAlertsBanner';
import { BillingCheckoutDialog } from './BillingCheckoutDialog';
import { BillingOverviewShowcase } from './BillingOverviewShowcase';
import { BillingNativeQrDialog } from './BillingNativeQrDialog';
import { BillingStripeRedirectOverlay } from './BillingStripeRedirectOverlay';
import type { ShowcaseTab } from './BillingOverviewCards';

type BillingOverviewTabProps = {
  onOpenOrdersTab?: () => void;
};

function resolveCheckoutChannelLabel(
  t: ReturnType<typeof useTranslation>['t'],
  target: BillingCheckoutTarget | null,
): string {
  if (!target) {
    return '';
  }

  if (target.provider === 'alipay') {
    return resolveBillingQrChannelLabel(t, 'alipay_qr');
  }

  if (target.provider === 'wechatpay') {
    return resolveBillingQrChannelLabel(t, 'wx_pub_qr');
  }

  return resolveBillingProviderLabel(t, target.provider);
}

export function BillingOverviewTab({
  onOpenOrdersTab,
}: BillingOverviewTabProps = {}) {
  const { t, i18n } = useTranslation();
  registerBillingTranslationUsage(t);

  const {
    data: overview,
    error: overviewError,
    isLoading: overviewLoading,
    mutate: mutateOverview,
  } = useBillingOverview();
  const {
    data: catalog,
    error: catalogError,
    isLoading: catalogLoading,
  } = useSWR<BillingCatalog>(
    buildBillingSwrKey(BILLING_CATALOG_SWR_KEY),
    async () =>
      (await api.getBillingCatalog(
        {},
        BILLING_PASSIVE_REQUEST_CONFIG,
      )) as BillingCatalog,
    {
      revalidateOnFocus: true,
    },
  );
  const { paymentChannels, runtimeConfigLoaded, stripeEnabled } = useEnvStore(
    useShallow((state: EnvStoreState) => ({
      paymentChannels: state.paymentChannels,
      runtimeConfigLoaded: state.runtimeConfigLoaded,
      stripeEnabled: state.stripeEnabled,
    })),
  );

  async function refreshBillingData() {
    await Promise.all([
      mutateOverview(),
      mutateSWRCache(buildBillingSwrKey(BILLING_CATALOG_SWR_KEY)),
      mutateSWRCache(buildBillingSwrKey(BILLING_WALLET_BUCKETS_SWR_KEY)),
    ]);
  }

  const [showcaseTab, setShowcaseTab] = useState<ShowcaseTab>('plans');
  const hasWaitingPlan = hasQueuedBillingPlan(overview?.subscription);
  const checkout = useBillingCheckout({
    refreshBillingData,
    // The payment screen keeps the explanation the confirmation gave.
    hasWaitingPlan,
  });
  const { checkoutTarget, checkoutLoadingKey, qrCheckout, stripeRedirect } =
    checkout;
  const [subscriptionActionLoading, setSubscriptionActionLoading] = useState<
    'cancel' | 'resume' | ''
  >('');

  const normalizedPaymentChannels = (paymentChannels || []).map(channel =>
    channel.trim().toLowerCase(),
  );
  const stripeAvailable =
    normalizedPaymentChannels.includes('stripe') &&
    (stripeEnabled === 'true' || !runtimeConfigLoaded);
  const alipayAvailable = normalizedPaymentChannels.includes('alipay');
  const wechatpayAvailable = normalizedPaymentChannels.includes('wechatpay');
  const plans = catalog?.plans || [];
  const topups = catalog?.topups || [];
  const trialOffer = overview?.trial_offer;
  const activeSubscription = isBillingSubscriptionActive(overview?.subscription)
    ? overview.subscription
    : null;
  const currentPlan =
    plans.find(item => item.product_bid === activeSubscription?.product_bid) ||
    null;
  const pendingPreorderPlan =
    plans.find(
      item => item.product_bid === activeSubscription?.next_product_bid,
    ) || null;
  const monthlyPlans = plans.filter(
    product => product.billing_interval === 'month',
  );
  const yearlyPlans = plans.filter(
    product => product.billing_interval === 'year',
  );
  const hasActiveSubscription = Boolean(activeSubscription);
  const isTrialCurrentPlan = Boolean(
    hasActiveSubscription &&
    trialOffer?.product_bid &&
    activeSubscription?.product_bid === trialOffer.product_bid,
  );
  const firstAvailableTopup = topups[0]
    ? (() => {
        const provider = resolveFirstAvailableBillingProvider(
          stripeAvailable,
          alipayAvailable,
          wechatpayAvailable,
        );
        return provider ? { product: topups[0], provider } : null;
      })()
    : null;

  async function handleSubscriptionMutation(
    action: 'cancel' | 'resume',
    subscription: BillingSubscription,
  ) {
    setSubscriptionActionLoading(action);
    try {
      const nextSubscription =
        action === 'cancel'
          ? ((await api.cancelBillingSubscription({
              subscription_bid: subscription.subscription_bid,
            })) as BillingSubscription)
          : ((await api.resumeBillingSubscription({
              subscription_bid: subscription.subscription_bid,
            })) as BillingSubscription);

      await mutateOverview(currentOverview => {
        if (!currentOverview) {
          return currentOverview;
        }
        return {
          ...currentOverview,
          subscription: nextSubscription,
        };
      }, false);

      toast({
        title:
          action === 'cancel'
            ? t('module.billing.overview.feedback.cancelSuccess')
            : t('module.billing.overview.feedback.resumeSuccess'),
      });
    } catch (error: any) {
      toast({
        'data-failure-category': requestFailureCategory(
          error,
          error?.message ? 'operation' : 'unknown',
        ),
        title: error?.message || t('common.core.unknownError'),
        variant: 'destructive',
      });
    } finally {
      setSubscriptionActionLoading('');
    }
  }

  function handleAlertAction(alert: BillingAlert) {
    if (alert.action_type === 'checkout_topup') {
      if (firstAvailableTopup) {
        setShowcaseTab('topup');
        checkout.openCheckout({
          kind: 'topup',
          product: firstAvailableTopup.product,
          provider: firstAvailableTopup.provider,
        });
      }
      return;
    }

    if (alert.action_type === 'resume_subscription' && overview?.subscription) {
      void handleSubscriptionMutation('resume', overview.subscription);
      return;
    }

    if (alert.action_type === 'open_orders') {
      onOpenOrdersTab?.();
    }
  }

  const dialogPriceLabel = checkoutTarget
    ? formatBillingPrice(
        resolveBillingProductPayableAmount(checkoutTarget.product),
        checkoutTarget.product.currency,
        i18n.language,
      )
    : '';
  const dialogCreditsLabel = checkoutTarget
    ? hasBillingProductBonusCampaign(checkoutTarget.product)
      ? t('module.billing.checkout.bonusCreditsLabel', {
          baseCredits: formatBillingCredits(
            checkoutTarget.product.credit_amount,
            i18n.language,
          ),
          bonusCredits: formatBillingCredits(
            getBillingProductCampaignBonusCredits(checkoutTarget.product),
            i18n.language,
          ),
        })
      : formatBillingCredits(
          checkoutTarget.product.credit_amount,
          i18n.language,
        )
    : '';
  const dialogProviderLabel = checkoutTarget
    ? resolveCheckoutChannelLabel(t, checkoutTarget)
    : '';
  const dialogHasWaitingPlan =
    checkoutTarget?.kind === 'plan' &&
    checkoutTarget.action === 'upgrade_immediate' &&
    hasWaitingPlan;
  const dialogDescription = checkoutTarget
    ? t(resolveCheckoutDescriptionKey(checkoutTarget, dialogHasWaitingPlan))
    : '';
  const loadError = overviewError || catalogError;
  // Trial column hidden in the comparison table; keep trial data wiring so the
  // 15-day basic-plan grant flow can re-enable rendering by flipping this flag.
  const renderFreeCard = false;

  return (
    <section
      className='space-y-8'
      data-testid='billing-overview-tab'
    >
      {loadError ? (
        <div className='rounded-2xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700'>
          {t('module.billing.overview.loadError')}
        </div>
      ) : null}

      <BillingAlertsBanner
        alerts={overview?.billing_alerts || []}
        actionLoading={
          subscriptionActionLoading === 'resume' ? 'resume_subscription' : ''
        }
        isActionDisabled={alert => {
          if (alert.action_type === 'checkout_topup') {
            return !firstAvailableTopup;
          }
          if (alert.action_type === 'resume_subscription') {
            return !overview?.subscription;
          }
          if (alert.action_type === 'open_orders') {
            return !onOpenOrdersTab;
          }
          return false;
        }}
        onAlertAction={handleAlertAction}
      />

      {hasWaitingPlan &&
      activeSubscription?.next_product_bid &&
      pendingPreorderPlan ? (
        <div
          className='rounded-2xl border border-sky-200 bg-sky-50 px-4 py-3 text-sm text-sky-800'
          data-testid='billing-pending-preorder-banner'
        >
          {t('module.billing.package.preorder.pending', {
            plan: resolveBillingProductTitle(t, pendingPreorderPlan),
            date:
              formatBillingDateTime(
                activeSubscription.current_period_end_at,
                i18n.language,
              ) || t('module.billing.common.empty'),
          })}
        </div>
      ) : null}

      <BillingOverviewShowcase
        checkoutLoadingKey={checkoutLoadingKey}
        currentPlan={currentPlan}
        currentSubscription={activeSubscription}
        hasActiveSubscription={hasActiveSubscription}
        isTrialCurrentPlan={isTrialCurrentPlan}
        isLoading={overviewLoading || catalogLoading}
        monthlyPlans={monthlyPlans}
        orderedPlans={plans}
        alipayAvailable={alipayAvailable}
        renderFreeCard={renderFreeCard}
        showcaseTab={showcaseTab}
        stripeAvailable={stripeAvailable}
        topups={topups}
        trialOffer={trialOffer}
        wechatpayAvailable={wechatpayAvailable}
        yearlyPlans={yearlyPlans}
        onSelectPlanCheckout={(plan, provider, action) =>
          checkout.openCheckout({
            kind: 'plan',
            product: plan,
            provider,
            action,
          })
        }
        onSelectTopupCheckout={(product, provider) =>
          checkout.openCheckout({
            kind: 'topup',
            product,
            provider,
          })
        }
        onShowcaseTabChange={setShowcaseTab}
      />

      <BillingCheckoutDialog
        creditsLabel={dialogCreditsLabel}
        description={dialogDescription}
        isLoading={Boolean(checkoutLoadingKey)}
        open={Boolean(checkoutTarget)}
        priceLabel={dialogPriceLabel}
        productName={
          checkoutTarget
            ? resolveBillingProductTitle(t, checkoutTarget.product)
            : t('module.billing.checkout.productLabel')
        }
        providerLabel={dialogProviderLabel}
        agreed={checkout.checkoutAgreed}
        onConfirm={() => void checkout.confirmCheckout()}
        onAgreedChange={checkout.setCheckoutAgreed}
        onOpenChange={open => {
          if (!open) {
            checkout.closeCheckout();
          }
        }}
      />

      <BillingNativeQrDialog
        billingOrderBid={qrCheckout?.billingOrderBid || ''}
        amountInMinor={qrCheckout?.amountInMinor || 0}
        currency={qrCheckout?.currency || 'CNY'}
        description={qrCheckout?.description || ''}
        expiresInSeconds={qrCheckout?.expiresInSeconds ?? null}
        isLoading={Boolean(checkoutLoadingKey)}
        open={Boolean(qrCheckout)}
        productName={qrCheckout?.productName || ''}
        provider={qrCheckout?.provider || 'wechatpay'}
        qrUrl={qrCheckout?.qrUrl || ''}
        selectedChannel={qrCheckout?.selectedChannel || 'wx_pub_qr'}
        prepaidOffsetAmount={qrCheckout?.prepaidOffsetAmount || 0}
        agreed={checkout.checkoutAgreed}
        onChannelChange={channel => void checkout.changeQrChannel(channel)}
        onAgreedChange={checkout.setCheckoutAgreed}
        onOpenChange={open => {
          if (!open) {
            checkout.closeQrCheckout();
          }
        }}
      />

      <BillingStripeRedirectOverlay
        open={Boolean(stripeRedirect)}
        phase={stripeRedirect?.phase || 'creating'}
        retryUrl={stripeRedirect?.retryUrl}
        onRetry={checkout.retryStripeRedirect}
      />
    </section>
  );
}
