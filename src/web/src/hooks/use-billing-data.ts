import useSWR from 'swr';
import api from '@/api';
import { useEnvStore } from '@/store';
import {
  BILLING_OVERVIEW_SWR_KEY,
  BILLING_PASSIVE_REQUEST_CONFIG,
  BILLING_WALLET_BUCKETS_SWR_KEY,
  buildBillingSwrKey,
} from '@/lib/billing';
import type {
  BillingWalletBucketList,
  CreatorBillingOverview,
} from '@/types/billing';

const BILLING_SWR_OPTIONS = {
  revalidateOnFocus: false,
} as const;

function useBillingEnabled(): boolean {
  return useEnvStore(state => state.billingEnabled === 'true');
}

export function useBillingOverview() {
  const billingEnabled = useBillingEnabled();

  return useSWR<CreatorBillingOverview>(
    billingEnabled ? buildBillingSwrKey(BILLING_OVERVIEW_SWR_KEY) : null,
    async () =>
      (await api.getBillingOverview(
        {},
        BILLING_PASSIVE_REQUEST_CONFIG,
      )) as CreatorBillingOverview,
    BILLING_SWR_OPTIONS,
  );
}

export function useBillingWalletBuckets(enabled = true) {
  const billingEnabled = useBillingEnabled();

  return useSWR<BillingWalletBucketList>(
    billingEnabled && enabled
      ? buildBillingSwrKey(BILLING_WALLET_BUCKETS_SWR_KEY)
      : null,
    async () =>
      (await api.getBillingWalletBuckets(
        {},
        BILLING_PASSIVE_REQUEST_CONFIG,
      )) as BillingWalletBucketList,
    BILLING_SWR_OPTIONS,
  );
}
