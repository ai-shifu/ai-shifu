---
title: Language Selection Analytics
status: implemented
owner_surface: frontend
last_reviewed: 2026-11-30
canonical: true
---

# Language Selection Analytics

The producer and regression tests live in
`src/web/src/components/language-select/LanguageSelect.tsx` and
`LanguageSelect.test.tsx`. The weekly breakdown below describes the intended
reporting contract.

- Business question: among deliberate language selections, how often is each supported language chosen, and on which entry surface? This informs whether to prioritize locale-specific copy improvements and where to make language switching easier to find.
- Metric definition: weekly count of `user_language_selected` events with the selected locale (including `ur-PK`), divided by the weekly count of all `user_language_selected` events; segment both counts by `surface`. This is a share of deliberate selections, not a conversion rate from eligible views or a count of successfully persisted preferences.
- Event: `user_language_selected`.
- Actor and surface: any guest, learner, or teacher using the login selector (`login`), learner menu (`learner_menu`), or admin menu (`admin_menu`). Learner preview is included when its menu is shown. Internal and test traffic is not filtered by the producer; consumers must apply their existing traffic filters or state this limitation.
- Trigger: once in `LanguageSelect.onValueChange` when the user chooses a supported locale different from the selector's current value, before changing the interface language. Browser detection, account preference hydration, and a selection of the current locale are excluded.
- Count unit and deduplication: one accepted selector change. There is no persisted or session-wide deduplication; later deliberate changes count again. The current-value guard and in-flight target guard prevent same-language and rapid repeat selections from counting. A failed language change releases its in-flight guard for a retry.
- Correlation and privacy: no resource or user ID is attached. `selected_locale` is checked against the supported-locale inventory and `surface` is a fixed enum; the shared tracking path handles identity separately. No labels, text, URLs, or errors are included.
- Consumers: aggregate weekly language-selection report by selected locale and surface. No checked-in query or dashboard consumes this new event; it is additive and does not change historical event meanings.
- Verification: focused selector tests cover exact event name and payload, Urdu and other locales, all three surfaces, automatic/duplicate/unsupported selection exclusions, retry after a failed language change, and synchronous or asynchronous tracking failure without changing the selected language.

| Field             | Type   | Allowed values                               | Cardinality | Privacy class     | Why required                         |
| ----------------- | ------ | -------------------------------------------- | ----------- | ----------------- | ------------------------------------ |
| `selected_locale` | string | supported codes from `src/i18n/locales.json` | low         | non-personal enum | compare supported languages |
| `surface`         | string | `login`, `learner_menu`, `admin_menu`        | low         | non-personal enum | compare entry points                 |
| `opened_by_hover` | boolean | optional, `true` | low | non-personal | identify accepted changes from hover-open menus |

## Account menu hover entry

The weekly language-selection report can measure the share of deliberate
account-menu changes that started by hovering over Language. For each menu
surface, divide selections with `opened_by_hover: true` by all selections on
that surface after rollout. Include guests and learner preview on the same
terms as other account-menu changes.

Add the optional boolean `opened_by_hover` only to an accepted change made
during a picker opening initiated by desktop mouse hover. A subsequent click
on the already open trigger keeps that origin. Closing ends the opening.
Highlighting an option, opening or dismissing the menu, and choosing the
current locale produce no selection event. The existing pending-target guard
and failure handling apply to all entry methods.

This is an additive field. Existing locale-share reports keep their event
counts and payload keys. Earlier events lack entry-method attribution and are
excluded from the new post-rollout comparison. The login selector and explicit
account-menu openings omit the field.
