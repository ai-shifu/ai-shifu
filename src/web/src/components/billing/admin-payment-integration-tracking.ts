export const ADMIN_PAYMENT_INTEGRATION_EVENTS = {
  ATTEMPT: 'operator_payment_integration_action_attempt',
  RESULT: 'operator_payment_integration_action_result',
} as const;

export type TrackedAdminPaymentProvider = 'wechatpay' | 'alipay';
export type AdminPaymentIntegrationAction = 'activate' | 'disable';
export type AdminPaymentIntegrationOutcome = 'success' | 'failed';
export type AdminPaymentIntegrationErrorCategory =
  | 'none'
  | 'invalid_config'
  | 'request_error';

export type AdminPaymentIntegrationAttemptPayload = {
  surface: 'admin_billing_entitlements';
  provider: TrackedAdminPaymentProvider;
  action: AdminPaymentIntegrationAction;
  is_create_flow: boolean;
};

export type AdminPaymentIntegrationResultPayload =
  AdminPaymentIntegrationAttemptPayload & {
    outcome: AdminPaymentIntegrationOutcome;
    error_category: AdminPaymentIntegrationErrorCategory;
  };

type TrackEventFn = (
  eventName: string,
  eventData?: Record<string, unknown>,
) => Promise<void> | void;

export function isTrackedAdminPaymentProvider(
  provider: string,
): provider is TrackedAdminPaymentProvider {
  return provider === 'wechatpay' || provider === 'alipay';
}

export function trackAdminPaymentIntegrationAttempt(
  trackEvent: TrackEventFn,
  input: {
    provider: TrackedAdminPaymentProvider;
    action: AdminPaymentIntegrationAction;
    isCreateFlow: boolean;
  },
): void {
  const payload: AdminPaymentIntegrationAttemptPayload = {
    surface: 'admin_billing_entitlements',
    provider: input.provider,
    action: input.action,
    is_create_flow: Boolean(input.isCreateFlow),
  };
  try {
    void Promise.resolve(
      trackEvent(ADMIN_PAYMENT_INTEGRATION_EVENTS.ATTEMPT, payload),
    ).catch(() => {});
  } catch {
    // Analytics must remain fail-open and never interrupt billing operations.
  }
}

export function trackAdminPaymentIntegrationResult(
  trackEvent: TrackEventFn,
  input: {
    provider: TrackedAdminPaymentProvider;
    action: AdminPaymentIntegrationAction;
    isCreateFlow: boolean;
    outcome: AdminPaymentIntegrationOutcome;
    errorCategory: AdminPaymentIntegrationErrorCategory;
  },
): void {
  const payload: AdminPaymentIntegrationResultPayload = {
    surface: 'admin_billing_entitlements',
    provider: input.provider,
    action: input.action,
    is_create_flow: Boolean(input.isCreateFlow),
    outcome: input.outcome,
    error_category: input.errorCategory,
  };
  try {
    void Promise.resolve(
      trackEvent(ADMIN_PAYMENT_INTEGRATION_EVENTS.RESULT, payload),
    ).catch(() => {});
  } catch {
    // Analytics must remain fail-open and never interrupt billing operations.
  }
}
