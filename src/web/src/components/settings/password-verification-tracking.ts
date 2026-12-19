import { EVENT_NAMES, useTracking } from '@/hooks/use-tracking';
import { getTrackingIdentityGeneration } from '@/lib/tracking';
import { requiresSmsCaptcha } from './password-contacts';

type Method = 'phone' | 'email' | 'current_password' | 'fallback';
type Action = 'send_code' | 'change_password';

export function usePasswordVerificationTracking(method: Method | null) {
  const { trackEvent } = useTracking();

  function emit(name: string, data: Record<string, string>) {
    try {
      void Promise.resolve(trackEvent(name, data)).catch(() => {});
    } catch {
      // A tracking failure must never interrupt verification or session cleanup.
    }
  }

  return async (action: Action, request: () => Promise<unknown>) => {
    if (!method) return request();
    const generation = getTrackingIdentityGeneration();
    emit(EVENT_NAMES.USER_PASSWORD_VERIFICATION_ATTEMPT, { action, method });
    let result = 'failed';
    try {
      const response = await request();
      result =
        action === 'send_code' &&
        method === 'phone' &&
        requiresSmsCaptcha(response)
          ? 'captcha_required'
          : 'success';
      return response;
    } finally {
      if (generation === getTrackingIdentityGeneration()) {
        emit(EVENT_NAMES.USER_PASSWORD_VERIFICATION_RESULT, {
          action,
          method,
          result,
        });
        if (method === 'current_password' || method === 'fallback') {
          emit(EVENT_NAMES.USER_PASSWORD_CHANGE_RESULT, { result });
        }
      }
    }
  };
}
