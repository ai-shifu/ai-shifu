---
title: Course Prompts
status: implemented
owner_surface: shared
last_reviewed: 2026-12-19
canonical: true
---

# Course Prompts

The course prompt is the only author-configurable course instruction.
Chapter and lesson prompts are retired, including nonempty historical
values. A lesson no longer overrides its course or inherits instructions from
an ancestor chapter. An empty course prompt resolves to no authored teaching
instruction. Engine rules and lesson script content retain their separate roles.

Teaching and follow-up requests use the appropriate draft or published course
version. Existing publication pinning, course boundaries, permissions, and
outline availability checks remain authoritative. Removing outline instruction
inheritance must not remove these checks.

New Agent sessions use the current course prompt. Resuming a saved session
updates its instruction bundle but preserves the existing initial model message,
learner input, and conversation. Changing or clearing only the course prompt
therefore requires a new or reset session to update that initial message.
Debug's explicit script-edit rebuild retains its existing behavior.

The schema migration preserves saved sessions without resetting them or
rewriting their messages. Historical chapter or lesson instructions can remain
in the initial message until a learner starts a new session or resets the lesson.
Matching text or XML-like tags cannot reliably distinguish those instructions
from a learner's own input.

Chapter and lesson settings expose title, permission, and visibility controls
as appropriate to the outline type. Their APIs and DTOs omit `system_prompt`.
Legacy clients may send it, including through bulk creation, but the server
ignores it. Loading old nonempty values does not expose an editor or trigger
an automatic settings save.

Publication, draft revision comparison, copying, and backup export do not
read or copy outline `llm_system_prompt`. Backup import ignores that legacy
outline field. Course-level prompts still round-trip through backups. Operator
details show only the course prompt, and cost estimates count only that prompt.
The detail response has no prompt-source discriminator: there is only one source.

Outline `ask_llm_system_prompt` stores generated follow-up context, including
summaries of past and upcoming lessons. Publication, backups and the learning
runtime retain this context and the `ask_enabled_status` flag. The course
still supplies the models, temperatures and teaching and follow-up prompts.

Settings analytics and the retirement of prompt-edit reporting are defined in
[Web Umami Contract Remediation](web-umami-contract-remediation.md#chapter-and-lesson-settings-save-outcomes-2026-11-04).

## Schema upgrade and rollback

Alembic revision `fde432bceab4` removed outline model and temperature settings.
Outline `llm_system_prompt` retirement rolls out in two mixed-version-safe
instant stages on MySQL 8.0:

1. Revision `7b3c9e1a4f28` adds `DEFAULT ('')` on `llm_system_prompt` using
   `ALGORITHM=INSTANT` and removes the ORM mappings from `DraftOutlineItem` and
   `PublishedOutlineItem`. Older processes keep reading and writing the column
   while newer processes omit it safely even under `STRICT_TRANS_TABLES`.
2. Revision `cd0e94cc68b1` drops `llm_system_prompt` from all versions in
   `shifu_draft_outline_items` and `shifu_published_outline_items` using
   `ALGORITHM=INSTANT` once every deployment sharing the database runs Stage 1
   or later.

If MySQL commits only the first table change, rerun the migration to finish
the second. On MySQL 8.0.29+ with instant DDL enabled, `DROP COLUMN` and
downgrade `ADD COLUMN` use `ALGORITHM=INSTANT`; older MySQL 8.0 servers
(< 8.0.29) and builds with `innodb_instant_ddl_enabled=OFF` fall back to an
online `ALGORITHM=INPLACE, LOCK=NONE` rebuild. Downgrade restores empty columns
with the Stage 1 expression default in two statements; if interrupted between
them, pause outline writes and rerun `downgrade` immediately to reinstall the
default. Recovering previous values requires a database backup.
