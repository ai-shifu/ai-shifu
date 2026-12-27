# Measure teaching and text follow-up latency offline

## Purpose / Big Picture

Measure the time between starting a lesson model call, receiving its first
text and finishing the stream. The experiment targeted a tenfold reduction
in local processing time with provider latency excluded.

## Progress

- [x] 2026-12-24 05:43 UTC Profiled the original bridge, lesson setup and gateway.
- [x] 2026-12-24 06:56 UTC Captured native Linux Pstack profiles and compared tool requests.
- [x] 2026-12-24 08:14 UTC Completed four alternating rounds and paced replay checks.

## Surprises & Discoveries

The request thread was in a polling sleep in 304 of 326 original Pstack
samples. In the prototype it was waiting on an event in 316 of 328 samples.
Stack samples include idle time. We measured elapsed time in separate runs.

## Decision Log

Replay both decoded LiteLLM objects and synthetic HTTP replies. The first
isolates application work. The second also measures SDK conversion, which
accounted for much of the remaining cost.

## Outcomes & Retrospective

The first prototype combined bridge and lesson preparation changes with a
Responses-specific transport. The table compares it with `5b5e0bbca` on
LiteLLM 1.112.0. Each cell is the ratio of baseline to prototype median
time across 160 warm observations per version using 128 immediate HTTP
text fragments.

| Lesson and path | First text | Completion |
| --- | ---: | ---: |
| English teaching | 14.27× | 6.41× |
| Chinese teaching | 16.63× | 6.45× |
| English follow-up with memory | 3.89× | 3.53× |
| Chinese follow-up with memory | 4.96× | 3.76× |

Neither path reached the completion target. We dropped the specialized
transport and [evaluated a shared approach](lesson-shared-stream-cost.md).
The standalone benchmark includes neither prototype.

## Context and Orientation

The teaching engine and memory-enabled question runner both deliver text
to a synchronous consumer. The plain gateway case bypasses both agents.

## Plan of Work

Profile the baseline, compare the two replay boundaries, and verify output
and accounting before interpreting latency.

## Concrete Steps

Run the [offline replay](../../../src/api/scripts/README.md#benchmark_lesson_llmpy)
from `src/api` with `--cases teaching follow-up` at each boundary. Use the
same fixtures and dependencies on both revisions under test.

## Validation and Acceptance

Check text, usage and completion for each sample. Compare first text and
total time separately. Replay excludes real provider, storage and UI delay.

## Idempotence and Recovery

Fixtures and usage collectors are in memory. Restart the process to clear
warm state between comparisons.

## Interfaces and Dependencies

The benchmark uses MarkdownFlow, Pydantic AI and the application gateway.
The repository moved to LiteLLM 1.115.1 after these measurements. Collect
fresh baselines before evaluating current changes.
