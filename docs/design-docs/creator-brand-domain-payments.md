---
title: Creator Brand Domain And Payments
status: implemented
owner_surface: shared
last_reviewed: 2026-12-24
canonical: true
---

# Creator Brand Domain And Payments

## Background

An eligible account can supply branding, a custom domain, WeChat OAuth, and
learner payment credentials. The effective domain selects the site's account
for all courses it can serve. A shared course keeps its original owner for
course permissions and usage.

## Goals

- Let an eligible course owner configure wide and square logos, one active
  custom domain, a WeChat OAuth app, and Stripe, Alipay, or WeChat Pay (the
  Ping++ integration was removed on 2026-11-25).
- Route learner payments on a custom domain to its account's configured
  merchant. Use the platform merchant on the official site.
- Keep secrets encrypted and write-only through public APIs.
- Bind every new learner order to the exact integration version used to create it.
- Preserve global configuration for existing courses and keep old callbacks
  working after an entitlement expires or credentials rotate.

## Non-Goals

- No new tenant hierarchy, platform commission, split settlement, or managed
  merchant onboarding.
- No per-course override in the first version.
- No silent fallback from an expired custom merchant to the platform merchant.
- No access to unrelated courses through a custom domain.

## Ownership And Entitlements

`BillingEntitlement` remains the access source. `branding_enabled` and
`custom_domain_enabled` retain their current meaning. Product or manual
entitlement payloads add `custom_wechat_enabled` and
`custom_payment_enabled`. The global `CREATOR_CUSTOMIZATION_ENABLED` switch
can prevent new configuration and new custom checkouts without disabling
historic callback processing.

User-entered settings are not stored inside entitlement payloads. They reuse
the SaaS plugin's unified `saas_user_configs` table with namespaced keys. Brand
settings use one mutable JSON key. Each integration version uses an encrypted
version key plus a small active-pointer key. The last verified version is used
for new requests, while old version rows remain addressable by existing orders.

Logo uploads use the managed courses OSS profile, accept only validated PNG,
JPEG, or WebP content up to 2 MB, and preserve the extension in the object key.
Saved logo URLs may point only to configured managed-storage hosts or local
managed storage. A custom domain becomes effective only after TXT ownership,
the configured CNAME target, and a trusted matching TLS certificate are all
present.

## Runtime Resolution

Site branding follows the effective request domain in both the teacher backend
and learner pages. The configured official `HOST_URL` always uses global
platform branding, even if the account or course owner has customer branding
or the official host was accidentally entered as a customer binding. Unknown,
disabled, expired, unverified, or non-TLS customer bindings also use global
branding. An effective customer domain selects its owner's wide/square logos,
favicon, home destination, and contact destination. Account switches and
course changes do not select a different site brand.

A verified custom domain can serve courses its account owns or can view in
the teacher dashboard. Runtime config checks this even when the initial host
lookup missed the binding. The charge endpoint checks the course on the
learner's order. Denials return course not found. Visitors retain their own
preview and payment requirements.

The effective request host selects the payment channels, Stripe publishable
key and checkout credentials. The API reads the first `X-Forwarded-Host`
value only when the immediate TCP peer is listed in `TRUSTED_PROXY_CIDRS`,
and otherwise uses `Host`. Bundled Nginx gateways overwrite `X-Forwarded-Host`
with `$host` and clear `Forwarded` so client headers cannot spoof the checkout
merchant. Neither a course ID nor the legacy `creator_bid` selector can choose
a merchant.

| Request site | Learner checkout |
| --- | --- |
| Official site or no effective custom domain | Platform channels and credentials |
| Custom domain with independent payments disabled and no active merchant | Platform channels and credentials |
| Custom domain with independent payments enabled | Only the domain account's verified channels, even on shared courses |
| Custom payments disabled while a merchant remains active | Block checkout until the account's payment settings are resolved |

An enabled account with no verified channels cannot charge. The platform
WeChat app is used on the official site. Custom hosts continue to suppress
WeChat OAuth redirects. JSAPI requires an OpenID issued by the selected app.
Secrets never appear in runtime config.

Stripe Checkout sends learners back to the verified site where they started
payment, including when that site uses platform settlement. A hosted session
can resume only if both browser return URLs still match the current site.
Provider webhook destinations stay independent of these browser redirects.

Authoring detail, save, publish, and preview responses generate course links on
the exact effective customer host used for the request. Official requests use
the configured official origin and never fall back to the course owner's
customer domain. Invalid hosts do not become course-link destinations.
Existing shared links are not rewritten. Payment callbacks and OAuth callback
origins retain their separate configuration contracts.

Custom WeChat identities use an App-ID-scoped credential identifier. The
platform app keeps the legacy identifier shape for compatibility. Platform
JSAPI checkout requires a platform-scoped OpenID and does not substitute a
custom-app binding.

## Payments And Callbacks

Order initialization checks domain access against the same required JSON
`course_id` used to create the order. Other course selectors cannot override it.
Learner orders keep the course owner in `creator_bid`. When generating a
charge, save the merchant in `payment_creator_bid` and the credential version
in `payment_integration_bid`. Both are empty for platform checkout. Earlier
independent transactions with only a version use their original `creator_bid`.
Reopening a pending order under a different merchant requires closing the
previous attempt before issuing a replacement. Provider credentials are
scoped to the operation.

Custom webhooks use the stable platform API route
`/api/order/webhooks/<provider>/<callback_token>`. The token resolves an
integration version before signature verification. The verified provider
result must match the order's payment integration snapshot. Duplicate and
out-of-order notifications keep the existing idempotent order transitions.

When entitlement or configuration becomes unavailable, new custom payments
stop. Existing webhook, sync, refund, and reconciliation operations continue
with the snapshotted integration version.

## Order Ownership And Reporting Boundaries

Independent payment and independent domain are separate reporting dimensions.
They must not be inferred from each other.

For historical platform-domain orders that used an independent payment
channel, the order remains an AI-Shifu platform order. The order belongs in the
teacher-facing order menu and in operator order management, but reporting must
mark it as `creator` settlement so it contributes to GMV/order counts without
being counted as platform-collected revenue.

For custom-domain orders, the order may still be written to the shared learner
order tables for authorization, callbacks, refunds, reconciliation, and support.
The custom-domain dashboard scope is narrower than "all orders for this
teacher". It is the current `domain_binding_bid` plus the domain account.
If that product surface is limited to owner-collected payments, it should also
filter to creator settlement. Operator tooling may keep an audit/search view,
but platform-domain order lists should not silently mix in custom-domain orders.

Custom-domain order reporting needs an order-time snapshot instead of deriving
history from current configuration. The required snapshot fields are:

- request host at checkout time
- matched `domain_binding_bid`
- whether the order was created from a custom domain
- settlement owner (`platform` or `creator`)
- payment integration snapshot already used for independent payment

This follow-up is intentionally separate from the first platform-domain
independent-payment reporting pass.

## Public Interfaces

- `GET /api/billing/customization`
- `PUT /api/billing/customization/branding`
- `POST /api/billing/customization/branding/logo`
- `POST /api/billing/customization/domains`
- `POST /api/billing/customization/domains/<domain_binding_bid>/verify`
- `DELETE /api/billing/customization/domains/<domain_binding_bid>`
- `PUT /api/billing/customization/integrations/<provider>`
- `POST /api/billing/customization/integrations/<provider>/verify`
- `DELETE /api/billing/customization/integrations/<provider>`
- `POST /api/order/webhooks/<provider>/<callback_token>`

Secret-bearing writes replace complete secret sets. Reads expose only masked
metadata such as `secret_configured`, readiness, last verification time, and
the callback URL.

## Rollout And Compatibility

Schema and read paths land first, followed by configuration APIs, runtime
resolution, payment dispatch, and the admin UI. A whitelist/manual entitlement
is used for the first production accounts before product payloads grant the
capability automatically. Existing environment configuration, old order rows,
and standard-domain behavior remain valid throughout rollout.
