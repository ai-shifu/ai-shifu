---
title: Operator Course Questions Page
status: implemented
owner_surface: frontend
last_reviewed: 2026-12-19
canonical: true
---

# Operator Course Questions Page

## Goal

Operators can open **Questions Asked** from a course detail page to inspect
learner questions, filter records and read the surrounding conversation.

## Route And Entry

### Frontend route

- `src/web/src/app/admin/operations/[shifu_bid]/asks/page.tsx`
- URL: `/admin/operations/[shifu_bid]/asks`

### Entry point

- keep the existing operator course detail page at
  `src/web/src/app/admin/operations/[shifu_bid]/page.tsx`
- make the `Questions Asked` metric card clickable
- clicking the card navigates to the question page for the current course

### Navigation behavior

- show a top-level return button
- return target: the current course detail page
- keep the page inside the existing operator course context instead of adding a
  new first-level admin menu item

## Scope

- first version covers the course-scoped question list only
- first version does **not** add a cross-course global question page
- first version does **not** add export, manual status workflow, or operator
  annotations
- first version uses a detail drawer instead of a dedicated detail page

## Product Decisions

### Naming

Use Ask in code and `/asks` in new links. The question page and both query
endpoints also accept `/follow-ups` with identical filters and access checks.
Preserve the [existing response fields](../references/ask-classroom-context.md#compatibility).

### Record granularity

- one table row = one student question record
- the list total should align with the course detail header `follow_up_count`
  metric

### Drawer pattern

- use a right-side drawer for question detail
- do not navigate to a separate page for a single record in the first version

## Page Structure

### 1. Top bar

- back button
  - label: return to course detail
  - target: `/admin/operations/[shifu_bid]`
- page title: `Learner Questions`
- secondary text under the title should keep the filtered-result scope hint
- first version does **not** require a separate subtitle that repeats course
  name and course BID in the header

### 2. Summary cards

Show four summary cards at the top of the page:

- `Questions Asked`
- `Users`
- `Lessons`
- `Last Question Asked`

The cards show whole-course totals and stay stable when filters change.
The filters narrow the table and its result count.

### 3. Filter area

First version filters:

- `keyword`
  - fuzzy match against:
    - `user_bid`
    - phone
    - email
    - nickname
- `chapter_keyword`
  - fuzzy match against chapter title or lesson title
- `source_status`
  - filter resolved or missing question sources
- `start_time`
  - question created-at lower bound
- `end_time`
  - question created-at upper bound
- `page`
- `page_size`

#### Account display rule

The list and drawer should display the preferred account field by environment:

- CN view: prefer phone
- COM view: prefer email
- fallback order:
  - preferred contact
  - alternate contact
  - `user_bid`

### 4. List area

Recommended columns:

- `Time Asked`
- `User`
  - primary line: preferred account field or `user_bid`
  - secondary line: nickname
- `Lesson`
  - primary line: lesson title
  - secondary line: chapter title
- `Question`
  - single-line truncation
  - tooltip on hover
  - clicking the cell can also open the detail drawer
- `Turn`
  - display as `Turn N`
- `Action`
  - `View Detail`

#### Empty states

- page empty: the course has no question records
- filter empty: no question records match the current filters

### 5. Detail drawer

The drawer should contain three sections:

#### Basic info

- user information
  - preferred account field
  - nickname
  - `user_bid`
- course and outline information
  - course name
  - chapter title
  - lesson title
- question created time
- question turn index

#### Current record

- current question content
- current system answer

#### Timeline

- render the multi-turn ask/answer timeline for the same course progress record
- order by time ascending
- include both student and teacher messages
- highlight the currently selected question turn

## Data Definitions

### Question record definition

To stay aligned with the existing course detail metric, one question record is
one row in `learn_generated_blocks` that satisfies:

- `shifu_bid = current course`
- `deleted = 0`
- `status = 1`
- `type = BLOCK_TYPE_MDASK_VALUE`
- `role = ROLE_STUDENT`

This is the same business definition currently used by the operator course
detail `follow_up_count` metric. Both views use the shared course reporting
query in `src/api/flaskr/service/learn/course_reporting.py`.

### Summary definitions

- `follow_up_count`
  - count of question rows under the course and current filter scope
- `user_count`
  - distinct `user_bid` count from the filtered question rows
- `lesson_count`
  - distinct lesson `outline_item_bid` count from the filtered question rows
- `latest_follow_up_at`
  - max question `created_at` under the filtered scope

### Turn index definition

- `turn_index` = the 1-based position of the current student question within
  the same `progress_record_bid`, ordered by creation time and then row ID

### Answer matching definition

The shared course-reporting helper searches forward until the next student
question. It takes the first answer block or a teacher content block at the
ask's position, skipping unrelated blocks between the question and answer.

## Backend API Contract

### 1. Question list

- `GET /api/shifu/admin/operations/courses/<shifu_bid>/asks`

#### Query params

- `page`
- `page_size`
- `keyword`
- `chapter_keyword`
- `source_status` (optional, `resolved` or `missing`)
- `start_time`
- `end_time`
- `include_summary` (defaults to true). The API computes the filtered
  summary when requested. The page requests it only with default filters
  to populate the whole-course cards.

#### Suggested response

```json
{
  "summary": {
    "follow_up_count": 120,
    "user_count": 35,
    "lesson_count": 18,
    "latest_follow_up_at": "2026-04-21T10:20:30Z"
  },
  "page": 1,
  "page_size": 20,
  "total": 120,
  "page_count": 6,
  "items": [
    {
      "generated_block_bid": "ask-block-1",
      "progress_record_bid": "progress-1",
      "user_bid": "user-1",
      "mobile": "13800001234",
      "email": "",
      "nickname": "user-1",
      "chapter_outline_item_bid": "chapter-1",
      "chapter_title": "Chapter 1",
      "lesson_outline_item_bid": "lesson-1",
      "lesson_title": "Lesson 1",
      "follow_up_content": "Why is this value calculated like this?",
      "turn_index": 3,
      "created_at": "2026-04-21T10:20:30Z"
    }
  ]
}
```

### 2. Question detail

- `GET /api/shifu/admin/operations/courses/<shifu_bid>/asks/<generated_block_bid>/detail`

#### Suggested response

```json
{
  "basic_info": {
    "generated_block_bid": "ask-block-1",
    "progress_record_bid": "progress-1",
    "user_bid": "user-1",
    "mobile": "13800001234",
    "email": "",
    "nickname": "user-1",
    "course_name": "Course A",
    "shifu_bid": "course-a",
    "chapter_title": "Chapter 1",
    "lesson_title": "Lesson 1",
    "created_at": "2026-04-21T10:20:30Z",
    "turn_index": 3
  },
  "current_record": {
    "follow_up_content": "Why is this value calculated like this?",
    "answer_content": "Because the current branch uses ...",
    "source_output_content": "Definition block: current branch formula",
    "source_output_type": "interaction",
    "source_position": 2,
    "source_element_bid": "element-1",
    "source_element_type": "rich_text"
  },
  "timeline": [
    {
      "role": "student",
      "content": "First question",
      "created_at": "2026-04-21T10:00:00Z",
      "is_current": false
    },
    {
      "role": "teacher",
      "content": "First answer",
      "created_at": "2026-04-21T10:00:03Z",
      "is_current": false
    }
  ]
}
```

## Backend Notes

- reuse the existing operator course resolution logic:
  - latest draft when present
  - otherwise published
- reuse the current outline tree resolution to map lesson IDs to:
  - chapter title
  - lesson title
  - chapter path data needed by the list and drawer
- keep the course detail metric and question list on the same counting rule
- prefer `LearnGeneratedBlock` as the primary source in v1 because it matches
  the existing course detail metric and makes pagination stable
- note that the backend already uses `LearnGeneratedElement` to resolve
  question sources such as anchor snapshots; any broader refinement beyond
  that existing resolution flow can remain out of scope for v1 unless the
  current data source proves insufficient during implementation

## Frontend Notes

- reuse the existing admin shared table capability layer:
  - `AdminTableShell`
  - `AdminPagination`
  - `AdminTooltipText`
  - `useAdminResizableColumns`
- keep the page visual language aligned with the current operator course detail
  page
- use the `module.operationsCourse` i18n namespace for the first version to
  keep strings co-located with course detail semantics
- make the question metric card clickable as a full-card affordance, not just
  a small inline button

## Summary and Source Resolution

The API summary uses the active filter scope when requested. The four page
cards use the summary from the unfiltered request. The detail drawer reads the
source snapshot where available and reuses the shared answer resolution. The API
serializes timestamps as UTC ISO-8601.

## Verification

`test_admin_course_detail.py` covers the filtered list, timeline, and answer
pairing across intervening blocks. The adjacent Web frontend question page suite
covers rendering and drawer behavior.

- add focused backend tests for:
  - list route basic response
  - user keyword filter
  - chapter keyword filter
  - time range filter
  - summary metric alignment
  - detail route answer pairing and timeline ordering
- add focused frontend tests for:
  - metric-card navigation from course detail page
  - question page rendering
  - filter interactions
  - drawer open behavior
- run the smallest relevant checks first:
  - targeted backend pytest modules
  - targeted frontend tests
  - touched-file pre-commit / lint / type-check coverage as needed
