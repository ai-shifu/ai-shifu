import type { useTracking } from '@/hooks/use-tracking';

type RecoveryDecision =
  | { surface: 'editor'; action: 'retry' | 'copy' | 'discard' }
  | {
      surface: 'preview' | 'publish';
      action: 'use_saved_draft' | 'return_to_editing';
    };

export function trackDraftRecovery(
  trackEvent: ReturnType<typeof useTracking>['trackEvent'],
  decision: RecoveryDecision,
) {
  try {
    void Promise.resolve(
      trackEvent('creator_lesson_draft_recovery_action', decision),
    ).catch(() => undefined);
  } catch {
    // Recovery must remain available when tracking is unavailable.
  }
}
