import Link from 'next/link';
import { ChevronRight, Crown } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useTracking } from '@/hooks/use-tracking';
import type { CreatorBillingOverview } from '@/types/billing';
import {
  formatBillingCreditBalance,
  formatBillingExpiryCountdown,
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
  const { t } = useTranslation();
  const { trackEvent } = useTracking();
  const availableCredits = overview?.wallet?.available_credits;
  const shouldShowCredits = !isLoading && availableCredits != null;
  const creditsValue = shouldShowCredits
    ? formatBillingCreditBalance(availableCredits ?? 0)
    : t('module.billing.sidebar.placeholderValue');

  const expiryCountdown = !isLoading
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
        aria-label={`${t('module.billing.sidebar.summaryTitle')} ${t(
          'module.billing.sidebar.upgradeCta',
        )}`}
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
        <div className='flex items-center justify-between gap-3 border-b border-[rgba(0,0,0,0.05)] pb-3 mr-1'>
          <div className='flex min-w-0 items-center gap-2.5'>
            <div className='flex shrink-0 items-center justify-center text-slate-950'>
              <Crown className='h-4 w-4' />
            </div>
            <p className='truncate text-sm font-extrabold leading-5 text-slate-950'>
              {t('module.billing.sidebar.summaryTitle')}
            </p>
          </div>
          <span
            className='inline-flex h-6 min-h-6 shrink-0 items-center whitespace-nowrap rounded-full bg-slate-950 px-4 py-0 text-sm font-semibold leading-5 text-white'
            {...buildOnboardingTargetProps(
              ONBOARDING_TARGET_IDS.billingUpgrade,
            )}
          >
            {t('module.billing.sidebar.upgradeCta')}
          </span>
        </div>
        <div className='pt-3'>
          <div
            className='flex min-w-0 items-center justify-between gap-3 text-[length:var(--text-sm-font-size,14px)] font-[var(--font-weight-normal,400)] leading-[var(--text-sm-line-height,20px)] text-[var(--base-card-foreground,#0A0A0A)]'
            {...buildOnboardingTargetProps(
              ONBOARDING_TARGET_IDS.billingBalance,
            )}
          >
            <span className='shrink-0'>
              {t('module.billing.sidebar.nonMemberBalanceTitle')}
            </span>
            <span
              className='truncate pr-1'
              data-testid='admin-billing-sidebar-balance'
            >
              {creditsValue}
            </span>
          </div>
          <div className='flex min-w-0 items-center justify-between gap-3 pt-2.5 text-[length:var(--text-sm-font-size,14px)] font-[var(--font-weight-normal,400)] leading-[var(--text-sm-line-height,20px)] text-[rgba(10,10,10,0.45)]'>
            <div className='min-w-0'>
              {expiryCountdown ? (
                <p className='truncate'>{expiryCountdown}</p>
              ) : null}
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
