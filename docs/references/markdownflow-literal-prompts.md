---
title: MarkdownFlow Literal Prompts
status: implemented
owner_surface: learner
last_reviewed: 2026-12-19
canonical: true
---

# MarkdownFlow Literal Prompts

Native MarkdownFlow 2.0 sends the original script, teaching brief and extra
documents when starting a session. The request carries system instructions,
memory, tools and learner input separately.

Authors use double braces only to define a question at the start of an
interaction. In lesson prose, describe the desired use of an answer in
natural language. For example, “Explain the concept using an example from
the industry the learner described earlier.” The model uses the learner's
answer from the conversation or available memory and can request a missing
answer through [recall](markdownflow-memory-recall.md).

The [memory projection](../product-specs/lesson-memory-context.md) gives
priority to reserved account fields. Double braces in the script body or
brief cannot promote an answer into the memory block. The memory budget,
collection exclusions, read/write permissions and recall limits stay
unchanged. A dynamic Profile option still uses its resolved machine value.

Only new sessions assemble an initial prompt. Existing sessions keep saved
prompts, pending controls, accepted answers and conversation and tool history.
Nickname changes and memory deletions refresh the initial memory block and
preserve the entire saved script, brief and extra documents. The same rule
applies to historical prompts that already contain expanded text.
