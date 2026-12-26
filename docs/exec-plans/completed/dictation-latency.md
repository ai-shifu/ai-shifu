# Reduce the wait for a dictated answer or question

## Purpose / Big Picture

Reduce the time from Stop or Send to usable text by 90% outside the transcription
provider. Preserve the [course dictation contract](course-dictation.md)
for the learner, teacher and operator.

These measurements compare the original dictation PR at `3e728af28` with
three changes together. The upload change works independently of the
lesson access and provider preparation changes. The provider change includes
the API benchmark used below. The combined timings include all three.

## Progress

- [x] 2026-12-24 10:02 UTC. Located upstream PR #3561 at 3e728af28.
- [x] 2026-12-24 10:06 UTC. Verified 108 ordinary API tests before editing.
- [x] 2026-12-24 10:20 UTC. Traced the browser, API and provider request preparation.
- [x] 2026-12-24 10:22 UTC. Verified 72 API calls with local Redis and both adapters.
- [x] 2026-12-24 10:41 UTC. Confirmed that lossy speech compression is acceptable when it substantially shortens uploads.
- [x] 2026-12-24 10:51 UTC. Compared three Opus rates with public speech fixtures.
- [x] 2026-12-24 11:03 UTC. Checked the lesson changes against the learn suite.
- [x] 2026-12-24 11:07 UTC. Exercised PCM and compressed uploads through both gateway configurations.
- [x] 2026-12-24 12:43 UTC. Compared Stop and Send for both adapters and both inputs at 1 Mbps.
- [x] 2026-12-24 12:48 UTC. Verified the chosen profile with 85 native encoder cases and 30 simulated faults.
- [x] 2026-12-24 12:54 UTC. Passed 38 production Web browser tests and all 24 repository checks.
- [x] 2026-12-24 13:09 UTC. Repeated the ten-second measurement on unrestricted loopback.
- [x] 2026-12-24 13:21 UTC. Verified 2,016 PCM API requests across seven process pairs.
- [x] 2026-12-24 13:58 UTC. Compared faster links, shorter recordings and the PCM-only path.
- [x] 2026-12-24 14:19 UTC. Repeated the primary comparison after selecting the bitrate.
- [x] 2026-12-24 14:48 UTC. Checked 60-second recordings at normal capture speed.

## Surprises & Discoveries

The fork also contains earlier single-provider and operator-selected designs.
The upstream course-level PR supersedes them. HTTP client construction alone
takes tens of milliseconds on a host with environment proxies. The first
OpenAI invocation also imports SDK resources. The first request can exceed a
short test deadline before reaching the network. DashScope passes several
megabytes of Base64 through the generic JSON string encoder at maximum length.

Ten seconds of PCM is 320,000 bytes before multipart framing. At 1 Mbps that
alone takes 2.56 seconds. Removing server overhead cannot reach the target
on that link. The browser already produces 640 samples per complete frame,
which fits one 40 ms Opus packet. The reference encoder introduces 104 samples
of delay at 16 kHz. It can emit an extra packet during the final flush.

## Decision Log

Keep the recording on the device until Stop, Send or the recording limit.
Preserve the sample count, including the partial final frame. Retain the
original PCM until the browser has a complete and compatible encoding.
A stale page still needs fresh authorization,
a current course binding and atomic quota admission for every recording.
Use a simulated HTTP transport so no recording or credential goes to a vendor.

Use the course response to negotiate compression with the API. A missing
capability or an unavailable encoder selects PCM without another request.
Use 10 kbit/s constant-rate Opus for recordings of at least one second.
At 1 Mbps the first integrated comparison reached 8.97× at 16 kbit/s and
9.39× at 12 kbit/s. The smaller rate saved another 61 ms against 16 kbit/s
in a second comparison. Mean short-time objective intelligibility on seven
public speech clips fell from 0.971 at 16 kbit/s to 0.923 at 10 kbit/s.
A local recognizer produced different words from its PCM result on four
of five English inputs at 10 kbit/s. Vendor accuracy is unknown.

Reuse verified TLS contexts exclusively across requests. Keep request
credentials, cookies, connections and event loops private. Load optional
SDK resources when configured, which adds startup time to enabled workers.
Within the authenticated upload, keep the checks on current publication
and the retained teaching attempt. Skip reading the same rows twice.
For a reissued answer, only match pending controls. Leave the shared Redis
connection policy alone because pooling also affects Live Ask and saved
less than one millisecond on quota admission.

## Outcomes & Retrospective

The target held for a ten-second recording with a 1 Mbps upload in Chromium.
The median fell from 2,747.30 ms to 255.65 ms (10.75×, 90.69% less). The
95th percentile fell from 2,977.6 ms to 315.6 ms. On unrestricted loopback
the median fell from 190.0 ms to 148.85 ms (1.28×). Removing about 308 kB
from an upload saves much more time when bandwidth is limited. A fresh
24-pair confirmation at 1 Mbps after selecting the bitrate improved from
2,736.70 to 253.45 ms (10.80×). In both 1 Mbps trials 75% of individual pairs
reached 10×. The OpenAI follow-up subgroup reached 9.34× in the repeat.

The primary and loopback comparisons each used 40 matched pairs across OpenAI
and DashScope, answers and follow-ups. Half used Stop and half used Send.
The timer ran from click to the React commit of editable text or text
ready for submission. The fixture used the production hook, worklet and
request code in a small editor, an authenticated Flask route, SQLite and Redis.
The HTTP transport consumed the complete provider request and returned
fixed text immediately. Speaking,
microphone startup, vendor network and recognition time, and the subsequent
lesson submission are outside the measurement. The usage write proceeds
independently. Each test checked the usage record after timing.

For ten seconds of speech the median improved by 5.11× at 3 Mbps and 2.56×
at 10 Mbps. With the encoder disabled on a 1 Mbps link, both builds still
took about 2.75 seconds. At 1 Mbps, a half-second PCM recording improved
by 1.30× and a two-second recording with compression improved by 4.53×.
These controls used six matched pairs per input and adapter.

At 60 seconds and 1 Mbps, an OpenAI answer improved by 16.62×
and a DashScope follow-up by 17.64× over their respective baselines.
Each used six matched pairs. These two cases do not isolate differences
between adapters. Separately, 120-second checks covered the native codec,
gateway, exact capture limit and PCM API.

With identical PCM audio through the Flask test client, median
warm latency improved by 1.83× to 3.93× across 12 cases. At ten seconds it
fell from 76–80 ms to 32–42 ms. For the first OpenAI request the median fell
from 1,660 to 132 ms. Preparing the configured SDK raised the median binding
time from 0.19 to 1,634 ms in this test. Allow time for worker startup.

## Context and Orientation

The shared Web hook in `src/web/src/components/follow-up-dictation` owns the draft
and a list of PCM frames. The authenticated Flask route in
`src/api/flaskr/service/learn/dictation_routes.py` checks one completed multipart
upload. The service validates it and hands a WAV to one bound adapter under
`src/api/flaskr/api/dictation`. An independent write records reported usage.

## Plan of Work

Use Pstack's hillclimb playbook. Profile the browser, authorization, audio
handling and HTTP setup independently. Compare the complete path after each
change. Prefer removing repeated work to adding request state or caches.

## Concrete Steps

1. With the provider change applied, run
   `python -m pytest -q -s tests/service/learn/benchmark_dictation.py` from `src/api`.
   Use `SHIFU48_TEST_REDIS_URL` for a disposable Redis. The fixture checks
   the exact outbound WAV, resulting text and independent usage record.
2. Measure short, ordinary and maximum uploads for both providers and inputs.
3. Run focused tests and alternate the original and candidate on the same host.
4. Run Redis, gateway, Web and repository checks and review the complete diff.

## Validation and Acceptance

Aim for a tenfold reduction in median wait for a ten-second recording at
1 Mbps. Report tail latency and both shorter and longer cases. Keep a separate measurement of
the authenticated API and a browser check so that component measurements
cannot be mistaken for end-to-end results. Require at least five paired runs,
no lost samples, one dispatch, one usage record and unchanged denial paths.

## Idempotence and Recovery

Use disposable local fixtures with synthetic samples or public speech.
Do not reuse live learner data or retry an upload. Update every API worker
before the Web build. For rollback, remove the Web change first and allow
existing pages to refresh. There is no data or settings migration.

## Interfaces and Dependencies

Keep the public text envelope, 250 ms to 120 s sample limits, 30 s execution
deadline, 45 s browser timeout, per-course model and shared Redis quotas.

An enabled course can advertise `dictation_opus`. A compatible browser
uploads a single `audio/x-shifu-opus` file. Its first four bytes are the
original unsigned little-endian sample count, followed by 50-byte mono Opus
packets. The decoder expects exactly `ceil((samples + 104) / 640)` packets,
checks that each one produces 640 samples and removes priming and padding.
Both formats go through the same WAV, permission, quota and dispatch path.
The optional native decoder uses the system libopus via opuslib-next.
