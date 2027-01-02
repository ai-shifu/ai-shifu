'use client';

import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { CircleHelp } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { v4 as uuidv4 } from 'uuid';
import api from '@/api';
import { formatAdminCredits } from '@/app/admin/lib/number-format';
import { useToast } from '@/hooks/use-toast';
import { useTracking } from '@/hooks/use-tracking';
import {
  CREDIT_VALIDITY_UNITS,
  estimateCreditExpiry,
  type CreditValidityUnit,
} from './credit-validity';
import { ErrorWithCode } from '@/lib/request';
import { formatBillingPlanInterval } from '@/lib/billing';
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
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/Dialog';
import { Input } from '@/components/ui/Input';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/Select';
import { Textarea } from '@/components/ui/Textarea';
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from '@/components/ui/Tooltip';
import {
  formatOperatorUtcDateTime,
  parseOperatorUtcDateTime,
} from './date-time';
import type {
  AdminOperationUserBenefitGrantResponse,
  AdminOperationUserCreditGrantRequest,
  AdminOperationUserCreditGrantResponse,
  AdminOperationUserGrantBootstrapResponse,
  AdminOperationUserItem,
  AdminOperationUserPackageGrantRequest,
  AdminOperationUserPackageGrantResponse,
  PackageGrantTiming,
} from '../operation-user-types';
import type { BillingPlan } from '@/types/billing';

type UserCreditGrantDialogProps = {
  open: boolean;
  user: AdminOperationUserItem | null;
  onOpenChange: (open: boolean) => void;
  onGranted: (result: AdminOperationUserBenefitGrantResponse) => void;
};

type GrantMode = 'credits' | 'package' | 'referralReward';

const PACKAGE_TIMING_CHANGED_CODE = 7129;

// A missing response or gateway failure can hide an already committed grant.
// Only a known application rejection or a non-timeout 4xx is definitive.
const isPackageGrantUnconfirmed = (error: unknown) => {
  const { code, status } = (error ?? {}) as Partial<ErrorWithCode>;
  const httpStatus = status ?? code ?? 0;
  if (httpStatus >= 400 && httpStatus < 500 && httpStatus !== 408) {
    return false;
  }
  return !code || code < 1000 || code === 9999;
};

type CreditFormState = {
  source: string;
  amount: string;
  validityValue: string;
  validityUnit: CreditValidityUnit;
  note: string;
};

type PackageFormState = {
  productBid: string;
  timing: PackageGrantTiming;
  note: string;
};

type ReferralRewardFormState = {
  amount: string;
  note: string;
};

type FormErrors = Partial<
  Record<
    | 'source'
    | 'amount'
    | 'validityPreset'
    | 'productBid'
    | 'bootstrap'
    | 'submit',
    string
  >
>;

const BASE_CREDIT_FORM_STATE: CreditFormState = {
  validityValue: '',
  validityUnit: 'day',
  source: 'reward',
  amount: '',
  note: '',
};

const BASE_PACKAGE_FORM_STATE: PackageFormState = {
  productBid: '',
  timing: 'after_current',
  note: '',
};

const BASE_REFERRAL_REWARD_FORM_STATE: ReferralRewardFormState = {
  amount: '1000',
  note: '',
};

const resolveCurrentExpiry = (
  user: AdminOperationUserItem | null,
  longTermLabel: string,
): string => {
  if (!user) {
    return '--';
  }
  if (user.credits_expire_at) {
    return formatOperatorUtcDateTime(user.credits_expire_at);
  }
  if (Number(user.available_credits || 0) > 0) {
    return longTermLabel;
  }
  return '--';
};

const validatePositiveAmount = (value: string): boolean => {
  const normalized = value.trim();
  if (!normalized) {
    return false;
  }
  const parsed = Number(normalized);
  return Number.isFinite(parsed) && parsed > 0;
};

// Credits are kept to two decimals; the server rejects finer amounts.
const CREDIT_AMOUNT_DECIMALS = 2;

const sanitizePositiveDecimalInput = (value: string): string => {
  const sanitized = value.replace(/[^\d.]/g, '');
  const [integerPart, ...decimalParts] = sanitized.split('.');
  if (decimalParts.length === 0) {
    return sanitized;
  }
  return `${integerPart}.${decimalParts.join('').slice(0, CREDIT_AMOUNT_DECIMALS)}`;
};

const validatePositiveIntegerAmount = (value: string): boolean => {
  const normalized = value.trim();
  if (!/^\d+$/.test(normalized)) {
    return false;
  }
  const parsed = BigInt(normalized);
  return parsed > BigInt(0) && parsed <= BigInt(Number.MAX_SAFE_INTEGER);
};

const normalizeNumericText = (value: string): string =>
  value
    .replace(/[０-９]/g, char =>
      String.fromCharCode(char.charCodeAt(0) - 0xfee0),
    )
    .replace(/[，．]/g, char => (char === '，' ? ',' : '.'))
    .replace(/[\s,]/g, '');

const sanitizePositiveIntegerInput = (
  value: string,
  fallbackValue = '',
): string => {
  const normalized = normalizeNumericText(value);
  if (!normalized) {
    return '';
  }
  const decimalMatch = normalized.match(/^(\d+)\.(\d*)$/);
  if (decimalMatch) {
    return /^0*$/.test(decimalMatch[2]) ? decimalMatch[1] : fallbackValue;
  }
  return /^\d+$/.test(normalized) ? normalized : fallbackValue;
};

const addMonths = (value: Date, months: number): Date => {
  const monthIndex = value.getUTCMonth() + months;
  const year = value.getUTCFullYear() + Math.floor(monthIndex / 12);
  const month = ((monthIndex % 12) + 12) % 12;
  const lastDay = new Date(Date.UTC(year, month + 1, 0)).getUTCDate();
  return new Date(
    Date.UTC(
      year,
      month,
      Math.min(value.getUTCDate(), lastDay),
      value.getUTCHours(),
      value.getUTCMinutes(),
      value.getUTCSeconds(),
      value.getUTCMilliseconds(),
    ),
  );
};

const resolveEstimatedPlanExpiry = (
  product: BillingPlan | null,
  startsAt: Date | null,
  timing: PackageGrantTiming,
  runningPeriodEndAt: Date | null,
): string => {
  if (!product || !startsAt) {
    return '';
  }

  // Self-managed cycles close at 23:59:59 in Shanghai (UTC+8). For a
  // renewal, the boundary day belongs to the preceding plan.
  const offsetHours = 8;
  const end = new Date(startsAt.getTime() + offsetHours * 3600000);
  const intervalCount = Math.max(product.billing_interval_count || 0, 1);
  if (product.billing_interval === 'year') {
    end.setUTCFullYear(end.getUTCFullYear() + intervalCount);
  } else {
    const days =
      product.billing_interval === 'month' ? intervalCount * 30 : intervalCount;
    end.setUTCDate(end.getUTCDate() + days - (timing === 'immediate' ? 1 : 0));
  }
  end.setUTCHours(23 - offsetHours, 59, 59, 0);
  // A plan that starts now never shortens the running period: it ends on
  // the later of the two dates.
  if (
    timing === 'immediate' &&
    runningPeriodEndAt &&
    runningPeriodEndAt.getTime() > end.getTime()
  ) {
    return runningPeriodEndAt.toISOString();
  }
  return end.toISOString();
};

const resolvePackagePlanLabel = (
  t: (key: string, options?: Record<string, unknown>) => string,
  product: BillingPlan,
): string => {
  const productName = t(product.display_name);
  const intervalCount = Math.max(product.billing_interval_count || 0, 1);
  let intervalLabel = '';

  if (product.billing_interval === 'month' && intervalCount === 1) {
    intervalLabel = t(
      'module.billing.admin.providerPrices.billingLabel.monthly',
    );
  } else if (product.billing_interval === 'year' && intervalCount === 1) {
    intervalLabel = t(
      'module.billing.admin.providerPrices.billingLabel.yearly',
    );
  } else {
    intervalLabel = formatBillingPlanInterval(t, product);
  }

  return intervalLabel ? `${productName} ${intervalLabel}` : productName;
};

const SummaryField = ({
  label,
  value,
  className = '',
  valueClassName = 'text-foreground',
}: {
  label: ReactNode;
  value: string;
  className?: string;
  valueClassName?: string;
}) => (
  <div className={className}>
    <div className='flex items-center gap-1 text-[11px] font-medium text-muted-foreground'>
      {label}
    </div>
    <div
      className={`mt-1 break-all text-sm font-medium leading-5 ${valueClassName}`}
    >
      {value || '--'}
    </div>
  </div>
);

const ConfirmSummaryItem = ({
  label,
  value,
}: {
  label: ReactNode;
  value: string;
}) => (
  <div className='grid min-w-0 grid-cols-[minmax(0,132px)_minmax(0,1fr)] items-start gap-3'>
    <div className='min-w-0 whitespace-normal text-muted-foreground [overflow-wrap:anywhere]'>
      {label}
    </div>
    <span className='min-w-0 break-words text-foreground'>{value}</span>
  </div>
);

const ReferralGrantCountLabel = ({
  label,
  tooltip,
}: {
  label: string;
  tooltip: string;
}) => (
  <>
    <span>{label}</span>
    <TooltipProvider delayDuration={0}>
      <Tooltip>
        <TooltipTrigger asChild>
          <button
            type='button'
            aria-label={tooltip}
            className='inline-flex h-4 w-4 items-center justify-center rounded-full text-muted-foreground transition-colors hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/20 focus-visible:ring-offset-2'
          >
            <CircleHelp className='h-3.5 w-3.5' />
          </button>
        </TooltipTrigger>
        <TooltipContent className='z-[112] max-w-56 text-left text-xs leading-5'>
          {tooltip}
        </TooltipContent>
      </Tooltip>
    </TooltipProvider>
  </>
);

const ChoiceChipGroup = ({
  value,
  options,
  onChange,
  compact = false,
}: {
  value: string;
  options: Array<{
    value: string;
    label: string;
    disabled?: boolean;
  }>;
  onChange: (value: string) => void;
  compact?: boolean;
}) => (
  <div className='flex flex-wrap gap-2'>
    {options.map(option => {
      const selected = option.value === value;
      return (
        <button
          key={option.value}
          type='button'
          disabled={option.disabled}
          aria-pressed={selected}
          onClick={() => {
            if (!option.disabled) {
              onChange(option.value);
            }
          }}
          className={[
            compact
              ? 'inline-flex min-w-[68px] items-center justify-center rounded-full border px-2.5 py-0.5 text-[13px] font-medium transition-colors'
              : 'inline-flex min-w-[84px] items-center justify-center rounded-full border px-3.5 py-1.5 text-sm font-medium transition-colors',
            selected
              ? 'border-primary/70 bg-primary/6 text-foreground shadow-[inset_0_0_0_1px_rgba(37,99,235,0.08)]'
              : 'border-border bg-background text-foreground hover:border-primary/25 hover:bg-muted/30',
            option.disabled
              ? 'cursor-not-allowed border-border/60 bg-muted/20 text-muted-foreground opacity-60'
              : '',
          ].join(' ')}
        >
          {option.label}
        </button>
      );
    })}
  </div>
);

export default function UserCreditGrantDialog({
  open,
  user,
  onOpenChange,
  onGranted,
}: UserCreditGrantDialogProps) {
  const { t, i18n } = useTranslation();
  const { t: tOperationsUsers } = useTranslation('module.operationsUser');
  const { toast } = useToast();
  const [grantMode, setGrantMode] = useState<GrantMode>('credits');
  const [creditFormState, setCreditFormState] = useState<CreditFormState>(
    BASE_CREDIT_FORM_STATE,
  );
  const [packageFormState, setPackageFormState] = useState<PackageFormState>(
    BASE_PACKAGE_FORM_STATE,
  );
  const [referralRewardFormState, setReferralRewardFormState] =
    useState<ReferralRewardFormState>(BASE_REFERRAL_REWARD_FORM_STATE);
  const [formErrors, setFormErrors] = useState<FormErrors>({});
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [requestId, setRequestId] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const submittingRef = useRef(false);
  const { trackEvent } = useTracking();
  const [creditPreviewAt, setCreditPreviewAt] = useState<Date | null>(null);
  const creditExpiryPreview = creditPreviewAt
    ? estimateCreditExpiry(
        creditPreviewAt,
        creditFormState.validityValue,
        creditFormState.validityUnit,
      )
    : null;
  const trackGrant = (name: string, data: Record<string, string | boolean>) => {
    try {
      void Promise.resolve(trackEvent(name, data)).catch(() => {});
    } catch {
      // Analytics must never affect a grant.
    }
  };
  const trackCreditGrant = (
    phase: 'attempt' | 'result',
    outcome?: 'success' | 'failed',
  ) =>
    trackGrant(`operator_credit_grant_${phase}`, {
      surface: 'operator_user_management',
      unit: creditFormState.validityUnit,
      ...(outcome ? { outcome } : {}),
    });
  const [bootstrapLoading, setBootstrapLoading] = useState(false);
  const [bootstrapPayload, setBootstrapPayload] =
    useState<AdminOperationUserGrantBootstrapResponse | null>(null);
  const [staleTimingMessage, setStaleTimingMessage] = useState('');
  const [unconfirmedPackage, setUnconfirmedPackage] =
    useState<AdminOperationUserPackageGrantRequest | null>(null);
  const packageRetry =
    unconfirmedPackage?.request_id === requestId ? unconfirmedPackage : null;
  const bootstrapRequestedUserBidRef = useRef('');
  const [grantedAt, setGrantedAt] = useState<Date | null>(null);
  const currentUserBid = user?.user_bid || '';

  useEffect(() => {
    setGrantMode('credits');
    setCreditFormState(BASE_CREDIT_FORM_STATE);
    setPackageFormState(BASE_PACKAGE_FORM_STATE);
    setStaleTimingMessage('');
    setUnconfirmedPackage(null);
    setReferralRewardFormState(BASE_REFERRAL_REWARD_FORM_STATE);
    setFormErrors({});
    setConfirmOpen(false);
    setRequestId(open ? uuidv4().replace(/-/g, '') : '');
    submittingRef.current = false;
    setSubmitting(false);
    setCreditPreviewAt(null);
    setGrantedAt(open ? new Date() : null);
  }, [currentUserBid, open]);

  useEffect(() => {
    if (!open || !currentUserBid) {
      setBootstrapPayload(null);
      setBootstrapLoading(false);
      bootstrapRequestedUserBidRef.current = '';
      return;
    }

    setBootstrapPayload(null);
    setBootstrapLoading(false);
    bootstrapRequestedUserBidRef.current = '';
  }, [currentUserBid, open]);

  useEffect(() => {
    if (!open || !user) {
      return;
    }
    if (bootstrapPayload) {
      return;
    }
    if (bootstrapRequestedUserBidRef.current === user.user_bid) {
      return;
    }

    let active = true;
    bootstrapRequestedUserBidRef.current = user.user_bid;
    setBootstrapLoading(true);
    setFormErrors(current => ({
      ...current,
      bootstrap: undefined,
      submit: undefined,
    }));

    void api
      .getAdminOperationUserGrantBootstrap({
        user_bid: user.user_bid,
      })
      .then(result => {
        if (!active) {
          return;
        }
        setBootstrapPayload(result as AdminOperationUserGrantBootstrapResponse);
      })
      .catch(error => {
        if (!active) {
          return;
        }
        const resolvedError = error as ErrorWithCode;
        setBootstrapPayload(null);
        setFormErrors(current => ({
          ...current,
          bootstrap:
            resolvedError.message ||
            tOperationsUsers('grantDialog.bootstrapError'),
        }));
      })
      .finally(() => {
        if (active) {
          setBootstrapLoading(false);
        }
      });

    return () => {
      active = false;
    };
  }, [bootstrapPayload, open, tOperationsUsers, user]);

  const sourceOptions = useMemo(
    () => [
      {
        value: 'reward',
        label: tOperationsUsers('grantDialog.sourceOptions.reward'),
      },
      {
        value: 'compensation',
        label: tOperationsUsers('grantDialog.sourceOptions.compensation'),
      },
    ],
    [tOperationsUsers],
  );

  const accountLabel = user?.email || user?.mobile || user?.user_bid || '--';
  const currentExpiry = resolveCurrentExpiry(
    user,
    tOperationsUsers('credits.longTerm'),
  );
  const selectedPlan =
    bootstrapPayload?.plans.find(
      plan => plan.product_bid === packageFormState.productBid,
    ) || null;
  const deferredStart = parseOperatorUtcDateTime(
    bootstrapPayload?.package_deferred_start_at,
  );
  const restriction = bootstrapPayload?.package_grant_restriction;
  const blockedReasonKey =
    restriction === 'provider_managed'
      ? 'server.billing.adminPlanGrantProviderManagedConflict'
      : restriction === 'renewal_pending'
        ? 'server.billing.manualPlanGrantRenewalConflict'
        : null;
  // An older server can ignore an unrecognized timing choice and apply it now.
  const timingUnavailable = Boolean(
    staleTimingMessage ||
    blockedReasonKey ||
    (bootstrapPayload &&
      bootstrapPayload.package_deferred_start_at !== null &&
      !deferredStart),
  );
  const packageTiming = deferredStart ? packageFormState.timing : 'immediate';
  const needsImmediateChoice =
    restriction === 'immediate_only' && packageTiming !== 'immediate';
  const packageTimingBlocked = timingUnavailable || needsImmediateChoice;
  const estimatedPlanExpiry = formatOperatorUtcDateTime(
    resolveEstimatedPlanExpiry(
      selectedPlan,
      packageTiming === 'after_current' ? deferredStart : grantedAt,
      packageTiming,
      parseOperatorUtcDateTime(bootstrapPayload?.package_running_period_end_at),
    ),
  );
  const packageName = selectedPlan
    ? resolvePackagePlanLabel(t, selectedPlan)
    : '--';
  const packageCreditsLabel = selectedPlan
    ? formatAdminCredits(Number(selectedPlan.credit_amount || 0), i18n.language)
    : '--';
  const packageStartLabel =
    packageTiming === 'after_current'
      ? formatOperatorUtcDateTime(bootstrapPayload?.package_deferred_start_at)
      : tOperationsUsers('grantDialog.packageFields.immediate');
  const currentPackageLabel =
    bootstrapPayload?.current_subscription_product_display_name_i18n_key
      ? t(bootstrapPayload.current_subscription_product_display_name_i18n_key)
      : '--';
  const packageTimingHint = tOperationsUsers(
    packageTiming === 'after_current'
      ? 'grantDialog.packageFields.deferredHint'
      : deferredStart
        ? 'grantDialog.packageFields.immediateHint'
        : 'grantDialog.packageConfirmDescription',
  );
  const trackPackageResult = (result: 'success' | 'error') =>
    trackGrant('operator_package_grant_result', {
      timing: packageTiming,
      has_active_plan: Boolean(deferredStart),
      result,
    });
  const referralRewardSummary = bootstrapPayload?.referral_reward_summary;
  const referralCurrentCredits = Number(
    referralRewardSummary?.available_credits || 0,
  );
  const referralCurrentCreditsLabel = formatAdminCredits(
    referralCurrentCredits,
    i18n.language,
  );
  const referralCurrentExpiryLabel = referralRewardSummary?.expires_at
    ? formatOperatorUtcDateTime(referralRewardSummary.expires_at)
    : tOperationsUsers('grantDialog.referralReward.noActiveReward');
  const referralGrantCountLabel = String(
    Number(referralRewardSummary?.grant_count || 0),
  );
  const referralRewardAmount = validatePositiveIntegerAmount(
    referralRewardFormState.amount,
  )
    ? Number(referralRewardFormState.amount)
    : 0;
  const referralEstimatedCreditsLabel = formatAdminCredits(
    referralCurrentCredits + referralRewardAmount,
    i18n.language,
  );
  const referralPreviewBaseDate =
    parseOperatorUtcDateTime(referralRewardSummary?.expires_at || '') ||
    parseOperatorUtcDateTime(bootstrapPayload?.server_time || '') ||
    grantedAt ||
    new Date();
  const referralPreviewNow =
    parseOperatorUtcDateTime(bootstrapPayload?.server_time || '') ||
    grantedAt ||
    new Date();
  const referralEstimatedExpiry = addMonths(
    referralPreviewBaseDate > referralPreviewNow
      ? referralPreviewBaseDate
      : referralPreviewNow,
    1,
  ).toISOString();
  const referralEstimatedExpiryLabel = formatOperatorUtcDateTime(
    referralEstimatedExpiry,
  );

  const updateCreditField = <K extends keyof CreditFormState>(
    key: K,
    value: CreditFormState[K],
  ) => {
    setCreditFormState(current => ({ ...current, [key]: value }));
    setFormErrors(current => ({
      ...current,
      [key]: undefined,
      validityPreset: undefined,
      submit: undefined,
    }));
  };

  const updatePackageField = <K extends keyof PackageFormState>(
    key: K,
    value: PackageFormState[K],
  ) => {
    if (packageRetry) {
      return;
    }
    setPackageFormState(current => ({ ...current, [key]: value }));
    setFormErrors(current => ({
      ...current,
      productBid: key === 'productBid' ? undefined : current.productBid,
      submit: undefined,
    }));
  };

  const updateReferralRewardField = <K extends keyof ReferralRewardFormState>(
    key: K,
    value: ReferralRewardFormState[K],
  ) => {
    setReferralRewardFormState(current => ({ ...current, [key]: value }));
    setFormErrors(current => ({
      ...current,
      amount: key === 'amount' ? undefined : current.amount,
      bootstrap: undefined,
      submit: undefined,
    }));
  };

  const validateForm = (): boolean => {
    const nextErrors: FormErrors = {};

    if (grantMode === 'credits') {
      if (!creditFormState.source) {
        nextErrors.source = tOperationsUsers(
          'grantDialog.validation.sourceRequired',
        );
      }
      if (!validatePositiveAmount(creditFormState.amount)) {
        nextErrors.amount = tOperationsUsers(
          'grantDialog.validation.amountRequired',
        );
      }
      if (
        !estimateCreditExpiry(
          new Date(),
          creditFormState.validityValue,
          creditFormState.validityUnit,
        )
      ) {
        nextErrors.validityPreset = tOperationsUsers(
          'grantDialog.customValidity.invalid',
        );
      }
    } else if (grantMode === 'package') {
      if (packageTimingBlocked) {
        return false;
      }
      if (!packageFormState.productBid) {
        nextErrors.productBid = tOperationsUsers(
          'grantDialog.validation.productRequired',
        );
      }
      if (!bootstrapPayload?.plans.length && !bootstrapLoading) {
        nextErrors.bootstrap = tOperationsUsers('grantDialog.bootstrapError');
      }
    } else {
      if (!validatePositiveIntegerAmount(referralRewardFormState.amount)) {
        nextErrors.amount = tOperationsUsers(
          'grantDialog.validation.referralRewardAmountRequired',
        );
      }
      if (!bootstrapPayload) {
        nextErrors.bootstrap = bootstrapLoading
          ? tOperationsUsers('grantDialog.referralReward.bootstrapLoading')
          : tOperationsUsers('grantDialog.referralReward.bootstrapError');
      }
    }

    setFormErrors(nextErrors);
    return Object.keys(nextErrors).length === 0;
  };

  const handleOpenConfirm = () => {
    if (!validateForm()) {
      return;
    }
    const now = new Date();
    setCreditPreviewAt(now);
    if (!packageRetry) {
      setGrantedAt(now);
    }
    setConfirmOpen(true);
  };

  const handleSubmit = async () => {
    if (!user || submittingRef.current || !validateForm()) {
      return;
    }

    submittingRef.current = true;
    setSubmitting(true);
    setFormErrors(current => ({ ...current, submit: undefined }));

    try {
      let result:
        | AdminOperationUserCreditGrantResponse
        | AdminOperationUserPackageGrantResponse;
      if (grantMode === 'credits') {
        const payload: AdminOperationUserCreditGrantRequest = {
          request_id: requestId,
          amount: creditFormState.amount.trim(),
          grant_source: creditFormState.source,
          validity_value: Number(creditFormState.validityValue),
          validity_unit: creditFormState.validityUnit,
          note: creditFormState.note.trim(),
        };
        trackCreditGrant('attempt');
        try {
          result = (await api.grantAdminOperationUserCredits({
            user_bid: user.user_bid,
            ...payload,
          })) as AdminOperationUserCreditGrantResponse;
        } catch (error) {
          trackCreditGrant('result', 'failed');
          throw error;
        }
        trackCreditGrant('result', 'success');
      } else if (grantMode === 'package') {
        const payload: AdminOperationUserPackageGrantRequest = packageRetry ?? {
          request_id: requestId,
          product_bid: packageFormState.productBid,
          // Explicit null asserts that no plan existed at preview time.
          expected_deferred_start_at:
            bootstrapPayload?.package_deferred_start_at ?? null,
          ...(packageTiming === 'immediate' &&
          bootstrapPayload?.package_running_period_end_at !== undefined
            ? {
                expected_running_period_end_at:
                  bootstrapPayload.package_running_period_end_at,
              }
            : {}),
          ...(deferredStart ? { effective_mode: packageTiming } : {}),
          note: packageFormState.note.trim(),
        };
        try {
          result = (await api.grantAdminOperationUserPackage({
            user_bid: user.user_bid,
            ...payload,
          })) as AdminOperationUserPackageGrantResponse;
        } catch (error) {
          trackPackageResult('error');
          if (isPackageGrantUnconfirmed(error)) {
            setUnconfirmedPackage(payload);
            setConfirmOpen(false);
            return;
          }
          throw error;
        }
        trackPackageResult('success');
      } else {
        const payload: AdminOperationUserCreditGrantRequest = {
          request_id: requestId,
          amount: referralRewardFormState.amount.trim(),
          grant_type: 'referral_reward',
          grant_source: 'reward',
          note: referralRewardFormState.note.trim(),
        };
        result = (await api.grantAdminOperationUserCredits({
          user_bid: user.user_bid,
          ...payload,
        })) as AdminOperationUserCreditGrantResponse;
      }

      const preordered =
        'effective_mode' in result && result.effective_mode === 'after_current';
      toast({
        title: tOperationsUsers(
          preordered
            ? 'grantDialog.packageFields.preorderTitle'
            : 'grantDialog.submitSuccess',
        ),
        ...(grantMode === 'credits'
          ? {
              description: tOperationsUsers(
                'grantDialog.customValidity.actualExpiry',
                {
                  date: formatOperatorUtcDateTime(
                    (result as AdminOperationUserCreditGrantResponse)
                      .expires_at,
                  ),
                },
              ),
            }
          : grantMode === 'package' &&
              'current_period_start_at' in result &&
              result.current_period_start_at &&
              result.current_period_end_at
            ? {
                description: tOperationsUsers(
                  'grantDialog.packageFields.actualPeriod',
                  {
                    start: formatOperatorUtcDateTime(
                      result.current_period_start_at,
                    ),
                    end: formatOperatorUtcDateTime(
                      result.current_period_end_at,
                    ),
                  },
                ),
              }
            : {}),
      });
      setConfirmOpen(false);
      onOpenChange(false);
      onGranted(result);
    } catch (error) {
      const resolvedError = error as ErrorWithCode;
      setConfirmOpen(false);
      if (
        grantMode === 'package' &&
        resolvedError.code === PACKAGE_TIMING_CHANGED_CODE
      ) {
        setUnconfirmedPackage(null);
        setStaleTimingMessage(
          resolvedError.message ||
            tOperationsUsers('grantDialog.packageFields.timingUnavailable'),
        );
        return;
      }
      setFormErrors(current => ({
        ...current,
        submit: resolvedError.message || t('common.core.networkError'),
      }));
    } finally {
      submittingRef.current = false;
      setSubmitting(false);
    }
  };

  const confirmSummaryItems =
    grantMode === 'credits'
      ? [
          {
            id: 'mode',
            label: tOperationsUsers('grantDialog.confirmSummary.mode'),
            value: tOperationsUsers('grantDialog.modeOptions.credits'),
          },
          {
            id: 'source',
            label: tOperationsUsers('grantDialog.confirmSummary.source'),
            value:
              sourceOptions.find(
                option => option.value === creditFormState.source,
              )?.label || '--',
          },
          {
            id: 'amount',
            label: tOperationsUsers('grantDialog.confirmSummary.amount'),
            value: creditFormState.amount.trim() || '--',
          },
          {
            id: 'validityPreset',
            label: tOperationsUsers(
              'grantDialog.confirmSummary.validityPreset',
            ),
            value: tOperationsUsers('grantDialog.customValidity.summary', {
              value: creditFormState.validityValue,
              unit: tOperationsUsers(
                `grantDialog.customValidity.units.${creditFormState.validityUnit}`,
              ),
            }),
          },
          {
            id: 'estimatedExpiry',
            label: tOperationsUsers(
              'grantDialog.customValidity.estimatedExpiry',
            ),
            value: creditExpiryPreview
              ? formatOperatorUtcDateTime(creditExpiryPreview.toISOString())
              : '--',
          },
          {
            id: 'note',
            label: tOperationsUsers('grantDialog.confirmSummary.note'),
            value: creditFormState.note.trim() || '--',
          },
        ]
      : grantMode === 'package'
        ? [
            {
              id: 'mode',
              label: tOperationsUsers('grantDialog.confirmSummary.mode'),
              value: tOperationsUsers('grantDialog.modeOptions.package'),
            },
            {
              id: 'package',
              label: tOperationsUsers('grantDialog.confirmSummary.package'),
              value: packageName,
            },
            {
              id: 'packageCredits',
              label: tOperationsUsers(
                'grantDialog.confirmSummary.packageCredits',
              ),
              value: packageCreditsLabel,
            },
            {
              id: 'packageStart',
              label: tOperationsUsers('grantDialog.packageFields.timing'),
              value: packageStartLabel,
            },
            {
              id: 'packageExpireAt',
              label: tOperationsUsers(
                'grantDialog.confirmSummary.packageExpireAt',
              ),
              value: estimatedPlanExpiry || '--',
            },
            {
              id: 'note',
              label: tOperationsUsers('grantDialog.confirmSummary.note'),
              value: packageFormState.note.trim() || '--',
            },
          ]
        : [
            {
              id: 'mode',
              label: tOperationsUsers('grantDialog.confirmSummary.mode'),
              value: tOperationsUsers('grantDialog.modeOptions.referralReward'),
            },
            {
              id: 'referralCurrentCredits',
              label: tOperationsUsers(
                'grantDialog.confirmSummary.referralCurrentCredits',
              ),
              value: referralCurrentCreditsLabel,
            },
            {
              id: 'referralCurrentExpireAt',
              label: tOperationsUsers(
                'grantDialog.confirmSummary.referralCurrentExpireAt',
              ),
              value: referralCurrentExpiryLabel,
            },
            {
              id: 'referralGrantCount',
              label: (
                <ReferralGrantCountLabel
                  label={tOperationsUsers(
                    'grantDialog.confirmSummary.referralGrantCount',
                  )}
                  tooltip={tOperationsUsers(
                    'grantDialog.referralReward.grantCountTooltip',
                  )}
                />
              ),
              value: referralGrantCountLabel,
            },
            {
              id: 'amount',
              label: tOperationsUsers('grantDialog.confirmSummary.amount'),
              value: referralRewardFormState.amount.trim() || '--',
            },
            {
              id: 'referralEstimatedCredits',
              label: tOperationsUsers(
                'grantDialog.confirmSummary.referralEstimatedCredits',
              ),
              value: referralEstimatedCreditsLabel,
            },
            {
              id: 'referralEstimatedExpireAt',
              label: tOperationsUsers(
                'grantDialog.confirmSummary.referralEstimatedExpireAt',
              ),
              value: referralEstimatedExpiryLabel,
            },
            {
              id: 'note',
              label: tOperationsUsers('grantDialog.confirmSummary.note'),
              value: referralRewardFormState.note.trim() || '--',
            },
          ];

  return (
    <>
      <Dialog
        open={open}
        onOpenChange={nextOpen => {
          if (!submitting) {
            onOpenChange(nextOpen);
          }
        }}
      >
        <DialogContent className='flex max-h-[85vh] w-[calc(100vw-32px)] flex-col gap-0 overflow-hidden p-0 sm:max-w-[520px]'>
          <DialogHeader className='border-b border-border px-5 pb-3 pt-5'>
            <DialogTitle>{tOperationsUsers('grantDialog.title')}</DialogTitle>
            <DialogDescription>
              {tOperationsUsers('grantDialog.description')}
            </DialogDescription>
          </DialogHeader>

          <div className='min-h-0 flex-1 space-y-3 overflow-y-auto px-5 py-4'>
            <div className='rounded-xl border border-border/70 bg-muted/[0.16] px-4 py-3'>
              <div className='grid grid-cols-[minmax(0,1fr)_minmax(0,1.5fr)] gap-x-4 gap-y-3 sm:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)_minmax(0,1fr)]'>
                <SummaryField
                  className='col-span-2 sm:col-span-1'
                  label={tOperationsUsers('grantDialog.summary.account')}
                  value={accountLabel}
                />
                <SummaryField
                  label={tOperationsUsers('grantDialog.summary.nickname')}
                  value={user?.nickname || '--'}
                />
                <SummaryField
                  label={tOperationsUsers(
                    'grantDialog.summary.availableCredits',
                  )}
                  value={formatAdminCredits(
                    Number(user?.available_credits || 0),
                    i18n.language,
                  )}
                />
                <SummaryField
                  label={tOperationsUsers('grantDialog.summary.currentPackage')}
                  value={currentPackageLabel}
                />
                <SummaryField
                  className='sm:col-span-2'
                  label={tOperationsUsers(
                    'grantDialog.summary.currentExpireAt',
                  )}
                  value={currentExpiry}
                />
              </div>
            </div>

            <fieldset
              className='min-w-0 space-y-3 disabled:opacity-70'
              disabled={Boolean(packageRetry)}
            >
              <div className='space-y-2'>
                <div className='grid gap-3 sm:grid-cols-[80px_minmax(0,1fr)] sm:items-center'>
                  <div className='text-sm font-semibold leading-9 text-foreground/90'>
                    {tOperationsUsers('grantDialog.fields.mode')}
                  </div>
                  <ChoiceChipGroup
                    value={grantMode}
                    onChange={value => {
                      setGrantMode(value as GrantMode);
                      setFormErrors(current => ({
                        ...current,
                        amount: undefined,
                        bootstrap: undefined,
                        productBid: undefined,
                        source: undefined,
                        validityPreset: undefined,
                        submit: undefined,
                      }));
                    }}
                    options={(
                      ['credits', 'package', 'referralReward'] as const
                    ).map(option => ({
                      value: option,
                      label: tOperationsUsers(
                        `grantDialog.modeOptions.${option}`,
                      ),
                    }))}
                  />
                </div>
              </div>

              {grantMode === 'credits' ? (
                <>
                  <div className='space-y-2'>
                    <div className='grid gap-3 sm:grid-cols-[80px_minmax(0,1fr)] sm:items-center'>
                      <div className='text-sm font-medium leading-8 text-muted-foreground'>
                        {tOperationsUsers('grantDialog.fields.source')}
                      </div>
                      <div className='sm:pl-1'>
                        <ChoiceChipGroup
                          value={creditFormState.source}
                          onChange={value => updateCreditField('source', value)}
                          options={sourceOptions}
                          compact
                        />
                      </div>
                    </div>
                    {formErrors.source ? (
                      <div className='text-xs text-destructive'>
                        {formErrors.source}
                      </div>
                    ) : null}
                  </div>

                  <div className='space-y-2'>
                    <div className='grid gap-2 sm:grid-cols-[80px_minmax(0,1fr)] sm:items-center'>
                      <div className='text-sm font-semibold leading-10 text-foreground/90'>
                        {tOperationsUsers('grantDialog.fields.amount')}
                      </div>
                      <Input
                        type='text'
                        inputMode='decimal'
                        autoComplete='off'
                        value={creditFormState.amount}
                        onChange={event =>
                          updateCreditField(
                            'amount',
                            sanitizePositiveDecimalInput(event.target.value),
                          )
                        }
                        placeholder={tOperationsUsers(
                          'grantDialog.placeholders.amount',
                        )}
                        className='h-10'
                      />
                    </div>
                    {formErrors.amount ? (
                      <div className='text-xs text-destructive'>
                        {formErrors.amount}
                      </div>
                    ) : null}
                  </div>

                  <div className='space-y-2'>
                    <div className='grid gap-2 sm:grid-cols-[80px_minmax(0,1fr)] sm:items-center'>
                      <div className='text-sm font-semibold leading-10 text-foreground/90'>
                        {tOperationsUsers('grantDialog.fields.validityPreset')}
                      </div>
                      <div className='flex gap-2'>
                        <Input
                          className='h-10'
                          value={creditFormState.validityValue}
                          inputMode='numeric'
                          aria-label={tOperationsUsers(
                            'grantDialog.customValidity.valueLabel',
                          )}
                          placeholder={tOperationsUsers(
                            'grantDialog.customValidity.valueLabel',
                          )}
                          onChange={event =>
                            updateCreditField(
                              'validityValue',
                              event.target.value,
                            )
                          }
                          disabled={submitting}
                        />
                        <Select
                          value={creditFormState.validityUnit}
                          onValueChange={value =>
                            updateCreditField(
                              'validityUnit',
                              value as CreditValidityUnit,
                            )
                          }
                          disabled={submitting}
                        >
                          <SelectTrigger
                            className='w-32 shrink-0'
                            aria-label={tOperationsUsers(
                              'grantDialog.customValidity.unitLabel',
                            )}
                          >
                            <SelectValue />
                          </SelectTrigger>
                          <SelectContent>
                            {CREDIT_VALIDITY_UNITS.map(unit => (
                              <SelectItem
                                key={unit}
                                value={unit}
                              >
                                {tOperationsUsers(
                                  `grantDialog.customValidity.units.${unit}`,
                                )}
                              </SelectItem>
                            ))}
                          </SelectContent>
                        </Select>
                      </div>
                    </div>
                    <div className='pl-[92px] text-xs text-muted-foreground'>
                      {tOperationsUsers('grantDialog.customValidity.hint')}
                    </div>
                    {formErrors.validityPreset ? (
                      <div className='text-xs text-destructive'>
                        {formErrors.validityPreset}
                      </div>
                    ) : null}
                  </div>

                  <div className='space-y-2'>
                    <div className='grid gap-2 sm:grid-cols-[80px_minmax(0,1fr)] sm:items-start'>
                      <div className='pt-2 text-sm font-semibold leading-none text-foreground/90'>
                        {tOperationsUsers('grantDialog.fields.note')}
                      </div>
                      <Textarea
                        value={creditFormState.note}
                        onChange={event =>
                          updateCreditField('note', event.target.value)
                        }
                        placeholder={tOperationsUsers(
                          'grantDialog.placeholders.note',
                        )}
                        rows={1}
                        className='min-h-[40px] resize-y'
                      />
                    </div>
                  </div>
                </>
              ) : grantMode === 'package' ? (
                <>
                  <div className='space-y-2'>
                    <div className='grid gap-2 sm:grid-cols-[80px_minmax(0,1fr)] sm:items-center'>
                      <div className='text-sm font-semibold leading-10 text-foreground/90'>
                        {tOperationsUsers('grantDialog.packageFields.product')}
                      </div>
                      <Select
                        value={packageFormState.productBid}
                        disabled={Boolean(packageRetry)}
                        onValueChange={value =>
                          updatePackageField('productBid', value)
                        }
                      >
                        <SelectTrigger>
                          <SelectValue
                            placeholder={tOperationsUsers(
                              bootstrapLoading
                                ? 'grantDialog.placeholders.productLoading'
                                : 'grantDialog.placeholders.product',
                            )}
                          />
                        </SelectTrigger>
                        <SelectContent>
                          {bootstrapLoading &&
                          !(bootstrapPayload?.plans.length || 0) ? (
                            <SelectItem
                              value='__loading'
                              disabled
                            >
                              {tOperationsUsers(
                                'grantDialog.placeholders.productLoading',
                              )}
                            </SelectItem>
                          ) : (
                            (bootstrapPayload?.plans || []).map(plan => (
                              <SelectItem
                                key={plan.product_bid}
                                value={plan.product_bid}
                              >
                                {resolvePackagePlanLabel(t, plan)}
                              </SelectItem>
                            ))
                          )}
                        </SelectContent>
                      </Select>
                    </div>
                    {formErrors.productBid ? (
                      <div className='text-xs text-destructive'>
                        {formErrors.productBid}
                      </div>
                    ) : null}
                    {formErrors.bootstrap ? (
                      <div className='text-xs text-destructive'>
                        {formErrors.bootstrap}
                      </div>
                    ) : null}
                  </div>

                  {timingUnavailable ? (
                    <div
                      role='alert'
                      className='text-sm text-destructive'
                    >
                      {staleTimingMessage ||
                        (blockedReasonKey
                          ? t(blockedReasonKey)
                          : tOperationsUsers(
                              'grantDialog.packageFields.timingUnavailable',
                            ))}
                    </div>
                  ) : deferredStart ? (
                    <div
                      className='grid gap-2 sm:grid-cols-[80px_minmax(0,1fr)] sm:items-center'
                      role='group'
                      aria-label={tOperationsUsers(
                        'grantDialog.packageFields.timing',
                      )}
                    >
                      <div className='text-sm font-semibold text-foreground/90'>
                        {tOperationsUsers('grantDialog.packageFields.timing')}
                      </div>
                      <ChoiceChipGroup
                        value={needsImmediateChoice ? '' : packageTiming}
                        onChange={value =>
                          updatePackageField(
                            'timing',
                            value as PackageGrantTiming,
                          )
                        }
                        options={[
                          {
                            value: 'after_current',
                            disabled: restriction === 'immediate_only',
                            label: tOperationsUsers(
                              'grantDialog.packageFields.afterCurrent',
                            ),
                          },
                          {
                            value: 'immediate',
                            label: tOperationsUsers(
                              'grantDialog.packageFields.immediate',
                            ),
                          },
                        ]}
                      />
                    </div>
                  ) : null}

                  {needsImmediateChoice && !timingUnavailable ? (
                    <p
                      role='alert'
                      className='text-sm text-muted-foreground'
                    >
                      {tOperationsUsers(
                        'grantDialog.packageFields.immediateOnly',
                      )}
                    </p>
                  ) : null}
                  {selectedPlan && !packageTimingBlocked ? (
                    <div className='rounded-xl border border-border/70 bg-muted/[0.12] px-4 py-3'>
                      <div className='grid gap-x-5 gap-y-3 sm:grid-cols-2'>
                        <SummaryField
                          label={tOperationsUsers(
                            'grantDialog.packageFields.packageName',
                          )}
                          value={packageName}
                        />
                        <SummaryField
                          label={tOperationsUsers(
                            'grantDialog.packageFields.credits',
                          )}
                          value={packageCreditsLabel}
                        />
                        <SummaryField
                          label={tOperationsUsers(
                            'grantDialog.packageFields.timing',
                          )}
                          value={packageStartLabel}
                          valueClassName='text-foreground tabular-nums'
                        />
                        <SummaryField
                          label={tOperationsUsers(
                            'grantDialog.confirmSummary.packageExpireAt',
                          )}
                          value={estimatedPlanExpiry}
                          valueClassName='text-foreground tabular-nums'
                        />
                      </div>
                      <div
                        aria-live='polite'
                        className='mt-3 text-xs leading-5 text-muted-foreground'
                      >
                        {packageTimingHint}
                      </div>
                    </div>
                  ) : null}

                  <div className='space-y-2'>
                    <div className='grid gap-2 sm:grid-cols-[80px_minmax(0,1fr)] sm:items-start'>
                      <div className='pt-2 text-sm font-semibold leading-none text-foreground/90'>
                        {tOperationsUsers('grantDialog.fields.note')}
                      </div>
                      <Textarea
                        value={packageFormState.note}
                        onChange={event =>
                          updatePackageField('note', event.target.value)
                        }
                        placeholder={tOperationsUsers(
                          'grantDialog.placeholders.note',
                        )}
                        rows={1}
                        className='min-h-[40px] resize-y'
                      />
                    </div>
                  </div>
                </>
              ) : (
                <>
                  <div className='rounded-xl border border-border/70 bg-muted/[0.12] px-4 py-3'>
                    <div className='grid gap-x-5 gap-y-3 sm:grid-cols-2'>
                      <SummaryField
                        label={tOperationsUsers(
                          'grantDialog.referralReward.currentCredits',
                        )}
                        value={referralCurrentCreditsLabel}
                      />
                      <SummaryField
                        label={tOperationsUsers(
                          'grantDialog.referralReward.currentExpireAt',
                        )}
                        value={referralCurrentExpiryLabel}
                        valueClassName={
                          referralRewardSummary?.expires_at
                            ? 'text-foreground'
                            : 'text-muted-foreground'
                        }
                      />
                      <SummaryField
                        label={tOperationsUsers(
                          'grantDialog.referralReward.validity',
                        )}
                        value={tOperationsUsers(
                          'grantDialog.referralReward.oneMonth',
                        )}
                      />
                      <SummaryField
                        label={
                          <ReferralGrantCountLabel
                            label={tOperationsUsers(
                              'grantDialog.referralReward.grantCount',
                            )}
                            tooltip={tOperationsUsers(
                              'grantDialog.referralReward.grantCountTooltip',
                            )}
                          />
                        }
                        value={referralGrantCountLabel}
                      />
                    </div>
                    <div className='mt-3 space-y-1 text-xs leading-5 text-muted-foreground'>
                      <p>
                        {tOperationsUsers(
                          'grantDialog.referralReward.description',
                        )}
                      </p>
                      <p>
                        {tOperationsUsers(
                          'grantDialog.referralReward.emptyDescription',
                        )}
                      </p>
                    </div>
                  </div>

                  <div className='space-y-2'>
                    <div className='grid gap-2 sm:grid-cols-[80px_minmax(0,1fr)] sm:items-center'>
                      <div className='text-sm font-semibold leading-10 text-foreground/90'>
                        {tOperationsUsers('grantDialog.fields.amount')}
                      </div>
                      <Input
                        type='text'
                        inputMode='numeric'
                        autoComplete='off'
                        value={referralRewardFormState.amount}
                        onChange={event =>
                          updateReferralRewardField(
                            'amount',
                            sanitizePositiveIntegerInput(
                              event.target.value,
                              referralRewardFormState.amount,
                            ),
                          )
                        }
                        placeholder={tOperationsUsers(
                          'grantDialog.placeholders.referralRewardAmount',
                        )}
                        className='h-10'
                      />
                    </div>
                    {formErrors.amount ? (
                      <div className='text-xs text-destructive'>
                        {formErrors.amount}
                      </div>
                    ) : null}
                    {formErrors.bootstrap ? (
                      <div className='text-xs text-destructive'>
                        {formErrors.bootstrap}
                      </div>
                    ) : null}
                  </div>

                  <div className='space-y-2'>
                    <div className='grid gap-2 sm:grid-cols-[80px_minmax(0,1fr)] sm:items-start'>
                      <div className='pt-2 text-sm font-semibold leading-none text-foreground/90'>
                        {tOperationsUsers('grantDialog.fields.note')}
                      </div>
                      <Textarea
                        value={referralRewardFormState.note}
                        onChange={event =>
                          updateReferralRewardField('note', event.target.value)
                        }
                        placeholder={tOperationsUsers(
                          'grantDialog.placeholders.note',
                        )}
                        rows={1}
                        className='min-h-[40px] resize-y'
                      />
                    </div>
                  </div>
                </>
              )}

              {formErrors.submit ? (
                <div className='rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive'>
                  {formErrors.submit}
                </div>
              ) : null}
            </fieldset>
          </div>

          {packageRetry ? (
            <div
              role='alert'
              className='border-t border-border px-5 py-3 text-sm text-foreground'
            >
              {tOperationsUsers('grantDialog.packageFields.retryUnconfirmed')}
            </div>
          ) : null}

          <DialogFooter className='gap-2 border-t border-border bg-background px-5 py-4'>
            <Button
              variant='outline'
              onClick={() => onOpenChange(false)}
              disabled={submitting}
            >
              {t('common.core.cancel')}
            </Button>
            <Button
              onClick={handleOpenConfirm}
              disabled={
                submitting || (grantMode === 'package' && packageTimingBlocked)
              }
            >
              {packageRetry
                ? t('common.core.retry')
                : tOperationsUsers('grantDialog.confirmButton')}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <AlertDialog
        open={confirmOpen}
        onOpenChange={nextOpen => {
          if (!submitting) {
            setConfirmOpen(nextOpen);
          }
        }}
      >
        <AlertDialogContent className='sm:max-w-[720px]'>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {grantMode === 'credits'
                ? tOperationsUsers('grantDialog.confirmTitle')
                : grantMode === 'package'
                  ? tOperationsUsers('grantDialog.packageConfirmTitle')
                  : tOperationsUsers('grantDialog.referralRewardConfirmTitle')}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {grantMode === 'credits'
                ? tOperationsUsers('grantDialog.confirmDescription')
                : grantMode === 'package'
                  ? packageTimingHint
                  : tOperationsUsers(
                      'grantDialog.referralRewardConfirmDescription',
                    )}
            </AlertDialogDescription>
          </AlertDialogHeader>

          <div className='grid gap-x-8 gap-y-3 text-sm sm:grid-cols-2'>
            <ConfirmSummaryItem
              label={tOperationsUsers('grantDialog.summary.account')}
              value={accountLabel}
            />
            <ConfirmSummaryItem
              label={tOperationsUsers('grantDialog.summary.nickname')}
              value={user?.nickname || '--'}
            />
            {confirmSummaryItems.map(item => (
              <ConfirmSummaryItem
                key={item.id}
                label={item.label}
                value={item.value}
              />
            ))}
          </div>

          <AlertDialogFooter>
            <AlertDialogCancel disabled={submitting}>
              {t('common.core.cancel')}
            </AlertDialogCancel>
            <AlertDialogAction
              onClick={event => {
                event.preventDefault();
                void handleSubmit();
              }}
              disabled={submitting}
            >
              {tOperationsUsers('grantDialog.submitButton')}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );
}
