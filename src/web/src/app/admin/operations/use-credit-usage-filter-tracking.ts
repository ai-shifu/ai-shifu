import { useCallback } from 'react';
import { useTracking } from '@/hooks/use-tracking';
import {
  BILLING_USAGE_MODES,
  BILLING_USAGE_SCENES,
  type BillingUsageMode,
  type BillingUsageScene,
} from '@/types/billing';

type Scene = BillingUsageScene | 'all';
type Mode = BillingUsageMode | 'all';

export default function useCreditUsageFilterTracking(
  surface: 'course' | 'user',
  appliedScene: Scene,
  appliedMode: Mode,
) {
  const { trackEvent } = useTracking();

  return useCallback(
    (scene: Scene, mode: Mode) => {
      if (
        (scene === appliedScene && mode === appliedMode) ||
        (scene === 'all' && mode === 'all') ||
        (scene !== 'all' && !BILLING_USAGE_SCENES.includes(scene)) ||
        (mode !== 'all' && !BILLING_USAGE_MODES.includes(mode))
      ) {
        return;
      }

      try {
        void Promise.resolve(
          trackEvent('operator_credit_usage_filter_applied', {
            surface,
            usage_scene: scene,
            usage_mode: mode,
          }),
        ).catch(() => {});
      } catch {
        // Analytics failures must never interrupt filtering.
      }
    },
    [appliedMode, appliedScene, surface, trackEvent],
  );
}
