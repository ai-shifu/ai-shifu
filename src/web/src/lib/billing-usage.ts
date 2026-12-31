import { BILLING_USAGE_SCENES, type BillingUsageScene } from '@/types/billing';

/** Read both legacy ledger labels and the current usage API. */
export function normalizeUsageScene(
  value?: string | null,
): BillingUsageScene | undefined {
  const scene = value?.trim();
  if (scene === 'production' || scene === 'learning') return 'learn';
  // The server classifies historical records. Here debug means editor simulation.
  return BILLING_USAGE_SCENES.find(key => key === scene);
}

export function normalizeUsageMode(scene: string, mode: string): string {
  if (normalizeUsageScene(scene) === 'tryout') {
    if (mode === 'listen') return 'audition';
    if (mode === 'learn' || mode === 'ask') return 'test_ask';
  }
  return mode;
}

export function isSpeechUsage(mode?: string): boolean {
  return mode === 'listen' || mode === 'audition';
}
