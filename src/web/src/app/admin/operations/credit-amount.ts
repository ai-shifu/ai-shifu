import type { EnvStoreState } from '@/types/store';

// Until the server supplies its limit, enforce only the DECIMAL(20, 10) scale.
export const selectCreditInputPrecision = (state: EnvStoreState) =>
  state.billingCreditPrecision ?? 10;

// Compare the typed digits directly. Number conversion can round a valid
// ten-place amount or hide an extra digit before the server sees it.
export const isPositiveCreditAmount = (value: string, precision: number) => {
  const text = value.trim();
  if (!/^\d*(?:\.\d*)?$/.test(text) || !/[1-9]/.test(text)) return false;
  const [whole, fraction = ''] = text.split('.');
  return (
    whole.replace(/^0+/, '').length <= 10 &&
    fraction.replace(/0+$/, '').length <= precision
  );
};
