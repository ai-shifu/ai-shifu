---
title: Lesson Memory Context
status: implemented
owner_surface: backend
last_reviewed: 2026-12-19
canonical: true
---

# Lesson Memory Context

AI-Shifu's MarkdownFlow 2.0 host bounds the JSON payload of its initial `<memory>`
section to 32768 characters, including JSON escaping and indentation. Session and
user scopes share this allowance after merging, with session values winning.
Canonical/profile values and learner-requested course notes share the same final
projection. The initial memory section excludes prior answers to questions
that this lesson will ask again.

The host considers reserved account keys first and preserves input order
within each group. Double braces in lesson prose or a teaching brief give
no priority to any answer. The host skips oversized entries so smaller
values later in the list may still fit. It includes only complete values.
When values are omitted, a notice tells the model to treat missing information
as unknown and avoid assuming that the learner deleted it.

The [script and teaching brief](../references/markdownflow-literal-prompts.md)
retain their authored text. Describe how to use an earlier answer in ordinary
language. The model can request missing details through
[recall](../references/markdownflow-memory-recall.md) when available.
The section limit leaves named interaction answers, tool results, profile rows
and session memory intact. The complete request, including teaching material
and conversation history, has a [separate input budget](../references/markdownflow-input-budget.md).

Resuming a legacy session projects only the engine-owned initial memory section
in a request-local copy. JSON decoding identifies its boundary even if a value
contains `</memory>`. Saved historical messages remain intact; only new run
messages are appended after success. Failed requests retain history and deferred
answer evidence for retry. Later learner messages resembling tagged sections and
tool results are not rewritten. The nickname refresher shares the structural parser,
retains omission notices and updates only the memory JSON. Saved script text,
including previously expanded text, stays intact. Literal tags in values are
never treated as projection metadata. Unrecognized historical formats stay intact.

The portable engine defaults to no projection limit. The single AI-Shifu factory
enables the limit for both learner and teacher-preview requests. There is no new
configuration, dependency, migration, cross-course sharing or persistence policy.
The supplementary database-reader budget from
[learner memory admission](learner-memory-admission.md) remains an independent
earlier filter; the final section limit also covers canonical and session values.
