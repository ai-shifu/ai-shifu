# Operator package timing

## Purpose / Big Picture

Operators can make one free preorder for a user or activate a plan now.
The [product spec](../../product-specs/operator-user-points-grant.md) covers
eligibility, compatibility and analytics.

## Progress

- [x] 2026-12-28 22:43 UTC. Traced package grants and defined analytics.
- [x] 2026-12-30 12:47 UTC. Tested the desired preorder behavior against
  the previous implementation. It accepted multiple gifts and left credits
  unreserved, so the ordinary expiry event could not activate them.
- [x] 2026-12-30 12:58 UTC. Reused checkout validation and renewal events.
  Verified immediate activation, delayed activation, retries and expiry.
- [x] 2026-12-30 13:54 UTC. Verified paid renewal protection and older
  admin requests. Confirmed account closure removes the gift reservation
  and keeps paid preorders available for refund review.

## Surprises & Discoveries

A platform-issued renewal alone can switch the active plan early. The
existing preorder metadata makes settlement reserve the credits and track
the next product until the subscription boundary.

## Decision Log

Use the customer's single preorder slot. Keep the order free and record
its actual manual origin. An incompatible preorder must fail without
silently switching plans. Keep the explicit immediate option.

## Outcomes & Retrospective

Ordinary expiry and downgrade events activate the free period. Payment
adapters, renewal workers, subscriptions and schema stay unchanged.

## Context and Orientation

The operations dialog posts the timing to the existing package endpoint.
Manual grants and customer purchases lock and recheck the same subscription.

## Plan of Work

Use the existing grant for immediate access. For a preorder, validate the
target through checkout and settle one manual order with preorder metadata.

## Concrete Steps

Run the operator checkout, billing preorder and admin user route tests in
the API, then the grant dialog and operations users page tests in the web app.

## Validation and Acceptance

At catalog lookup, at locking read and exactly at expiry, test each outcome.
No preorder permits a fresh start. A due preorder blocks checkout. An
activated preorder permits upgrading the existing subscription.

## Idempotence and Recovery

Look up the request before validating the preview. An expired preview needs
fresh confirmation. Retries of the same request reuse the original order.

## Interfaces and Dependencies

Timing and preview fields are optional. Keep the standard renewal worker
running. No additional job, provider credential or data migration is needed.
