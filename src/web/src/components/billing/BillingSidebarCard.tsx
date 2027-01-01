import Link from 'next/link';
import { ChevronRight, Crown } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useTracking } from '@/hooks/use-tracking';
import type { CreatorBillingOverview } from '@/types/billing';
import {
  formatBillingExpiryCountdown,
  formatBillingSidebarBalance,
  isBillingPlanExpired,
} from '@/lib/billing';
import {
  BILLING_DETAILS_HREF,
  BILLING_PACKAGES_HREF,
} from '@/lib/billing-navigation';
import {
  buildOnboardingTargetProps,
  ONBOARDING_TARGET_IDS,
} from '@/lib/onboarding-targets';

type BillingSidebarCardProps = {
  overview?: CreatorBillingOverview;
  onNavigate?: () => void;
  isLoading?: boolean;
};

const BILLING_SIDEBAR_PACKAGES_CLICK_EVENT =
  'creator_billing_sidebar_packages_click';

export function BillingSidebarCard({
  overview,
  onNavigate,
  isLoading = false,
}: BillingSidebarCardProps) {
  const { t, i18n } = useTranslation();
  const { trackEvent } = useTracking();
  const availableCredits = overview?.wallet?.available_credits;
  const shouldShowCredits = !isLoading && availableCredits != null;
  const creditsValue = shouldShowCredits
    ? formatBillingSidebarBalance(availableCredits, i18n.language)
    : t('module.billing.sidebar.placeholderValue');

  const heldPack = shouldShowCredits
    ? overview?.credit_balances?.find(
        row =>
          row.category === 'topup' &&
          row.status !== 'available' &&
          row.amount > 0,
      )
    : undefined;
  const expired = !isLoading && isBillingPlanExpired(overview?.subscription);
  const packagesLabel = expired
    ? t('module.billing.sidebar.renewCta')
    : t('module.billing.sidebar.upgradeCta');
  const expiryCountdown = expired
    ? t('module.billing.sidebar.expired')
    : !isLoading
      ? formatBillingExpiryCountdown(
          t as (key: string, opts?: Record<string, unknown>) => string,
          overview?.subscription?.current_period_end_at,
        )
      : '';

  const trackPackagesClick = () => {
    try {
      void Promise.resolve(
        trackEvent(BILLING_SIDEBAR_PACKAGES_CLICK_EVENT, {}),
      ).catch(() => {});
    } catch {
      // Billing navigation must remain available when analytics is unavailable.
    }
  };

  return (
    <div
      className='relative isolate mt-4 block rounded-[var(--border-radius-rounded-xl,14px)] border border-[var(--base-border,#E5E5E5)] bg-[var(--base-card,#FFF)] py-[14px] pl-4 pr-3 shadow-[0_10px_24px_rgba(15,23,42,0.06)] transition-colors hover:border-[var(--base-border-hover,#D4D4D4)]'
      data-testid='admin-billing-sidebar-card'
    >
      <Link
        href={BILLING_PACKAGES_HREF}
        onNavigate={onNavigate}
        aria-label={`${t('module.billing.sidebar.summaryTitle')} ${packagesLabel}`}
        className='absolute inset-0 z-0 rounded-[var(--border-radius-rounded-xl,14px)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-400'
        data-testid='admin-billing-sidebar-primary-link'
        onClick={event => {
          if (event.button === 0) {
            trackPackagesClick();
          }
        }}
        onAuxClick={event => {
          if (event.button === 1) {
            trackPackagesClick();
          }
        }}
      />
      <div className='pointer-events-none relative z-10'>
        <div className='flex flex-wrap items-center justify-between gap-2 border-b border-[rgba(0,0,0,0.05)] pb-3 mr-1'>
          <div className='flex min-w-0 items-center gap-2.5'>
            <div className='flex shrink-0 items-center justify-center text-slate-950'>
              <Crown className='h-4 w-4' />
            </div>
            <p className='truncate text-sm font-extrabold leading-5 text-slate-950'>
              {t('module.billing.sidebar.summaryTitle')}
            </p>
          </div>
          <span
            className='inline-flex min-h-6 items-center text-center rounded-full bg-slate-950 px-4 py-0 text-sm font-semibold leading-5 text-white'
            {...buildOnboardingTargetProps(
              ONBOARDING_TARGET_IDS.billingUpgrade,
            )}
          >
            {packagesLabel}
          </span>
        </div>
        <div className='pt-3'>
          <div
            className='flex min-w-0 flex-wrap items-center justify-between gap-x-2 text-sm leading-5 text-[var(--base-card-foreground,#0A0A0A)]'
            {...buildOnboardingTargetProps(
              ONBOARDING_TARGET_IDS.billingBalance,
            )}
          >
            <span>{t('module.billing.sidebar.nonMemberBalanceTitle')}</span>
            <span
              className='break-all pr-1 font-semibold tabular-nums'
              data-testid='admin-billing-sidebar-balance'
              dir='ltr'
            >
              {creditsValue}
            </span>
          </div>
          {heldPack && (
            <div className='flex flex-wrap items-center justify-between gap-x-2 pt-1.5 text-sm text-slate-600'>
              <span>
                {heldPack.status === 'frozen'
                  ? t('module.billing.sidebar.frozenPack')
                  : t('module.billing.sidebar.unavailablePack')}
              </span>
              <span
                className='break-all pr-1 tabular-nums'
                dir='ltr'
              >
                {formatBillingSidebarBalance(heldPack.amount, i18n.language)}
              </span>
            </div>
          )}
          <div className='flex min-w-0 flex-wrap items-center justify-between gap-x-2 gap-y-1 pt-2.5 text-sm leading-5 text-slate-600'>
            <div className='min-w-0'>
              {expiryCountdown ? <p>{expiryCountdown}</p> : null}
            </div>
            <Link
              href={BILLING_DETAILS_HREF}
              onNavigate={onNavigate}
              className='pointer-events-auto inline-flex shrink-0 items-center gap-1 leading-none transition-colors hover:text-[rgba(10,10,10,0.6)]'
            >
              <span className='leading-5'>
                {t('module.billing.sidebar.usageCta')}
              </span>
              <ChevronRight className='h-4 w-4 shrink-0 text-[rgba(10,10,10,0.45)]' />
            </Link>
          </div>
        </div>
      </div>
    </div>
  );
}
