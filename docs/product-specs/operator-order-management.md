---
title: Operator Order Management
status: implemented
owner_surface: frontend
last_reviewed: 2026-11-09
canonical: true
---

# Operator Order Management

## Goal

Add a new operator-only global order management page under `Operations`, while keeping the existing creator-facing `/admin/orders` page unchanged.

## Current Implementation

The operator page and its list, detail, and overview endpoints are implemented.
It has separate learning-order and credit-order views. Learning-order
aggregates count non-deleted course orders and sum successful paid amounts.
The independent-payment attribution and platform/teacher collection split
below are proposed reporting extensions. The current learning-order query does
not filter by order surface, settlement owner, or payment integration.

The current paths are `src/api/flaskr/service/order/admin.py` and the Web frontend
`admin/operations/orders/page.tsx`. Coverage lives in `test_admin_orders.py`,
`test_open_api_operator_permissions.py`, and the Web frontend orders page suite.

## Scope

- Add a new operator menu entry: `Operations > Order Management`
- Add a new operator page route: `/admin/operations/orders`
- Add operator-only backend list/detail APIs for global orders
- Support richer operator filters and fields than the legacy creator order page
- Reuse existing shared admin table/pagination/filter components where possible

## Non-goals

- Do not change the existing creator order page behavior or route
- Do not merge creator and operator order pages into one shared large abstraction
- Do not change order persistence schema

## Data coverage

The new operator order page must include all legacy course-order records from the `order_orders` domain, including:

- user-initiated purchase orders
- coupon / redemption-based zero-paid orders
- import-activation orders (`manual`)
- Open API grant orders (`open_api`)
- platform-domain learner orders paid through a teacher-owned Alipay or WeChat
  Pay integration

Custom-domain learner orders are a separate reporting scope. They may still be
stored in `order_orders`, but the default platform-domain operator view should
not silently mix them in once checkout captures domain attribution. Operator
audit/search can expose them through an explicit source filter.

## Proposed independent payment scope

The first order-management upgrade targets the case where a teacher has no
custom domain but has a configured independent payment channel.

These orders are still platform orders because course discovery, checkout, and
authorization happen on the AI-Shifu domain. The platform does not collect the
funds, so order reporting must distinguish:

- `order_surface`: platform domain
- `settlement_owner`: platform or teacher
- `payment_channel`: Ping++, Stripe, Alipay, or WeChat Pay
- `payment_integration_bid`: blank for platform credentials, populated for a
  teacher-owned integration

GMV and order-count metrics may include both platform and teacher-collected
orders. Platform revenue/collections must exclude `settlement_owner=teacher`.

## Backend design

### Routes

Add new operator routes under the existing operator namespace:

- `GET /shifu/admin/operations/orders`
- `GET /shifu/admin/operations/orders/<order_bid>/detail`

### Query behavior

The operator list API is global and must not be limited to the current creator's own courses.

Supported filters:

- `user_keyword`
- `order_bid`
- `shifu_bid`
- `course_name`
- `status`
- `order_source`
- `payment_channel`
- `start_time`
- `end_time`

### Derived order source

Return a backend-derived `order_source` + `order_source_key`:

- `import_activation`
- `open_api`
- `coupon_redeem`
- `user_purchase`

Suggested mapping:

- `payment_channel == manual` -> `import_activation`
- `payment_channel == open_api` -> `open_api`
- has coupon usage and `paid_price == 0` -> `coupon_redeem`
- otherwise -> `user_purchase`

### DTO strategy

Extend the existing admin order summary/detail DTO payloads instead of creating a parallel incompatible shape, so the new operator detail drawer can reuse existing display patterns.

The proposed attribution extension adds these non-secret fields:

- `settlement_owner`
- `settlement_owner_key`
- `is_custom_payment`
- `payment_integration_bid`
- `payment_integration_label` or a masked provider summary when available

Do not return merchant secrets.

### Open API learner access

Partner learner-access APIs are separate from the operator order-management web
page. This extension adds no web menu, enrollment button, or course-page entry
point. It does not change shared course-entry checks, course management/editing
permissions, or token-authenticated admin enrollment routes.

The existing partner endpoints are:

- `POST /api/open-api/v1/order/query`
- `POST /api/open-api/v1/order/grant`
- `POST /api/open-api/v1/order/revoke`

Every request must authenticate using the `X-User-Uid` and `X-Api-Key` headers.
The UID must identify the active, non-deleted account that owns that key. The
operator role comes from the current server-side user record, not a key-scoped
role snapshot or a client-supplied `owner_bid`, `is_operator`, or other role claim.

| Key owner | Query learner access | Grant learner access | Revoke learner access |
| --- | --- | --- | --- |
| Ordinary account | Own courses only | Own published courses only | Own courses only |
| Operator account | Any existing course | Any published course | Own courses only |

An operator's own courses retain the existing owner behavior. Removing the
operator role takes effect on subsequent requests without rotating the key:
cross-creator query/grant requests are then rejected, while owner permissions
remain unchanged. Deleting the key owner's account invalidates authentication.
All roles must pass the course-existence check before learner lookup, account
creation, order changes, or notifications; an operator cannot grant a missing
or deleted course.

Requests retain `shifu_bid`, `user_identify`, and `user_identify_type` (`phone` or
`email`, defaulting to `phone`) in JSON or form data. Clients must check the
normal JSON response `code`: `0` indicates success; a nonzero code indicates a
business or authentication error even when the HTTP status is `200`. Successful
responses retain their existing `data` shapes:

- query: `authorized` and `order_bid` (null when no active authorization exists);
- grant: `order_bid`;
- revoke: `order_bid` and `status` set to `revoked`.

Queries match only non-deleted successful orders for the exact learner and
course; unknown learners are reported as unauthorized without creating an
account. Grant returns the existing active authorization when one is already
present. Otherwise, it reuses the existing activation importer, including
automatic account/credential creation for an unregistered learner, a zero-price
order with payment channel `open_api`, and any existing notification behavior.
The order keeps the course creator in `creator_bid` and records the
authenticated key owner in `granted_by_user_bid`, so an operator grant on
another creator's course stays attributable. Every grant requires a live
published course, including a repeat grant for a learner who already has
access; draft-only courses are rejected before any learner lookup or account
creation.
This is not a new notification mechanism or a guarantee of concurrency-safe
idempotency. Rejected requests do not reach that importer or send notifications.

This specification describes the code contract, not deployment status or
approval to enroll real learners.

## Frontend design

### Route

- `src/web/src/app/admin/operations/orders/page.tsx`

### Layout

Match existing operator pages:

- title
- filter panel
- table shell
- right-side detail drawer

### Filters

- user: BID / mobile / email
- order ID
- course ID
- course name
- status
- order source
- payment channel
- order created time range

### Table fields

- created at
- order ID
- user
- course
- order source
- status
- amount block (`paid`, `payable`, `discount`)
- payment channel
- coupon / redemption code summary
- updated at
- action

### Metrics

The proposed attribution-aware overview separates collection amounts. Its
recommended cards are:

- total order count
- paid GMV
- platform-collected amount
- teacher-collected amount

Existing paid-count/status metrics can stay unchanged.

## Implementation Plan: Platform Domain + Independent Payment

1. Backend DTO and query preparation:
   - derive `settlement_owner=teacher` when `payment_integration_bid` is present
     on a learner order;
   - derive `settlement_owner=platform` otherwise;
   - add list/detail DTO fields and filters without changing old default query
     behavior.
2. Operator order APIs:
   - extend `GET /shifu/admin/operations/orders` filters with
     `settlement_owner` and payment credential scope;
   - extend overview aggregation to return GMV, platform-collected amount, and
     teacher-collected amount.
3. Teacher order APIs:
   - expose the same non-secret settlement fields on the existing creator order
     list/detail payloads so teachers can identify independent-payment orders.
4. Frontend:
   - add filters and columns to the operator order page;
   - add a lightweight settlement marker to the teacher order menu;
   - update i18n strings and generated key typings.
5. Tests:
   - add backend coverage for platform-domain orders paid by a teacher-owned
     integration;
   - assert operator and creator lists both include the order;
   - assert platform-collected metrics exclude it and teacher-collected metrics
     include it;
   - add focused frontend request/column rendering tests.

### Detail drawer

Reuse the existing order-detail information structure, but call the new operator detail API.

## Testing

- backend unit tests for operator list/detail behavior and order-source derivation
- frontend tests for menu visibility and the new operator page filter/request behavior
- regenerate i18n key typings after adding translations
