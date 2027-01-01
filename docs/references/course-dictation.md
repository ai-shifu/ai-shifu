# Course dictation operations

Follow the [installation steps](../../INSTALL_MANUAL.md#course-dictation).
One model enables dictation across the site. Existing, new and imported courses
pick it up on the next load after the API restart. A written follow-up must
already be allowed. Editable lesson answers keep their own permissions even
when follow-ups are disabled. Preview uses the normal preview permissions.

A blank model leaves typing unchanged. The course response reports local
model availability. Displaying the microphone makes no network probes.
The upload checks access and the active input before reserving both limits
in Redis. If Redis cannot confirm admission, typing remains available and
no provider is called.

## Selecting a provider

Use one completed-recording HTTP transcription model. A chat-compatible
endpoint alone does not establish transcription support. Local checks do
not call the vendor or verify model access.

| Example model ID | Credential and endpoint |
| --- | --- |
| `dashscope/qwen-audio-4-asr` | `DASHSCOPE_API_KEY` and optional [`DASHSCOPE_API_BASE`](#dashscope) |
| `openai/gpt-transcribe` | `OPENAI_API_KEY` and optional shared `OPENAI_BASE_URL` supporting multipart WAV at `/audio/transcriptions` |
| `azure/<deployment>` | `AZURE_API_KEY`, `AZURE_API_BASE` and `AZURE_API_VERSION` |
| `gemini/gemini-3.5-transcribe` | `GEMINI_API_KEY` or `GOOGLE_API_KEY` |
| `groq/whisper-large-v3` | `GROQ_API_KEY` |
| `deepgram/nova-3` | `DEEPGRAM_API_KEY` |
| `mistral/voxtral-mini-latest` | `MISTRAL_API_KEY` |
| `elevenlabs/scribe_v1` | `ELEVENLABS_API_KEY` |

The [LiteLLM transcription](https://docs.litellm.ai/docs/audio_transcription)
adapter uses the installed version's provider routing, HTTP transformations
and SDK transport. It requires an HTTPS endpoint, API-key authentication
and a single request. Streaming, polling jobs, gRPC and cloud identity flows
are outside this contract. Test each deployment with its own credentials.

### Language hints

With automatic detection, Qwen Audio can return very short or unclear speech in
an unrelated language. DashScope requests therefore carry the learner's current
interface language in `language_hints`. Languages that DashScope does not list,
such as Urdu, keep automatic detection.

Prefer `qwen-audio-4-asr` over `qwen-audio-3.1-asr-flash`. In recorded English
tests with the hint, the older model still returned Irish for a clear sentence
and Chinese for "Hmm". The newer model returned no unrelated language. It is
billed by recording length, including silence.

The hint is a preference, not a filter. Learners can still use words or whole
sentences in another language, and the provider can still return the wrong one.
A learner who speaks a language other than the interface language gains nothing
from it. The hint does not detect silence or remove other voices in the room.

Other providers receive no hint. `openai/gpt-transcribe` returned no unrelated
language in the same tests, and most others can only be told a single language.

### DashScope

With only a Beijing `DASHSCOPE_API_KEY` and the model ID, dictation uses
`https://dashscope.aliyuncs.com`. To keep a workspace endpoint or select
another region, set `DASHSCOPE_API_BASE` to the corresponding
[Alibaba Cloud base URL](https://help.aliyun.com/zh/model-studio/base-url),
for example `https://<workspace-id>.cn-beijing.maas.aliyuncs.com/compatible-mode/v1`.
This setting also applies to text models. Use a key and model available in
that region.

Dictation accepts shared and workspace HTTPS endpoints on port 443
recognized by LiteLLM, including `/compatible-mode/v1`, `/apps/anthropic`
and `/api/v1` bases. It keeps the host and uses the native
[Qwen Audio speech path](https://help.aliyun.com/zh/model-studio/qwen-audio-asr-http-api).
Unsupported addresses, including third-party text proxies, make dictation
unavailable. Recordings never fall back to another host.

## Data and usage

Uploads use the standard authenticated `/api/` route. The API limits the
multipart body to 3,905,536 bytes and marks responses `no-store`. A proxy may
buffer a larger request before the API rejects it. No dedicated proxy route
is needed.

The browser normally confirms same-origin uploads even on mapped ports.
For a separate learner site, or if a proxy strips browser fetch metadata
and the public port, set `HOST_URL` to the exact learner origin including
any non-default port.

The browser records up to 120 seconds. The server sends a mono 16 kHz WAV.
The provider's retention terms apply. Stopping inserts editable text.
Only the ordinary submission action adds an answer or follow-up to history.
A change to the course switch does not cancel an in-flight provider call.

Each admitted attempt counts against both limits in the current UTC hour,
including silence or failure. The service allows 30 seconds and does not
retry. Check `bill_usage` for `usage_type = 1103` and `billable = 0`.
The configured provider and model identify the invocation. In
`extra.reported_usage`, null means unreported and zero means an explicit
zero. The usage write is best-effort and independent of the learner result.

For an optional paid smoke test, use a test learner on an isolated course
with written follow-ups and dictation enabled. Install `espeak-ng` and
`ffmpeg`, set `DICTATION_SMOKE_LEARNER_TOKEN`, and run from `src/api`.

```bash
python scripts/smoke_dictation.py --live --origin https://dictation-test.example.com \
  --course TEST_COURSE_ID --lesson TEST_LESSON_ID --anchor TEST_ELEMENT_ID
```

## Upgrading a prototype

Back up the database and stop older workers before upgrading. The upgrade
removes obsolete course flags and model fields. Old packages cannot select
a model or override the deployment. Clear `DICTATION_MODEL_ID` before upgrading
to keep dictation off until you are ready to enable it site-wide.
A downgrade recreates disabled flags. Recover previous choices from backup.
