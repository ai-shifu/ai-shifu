---
title: Admin Payment Integration Analytics
status: implemented
owner_surface: frontend
last_reviewed: 2026-12-09
canonical: true
---

# Admin Payment Integration Analytics

This spec defines the Umami product-analytics contract for operator management of
course-owner payment integrations in `AdminBillingEntitlementDialog`. It follows
[Frontend Product Analytics](../references/frontend-product-analytics.md).

## Operator payment integration actions

- Business question: whether operators successfully activate or disable
  course-owner payment integrations (`wechatpay` and `alipay`) from the billing
  entitlements dialog, and how often activation fails credential validation
  versus API/request failures.
- Metric definition: per-action completion rate (`outcome = success` divided by
  total attempts) and validation-failure rate (`error_category = invalid_config`
  divided by total activate attempts) by `provider` and `action` within a
  reporting window. Because an unexpected transport error or page unload may
  interrupt a sequence, report attempt and result counts side by side rather
  than assuming a strict 1:1 row join.
- Event name(s):
  - `operator_payment_integration_action_attempt`
  - `operator_payment_integration_action_result`
- Actor and surface: authenticated billing operators on
  `surface = admin_billing_entitlements`.
- Trigger:
  - `operator_payment_integration_action_attempt` fires when `handleSubmit`
    begins saving/verifying a selected payment integration (`action = activate`)
    or disabling a previously verified integration that the operator deselected
    (`action = disable`).
  - `operator_payment_integration_action_result` fires once for that action when
    it reaches a terminal outcome (`outcome = success` when verified/disabled,
    `outcome = failed` with `error_category = invalid_config` when verification
    returns `status = failed`, or `outcome = failed` with
    `error_category = request_error` when save, verify, or disable throws).
- Population: authenticated billing operators submitting the entitlement dialog
  in `/admin/operations/billing`. Unauthenticated users, learners, and regular
  teachers cannot open this surface and are excluded. Draft autosaves and dialog
  opens emit no activation/disable events.
- Count unit: individual provider action attempt (one pair per provider per
  accepted dialog submission).
- Deduplication: none across separate submissions; the dialog's `submitting`
  guard prevents duplicate concurrent submissions for the same click.
- Correlation: aggregate by `surface`, `provider`, `action`, and
  `is_create_flow`; no creator identifier, mobile/email, or integration ID is
  emitted.
- Consumers: operator billing-operations reliability and onboarding reports.
- Compatibility: additive (new event family).
- Verification: `src/web/src/app/admin/billing/admin/page.test.tsx` verifies
  exact event names and allowlisted payloads for activate success,
  `invalid_config` failure, and disable success, asserts absence of credentials
  and raw error messages, and proves tracking failures do not alter dialog
  behavior.

| Field | Type | Allowed values | Cardinality | Privacy class | Why required |
| --- | --- | --- | --- | --- | --- |
| `surface` | string | `admin_billing_entitlements` | low | non-personal | Identifies the operator workflow surface |
| `provider` | string | `wechatpay`, `alipay` | low | non-personal | Breaks down activation/disable reliability by provider |
| `action` | string | `activate`, `disable` | low | non-personal | Separates credential activation from deactivation |
| `is_create_flow` | boolean | `true`, `false` | low | non-personal | Distinguishes initial onboarding grants from updates |
| `outcome` | string (result only) | `success`, `failed` | low | non-personal | Measures terminal completion rate |
| `error_category` | string (result only) | `none`, `invalid_config`, `request_error` | low | non-personal | Separates credential validation failures from transport/server errors |

Do not emit merchant IDs, AppIDs, private keys, public keys, certificates, API
v3 keys, callback URLs, creator contact identifiers, creator IDs, or raw
backend error messages.

Source: `src/web/src/components/billing/AdminBillingEntitlementDialog.tsx` and
`src/web/src/components/billing/admin-payment-integration-tracking.ts`.
