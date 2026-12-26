# Compare local LLM stream processing across providers

## Purpose / Big Picture

Test whether common changes can cut local time to complete teaching and
memory-enabled follow-up calls tenfold across multiple provider routes.
Measure plain follow-up separately.

## Progress

- [x] 2026-12-24 09:58 UTC Profiled the [first prototype](lesson-llm-latency.md) with Pstack.
- [x] 2026-12-24 12:35 UTC Extended replay to both newline-delimited JSON endpoints.
- [x] 2026-12-24 18:38 UTC Completed offline SDK and service comparisons.

## Surprises & Discoveries

The benefit depended on reply length and how many text events were ready
together. With 16 fragments, teaching improved 9.22× and memory follow-up
4.49× in the combined experiment. With 512, they improved 21.61× and 22.85×.

## Decision Log

Retain LiteLLM for provider selection and conversion. Compare application
changes on the stock SDK with the same application on a separately modified
SDK. Check tool calls, usage, errors and cancellation independently of timing.

## Outcomes & Retrospective

This historical experiment compared `5b5e0bbca` with a combined application
prototype and an optional SDK patch. The prototype included lesson setup,
bridge, follow-up and shared streaming changes. Each figure is the geometric
mean of 20 scenario medians, with 64 measured calls per scenario and build.

| Completion | Baseline | Prototype on LiteLLM 1.112.0 | Prototype with SDK patch |
| --- | ---: | ---: | ---: |
| Teaching | 524.27 ms | 37.10 ms (14.13×) | 35.69 ms (14.69×) |
| Follow-up with memory | 234.61 ms | 23.67 ms (9.91×) | 23.07 ms (10.17×) |
| Plain gateway | 103.13 ms | 18.76 ms (5.50×) | 17.98 ms (5.73×) |

The stock SDK result fell just short for memory follow-up. With the SDK
patch, 15 of 20 follow-up scenarios cleared 10× and the paired 95% bootstrap
interval for the aggregate was 9.99–10.38×. These results describe the
combined experiments only. Each independent runtime change needs its own
comparison on the current dependency set.

## Context and Orientation

The replay covers two bundled lessons and ten routes. It measures local
preparation, SDK processing and stream completion. It excludes model time,
network waits, service handlers, persistence and display.

## Plan of Work

Run identical input and response fixtures on the same CPU cores, alternating
the order of builds. Profile separately so sampling leaves timings unaffected.

## Concrete Steps

Use the [offline replay](../../../src/api/scripts/README.md#benchmark_lesson_llmpy)
from `src/api` with `--boundary http --provider all --chunks 128 --iterations 64
--cases teaching follow-up plain --samples`. Repeat with `--lesson en` and
`--lesson cn`. Keep delivery and SDK versions fixed within each comparison.

## Validation and Acceptance

Verify text, usage and one HTTP reply per call. Inspect both first text and
completion across routes and vary packet delivery to check sensitivity.
Synthetic immediate replies cannot predict production speedups.

## Idempotence and Recovery

Use fresh processes between builds. The replay needs no live provider,
database or persistent configuration.

## Interfaces and Dependencies

The standalone benchmark runs against the repository's LiteLLM 1.115.1
pin. It requires neither the experimental SDK patch nor other performance
changes. The SDK upgrade and subsequent service changes require a new
baseline for current revisions.
