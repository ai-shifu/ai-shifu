import React, { useMemo } from 'react';
import { QuestionMarkCircleIcon } from '@heroicons/react/24/outline';
import { useTranslation } from 'react-i18next';
import api from '@/api';
import { Button } from '@/components/ui/Button';
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/AlertDialog';
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/Card';
import { Skeleton } from '@/components/ui/Skeleton';
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from '@/components/ui/Tooltip';
import {
  useBillingOverview,
  useBillingWalletBuckets,
} from '@/hooks/use-billing-data';
import { useTracking } from '@/hooks/use-tracking';
import { toast } from '@/hooks/use-toast';
import type {
  BillingCreditBalance,
  BillingSubscription,
  BillingWalletBucket,
} from '@/types/billing';
import {
  formatBillingCreditBalance,
  isBillingPlanExpired,
  isBillingSubscriptionActive,
  formatBillingCompactDateTime,
  parseBillingDateValue,
  registerBillingTranslationUsage,
  resolveBillingBucketCategoryLabel,
} from '@/lib/billing';

type BillingCreditDetailsPanelProps = {
  onUpgrade?: () => void;
  showSubscriptionManagement?: boolean;
};

const SUBSCRIPTION_RENEWAL_EVENTS = {
  attempt: 'creator_subscription_renewal_attempt',
  result: 'creator_subscription_renewal_result',
} as const;

// Older servers return the total in the overview but only expose individual buckets.
function buildLegacyBalances(
  buckets: BillingWalletBucket[],
  hasActiveSubscription: boolean,
  now = new Date(),
): BillingCreditBalance[] {
  const groups = new Map<string, BillingCreditBalance>();
  for (const bucket of buckets) {
    const start = parseBillingDateValue(bucket.effective_from);
    if (
      bucket.status !== 'active' ||
      bucket.available_credits <= 0 ||
      (start && start > now)
    ) {
      continue;
    }

    const expiry = parseBillingDateValue(bucket.effective_to);
    const expired = !!expiry && expiry <= now;
    let category: BillingCreditBalance['category'] = bucket.category;
    let status: BillingCreditBalance['status'] = 'available';
    if (category === 'topup') {
      if (!hasActiveSubscription) status = 'frozen';
      else if (expired) status = 'unavailable';
    } else {
      if (expired) continue;
      if (bucket.source_type === 'gift' || bucket.source_type === 'manual') {
        category = 'gift';
      } else if (!hasActiveSubscription) {
        continue;
      }
    }

    const effective_to =
      category === 'topup' ? null : (expiry?.toISOString() ?? null);
    const key = `${category}:${status}:${effective_to}`;
    const group = groups.get(key) ?? {
      category,
      status,
      effective_to,
      amount: 0,
    };
    group.amount += Number(bucket.available_credits);
    groups.set(key, group);
  }
  return Array.from(groups.values()).sort((a, b) =>
    a.effective_to && b.effective_to
      ? a.effective_to.localeCompare(b.effective_to)
      : Number(!a.effective_to) - Number(!b.effective_to),
  );
}

const BALANCE_ROW_CLASS =
  'grid grid-cols-[minmax(0,1fr)_minmax(0,0.85fr)_minmax(0,1.25fr)] items-center [overflow-wrap:anywhere] sm:grid-cols-[1.4fr_0.7fr_0.9fr] border-b border-[var(--base-border,#E5E5E5)]';

const CATEGORY_ORDER: BillingCreditBalance['category'][] = [
  'subscription',
  'gift',
  'topup',
];

function buildSummaryRows(
  balances: BillingCreditBalance[],
): BillingCreditBalance[] {
  return CATEGORY_ORDER.flatMap<BillingCreditBalance>(category => {
    const rows = balances.filter(
      row => row.category === category && row.amount > 0,
    );
    if (rows.length || category === 'gift') return rows;
    return [{ category, amount: 0, effective_to: null, status: 'available' }];
  });
}

function CategoryValidityCell({
  row,
  planExpired,
}: {
  row: BillingCreditBalance;
  planExpired: boolean;
}) {
  const { t, i18n } = useTranslation();
  if (row.amount <= 0) {
    return (
      <>
        {row.category === 'subscription' && planExpired
          ? t('module.billing.sidebar.expired')
          : t('module.billing.details.emptyValidityLabel')}
      </>
    );
  }
  if (row.category !== 'topup') {
    if (row.effective_to) {
      return (
        <>{formatBillingCompactDateTime(row.effective_to, i18n.language)}</>
      );
    }
    return (
      <>
        {row.category === 'subscription'
          ? t('module.billing.details.followsPlan')
          : t('module.billing.ledger.neverExpires')}
      </>
    );
  }
  const topupAvailabilityLabel = t(
    'module.billing.details.topupAvailabilityLabel',
  );
  if (row.status !== 'available') {
    return <>{topupAvailabilityLabel}</>;
  }
  const topupAvailabilityTooltip = t(
    'module.billing.details.topupAvailabilityTooltip',
  );
  return (
    <div className='flex items-center justify-end gap-1.5'>
      <span>{topupAvailabilityLabel}</span>
      <TooltipProvider delayDuration={0}>
        <Tooltip>
          <TooltipTrigger asChild>
            <button
              aria-label={topupAvailabilityTooltip}
              className='inline-flex h-4 w-4 items-center justify-center text-muted-foreground transition-colors hover:text-foreground'
              data-testid='billing-topup-validity-tooltip-trigger'
              type='button'
            >
              <QuestionMarkCircleIcon className='h-4 w-4' />
            </button>
          </TooltipTrigger>
          <TooltipContent className='max-w-56 text-left leading-5'>
            {topupAvailabilityTooltip}
          </TooltipContent>
        </Tooltip>
      </TooltipProvider>
    </div>
  );
}

export function BillingCreditDetailsPanel({
  onUpgrade,
  showSubscriptionManagement = false,
}: BillingCreditDetailsPanelProps) {
  const { t, i18n } = useTranslation();
  const { trackEvent } = useTracking();
  const [pendingAction, setPendingAction] = React.useState<
    'cancel' | 'resume' | null
  >(null);
  const [isSubmitting, setIsSubmitting] = React.useState(false);
  registerBillingTranslationUsage(t);
  const {
    data: overview,
    error: overviewError,
    isLoading: overviewLoading,
    mutate: refreshOverview,
  } = useBillingOverview();
  const needsLegacyBuckets = !!overview && !overview.credit_balances;
  const {
    data: bucketList,
    error: bucketsError,
    isLoading: bucketsLoading,
    mutate: refreshWalletBuckets,
  } = useBillingWalletBuckets(needsLegacyBuckets);
  const subscription = overview?.subscription;
  const expired = isBillingPlanExpired(subscription);
  const hasActiveSubscription =
    isBillingSubscriptionActive(subscription) && !expired;

  React.useEffect(() => {
    if (!needsLegacyBuckets || overviewLoading || !overview?.creator_bid) {
      return;
    }

    void refreshWalletBuckets?.();
  }, [
    overview?.creator_bid,
    overview?.wallet?.available_credits,
    overview?.wallet?.reserved_credits,
    overview?.subscription?.status,
    overview?.subscription?.current_period_end_at,
    overviewLoading,
    needsLegacyBuckets,
    refreshWalletBuckets,
  ]);

  const loading = overviewLoading || (needsLegacyBuckets && bucketsLoading);
  const loadError = overviewError || (needsLegacyBuckets && bucketsError);
  const summaryRows = useMemo(() => {
    if (loadError || !overview) return [];
    return buildSummaryRows(
      overview.credit_balances ??
        buildLegacyBalances(bucketList?.items ?? [], hasActiveSubscription),
    );
  }, [loadError, overview, bucketList?.items, hasActiveSubscription]);
  const totalCreditsLabel =
    overview?.wallet.available_credits == null
      ? t('module.billing.sidebar.placeholderValue')
      : formatBillingCreditBalance(
          overview.wallet.available_credits,
          i18n.language,
        );
  const subscriptionPeriodEndLabel = formatBillingCompactDateTime(
    subscription?.current_period_end_at,
    i18n.language,
  );
  const manageableSubscription =
    showSubscriptionManagement &&
    subscription?.billing_provider === 'stripe' &&
    hasActiveSubscription &&
    subscriptionPeriodEndLabel
      ? subscription
      : null;
  const currentPlanLabel = manageableSubscription?.product_name_key
    ? t(manageableSubscription.product_name_key)
    : t('module.billing.common.empty');
  const isPaused = manageableSubscription?.status === 'paused';
  const isResumeState = Boolean(
    manageableSubscription?.cancel_at_period_end ||
    manageableSubscription?.status === 'cancel_scheduled' ||
    manageableSubscription?.status === 'paused',
  );

  const reportBillingEvent = React.useCallback(
    (
      eventName:
        | 'creator_credit_breakdown_view'
        | (typeof SUBSCRIPTION_RENEWAL_EVENTS)[keyof typeof SUBSCRIPTION_RENEWAL_EVENTS],
      payload: Record<string, string>,
    ) => {
      try {
        void Promise.resolve(trackEvent(eventName, payload)).catch(() => {});
      } catch {
        // Keep both credit details and subscription actions usable offline.
      }
    },
    [trackEvent],
  );

  const reportedBreakdown = React.useRef(false);
  React.useEffect(() => {
    if (
      reportedBreakdown.current ||
      loading ||
      loadError ||
      !overview?.creator_bid ||
      !overview.credit_balances
    ) {
      return;
    }
    reportedBreakdown.current = true;
    reportBillingEvent('creator_credit_breakdown_view', {});
  }, [
    loading,
    loadError,
    overview?.creator_bid,
    overview?.credit_balances,
    reportBillingEvent,
  ]);

  async function handleSubscriptionMutation() {
    if (!manageableSubscription || !pendingAction || isSubmitting) {
      return;
    }
    const action = pendingAction;
    const analyticsPayload = {
      action,
      source_surface: 'credit_details',
      payment_provider: 'stripe',
      subscription_bid: manageableSubscription.subscription_bid,
    };
    setIsSubmitting(true);
    try {
      reportBillingEvent(SUBSCRIPTION_RENEWAL_EVENTS.attempt, analyticsPayload);
      const nextSubscription = (await (action === 'cancel'
        ? api.cancelBillingSubscription({
            subscription_bid: manageableSubscription.subscription_bid,
          })
        : api.resumeBillingSubscription({
            subscription_bid: manageableSubscription.subscription_bid,
          }))) as BillingSubscription;
      await refreshOverview?.(
        current =>
          current ? { ...current, subscription: nextSubscription } : current,
        false,
      );
      reportBillingEvent(SUBSCRIPTION_RENEWAL_EVENTS.result, {
        ...analyticsPayload,
        outcome: 'success',
      });
      toast({
        title: t(
          action === 'cancel'
            ? 'module.billing.details.subscription.cancelSuccess'
            : 'module.billing.details.subscription.resumeSuccess',
        ),
      });
      setPendingAction(null);
    } catch {
      reportBillingEvent(SUBSCRIPTION_RENEWAL_EVENTS.result, {
        ...analyticsPayload,
        outcome: 'failed',
      });
      toast({
        'data-failure-category': 'unknown',
        title: t('common.core.unknownError'),
        variant: 'destructive',
      });
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <section
      className='space-y-6'
      data-testid='billing-credit-details-panel'
    >
      <Card className='gap-[var(--spacing-6,24px)] overflow-hidden rounded-[var(--border-radius-rounded-lg,10px)] border border-[var(--base-border,#E5E5E5)] bg-[#F6FAFF] shadow-[var(--shadow-xs-offset-x,0)_var(--shadow-xs-offset-y,1px)_var(--shadow-xs-blur-radius,2px)_var(--shadow-xs-spread-radius,0)_var(--shadow-xs-color,rgba(0,0,0,0.05))]'>
        <CardHeader className='gap-6 px-6 pb-0 pt-6 md:flex-row md:items-start md:justify-between'>
          <div className='space-y-1.5'>
            <div className='flex flex-wrap items-end gap-4'>
              <CardTitle className='text-[length:var(--text-2xl-font-size,24px)] font-[var(--font-weight-semibold,600)] leading-[var(--text-2xl-line-height,32px)] tracking-[var(--typography-components-h3-letter-spacing,-0.4px)] text-[var(--base-card-foreground,#0A0A0A)]'>
                {t('module.billing.details.totalCreditsLabel')}
              </CardTitle>
              {overviewLoading ? (
                <Skeleton className='h-12 w-36 rounded-xl' />
              ) : (
                <div className='text-[length:var(--text-2xl-font-size,24px)] font-[var(--font-weight-semibold,600)] leading-[var(--text-2xl-line-height,32px)] tracking-[var(--typography-components-h3-letter-spacing,-0.4px)] text-[var(--base-card-foreground,#0A0A0A)]'>
                  {totalCreditsLabel}
                </div>
              )}
            </div>
            <CardDescription className='max-w-3xl text-[length:var(--text-sm-font-size,14px)] font-[var(--font-weight-normal,400)] leading-[var(--text-sm-line-height,20px)] text-[var(--base-muted-foreground,#737373)]'>
              {t('module.billing.details.totalCreditsDescription')}
            </CardDescription>
          </div>

          <Button
            className='h-[var(--height-h-9,36px)] gap-[var(--spacing-2,8px)] rounded-[var(--border-radius-rounded-md,8px)] bg-[var(--base-primary,#171717)] px-[var(--spacing-4,16px)] py-[var(--spacing-2,8px)] text-[length:var(--text-sm-font-size,14px)] font-[var(--font-weight-medium,500)] leading-[var(--text-sm-line-height,20px)] text-[var(--base-primary-foreground,#FAFAFA)] shadow-[var(--shadow-xs-offset-x,0)_var(--shadow-xs-offset-y,1px)_var(--shadow-xs-blur-radius,2px)_var(--shadow-xs-spread-radius,0)_var(--shadow-xs-color,rgba(0,0,0,0.05))] hover:bg-[var(--base-primary,#171717)]'
            onClick={onUpgrade}
            type='button'
          >
            {expired
              ? t('module.billing.sidebar.renewCta')
              : t('module.billing.details.actions.upgradeNow')}
          </Button>
        </CardHeader>

        <CardContent className='px-6 pb-0 pt-5'>
          {loadError ? (
            <div className='rounded-2xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700'>
              {t('module.billing.ledger.loadError')}
            </div>
          ) : null}

          <div className='mt-0'>
            <div className={BALANCE_ROW_CLASS}>
              <div className='flex min-h-[var(--height-h-10,40px)] items-center gap-2 px-[var(--spacing-2,8px)] text-[length:var(--text-sm-font-size,14px)] font-[var(--font-weight-medium,500)] leading-[var(--text-sm-line-height,20px)] text-[var(--base-muted-foreground,#737373)]'>
                <span>{t('module.billing.details.table.creditType')}</span>
              </div>
              <div className='flex min-h-[var(--height-h-10,40px)] items-center justify-end px-[var(--spacing-2,8px)] text-right text-[length:var(--text-sm-font-size,14px)] font-[var(--font-weight-medium,500)] leading-[var(--text-sm-line-height,20px)] text-[var(--base-muted-foreground,#737373)]'>
                {t('module.billing.details.table.balance')}
              </div>
              <div className='flex min-h-[var(--height-h-10,40px)] items-center justify-end px-[var(--spacing-2,8px)] text-right text-[length:var(--text-sm-font-size,14px)] font-[var(--font-weight-medium,500)] leading-[var(--text-sm-line-height,20px)] text-[var(--base-muted-foreground,#737373)]'>
                {t('module.billing.details.table.validUntil')}
              </div>
            </div>

            {loading ? (
              <div className='space-y-4 px-2 py-4'>
                <Skeleton className='h-12 rounded-2xl' />
                <Skeleton className='h-12 rounded-2xl' />
                <Skeleton className='h-12 rounded-2xl' />
              </div>
            ) : (
              <div>
                {summaryRows.map(row => (
                  <div
                    key={`${row.category}:${row.status}:${row.effective_to}`}
                    className={`${BALANCE_ROW_CLASS} last:border-b-0`}
                  >
                    <div className='flex flex-wrap items-center gap-x-1.5 gap-y-1 px-[var(--spacing-2,8px)] py-4 text-[length:var(--text-sm-font-size,14px)] font-[var(--font-weight-medium,500)] leading-[var(--text-sm-line-height,20px)] text-[var(--base-foreground,#0A0A0A)]'>
                      {resolveBillingBucketCategoryLabel(t, row.category)}
                      {row.status !== 'available' && (
                        <span className='inline-block rounded bg-slate-200 px-1.5 py-0.5 text-xs font-medium text-slate-700'>
                          {row.status === 'frozen'
                            ? t('module.billing.details.frozenPack')
                            : t('module.billing.details.unavailablePack')}
                        </span>
                      )}
                    </div>
                    <div className='px-[var(--spacing-2,8px)] py-4 text-right text-[length:var(--text-sm-font-size,14px)] font-[var(--font-weight-medium,500)] leading-[var(--text-sm-line-height,20px)] text-[var(--base-foreground,#0A0A0A)]'>
                      {formatBillingCreditBalance(row.amount, i18n.language)}
                    </div>
                    <div className='px-[var(--spacing-2,8px)] py-4 text-right text-[length:var(--text-sm-font-size,14px)] font-[var(--font-weight-medium,500)] leading-[var(--text-sm-line-height,20px)] text-[var(--base-foreground,#0A0A0A)]'>
                      <CategoryValidityCell
                        row={row}
                        planExpired={expired}
                      />
                    </div>
                  </div>
                ))}
                {summaryRows.some(row => row.status === 'frozen') && (
                  <p className='px-2 py-3 text-sm leading-5 text-slate-600'>
                    {t('module.billing.details.topupAvailabilityTooltip')}
                  </p>
                )}
                {manageableSubscription ? (
                  <div
                    className='flex flex-col gap-4 border-t border-[var(--base-border,#E5E5E5)] px-2 py-4 md:flex-row md:items-center md:justify-between'
                    data-testid='billing-subscription-management'
                  >
                    <div className='flex flex-wrap items-center gap-x-8 gap-y-2 text-sm leading-5'>
                      <div className='flex items-center gap-3'>
                        <span className='text-muted-foreground'>
                          {t('module.billing.details.subscription.currentPlan')}
                        </span>
                        <span className='font-medium text-foreground'>
                          {currentPlanLabel}
                        </span>
                      </div>
                      <div className='flex items-center gap-3'>
                        <span className='text-muted-foreground'>
                          {t(
                            'module.billing.details.subscription.renewalStatus',
                          )}
                        </span>
                        <span className='font-medium text-foreground'>
                          {t(
                            isPaused
                              ? 'module.billing.details.subscription.paused'
                              : isResumeState
                                ? 'module.billing.details.subscription.cancelScheduled'
                                : 'module.billing.details.subscription.autoRenew',
                          )}
                        </span>
                      </div>
                      <div className='flex items-center gap-3'>
                        <span className='text-muted-foreground'>
                          {t(
                            isResumeState
                              ? 'module.billing.details.subscription.accessUntil'
                              : 'module.billing.details.subscription.nextRenewal',
                          )}
                        </span>
                        <span className='font-medium text-foreground'>
                          {subscriptionPeriodEndLabel}
                        </span>
                      </div>
                    </div>
                    <Button
                      className='shrink-0 self-start md:self-auto'
                      disabled={isSubmitting}
                      onClick={() =>
                        setPendingAction(isResumeState ? 'resume' : 'cancel')
                      }
                      type='button'
                      variant='outline'
                    >
                      {t(
                        isResumeState
                          ? 'module.billing.details.subscription.resumeAction'
                          : 'module.billing.details.subscription.cancelAction',
                      )}
                    </Button>
                  </div>
                ) : null}
              </div>
            )}
          </div>
        </CardContent>
      </Card>

      <AlertDialog
        open={pendingAction !== null}
        onOpenChange={open => {
          if (!open && !isSubmitting) {
            setPendingAction(null);
          }
        }}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {t(
                pendingAction === 'resume'
                  ? 'module.billing.details.subscription.resumeConfirmTitle'
                  : 'module.billing.details.subscription.cancelConfirmTitle',
              )}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {t(
                pendingAction === 'resume'
                  ? 'module.billing.details.subscription.resumeConfirmDescription'
                  : 'module.billing.details.subscription.cancelConfirmDescription',
                {
                  date: subscriptionPeriodEndLabel,
                },
              )}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={isSubmitting}>
              {t('common.core.cancel')}
            </AlertDialogCancel>
            <AlertDialogAction
              disabled={isSubmitting}
              onClick={event => {
                event.preventDefault();
                void handleSubscriptionMutation();
              }}
            >
              {t(
                pendingAction === 'resume'
                  ? 'module.billing.details.subscription.resumeConfirmAction'
                  : 'module.billing.details.subscription.cancelConfirmAction',
              )}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </section>
  );
}
