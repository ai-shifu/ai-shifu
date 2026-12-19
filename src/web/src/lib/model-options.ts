import type { ModelOption } from '@/types/shifu';

type ModelOptionMetadataInput = {
  credit_multiplier?: unknown;
  creditMultiplier?: unknown;
  credit_multiplier_label?: unknown;
  creditMultiplierLabel?: unknown;
  is_default?: unknown;
  isDefault?: unknown;
};

export const normalizeModelOptionMetadata = (
  item: ModelOptionMetadataInput,
) => {
  const rawMultiplier = item.credit_multiplier ?? item.creditMultiplier;
  const parsedMultiplier = Number(rawMultiplier);
  const creditMultiplier =
    Number.isFinite(parsedMultiplier) && parsedMultiplier > 0
      ? Math.ceil(parsedMultiplier)
      : null;
  const creditMultiplierLabel = String(
    item.credit_multiplier_label || item.creditMultiplierLabel || '',
  ).trim();
  return {
    creditMultiplier,
    creditMultiplierLabel,
    isDefault: Boolean(item.is_default ?? item.isDefault),
  };
};

export function formatModelCreditMultiplier(
  multiplier: number | null | undefined,
  label: string | null | undefined,
  suffix: string,
): string {
  return label || (multiplier ? `${multiplier}${suffix}` : '');
}

export const normalizeModelOptions = (list: any): ModelOption[] => {
  if (!Array.isArray(list)) return [];
  const seen = new Set<string>();
  const options: ModelOption[] = [];

  list.forEach(item => {
    if (typeof item === 'string') {
      const value = item.trim();
      if (value && !seen.has(value)) {
        seen.add(value);
        options.push({ value, label: value });
      }
      return;
    }

    if (item && typeof item === 'object') {
      const value = String(item.model || item.value || '').trim();
      if (!value || seen.has(value)) {
        return;
      }
      const labelSource =
        item.display_name || item.displayName || item.label || value;
      const label = String(labelSource || value).trim() || value;
      seen.add(value);
      options.push({
        value,
        label,
        ...normalizeModelOptionMetadata(item),
      });
    }
  });

  return options;
};
