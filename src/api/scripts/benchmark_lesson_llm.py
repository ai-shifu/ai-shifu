"""Measure provider-free LLM latency on the bundled lessons.

Run from src/api with python -m scripts.benchmark_lesson_llm. Each observation
includes model setup, incoming stream processing and gateway finalization.
The teaching and memory follow-up cases also run the Pydantic AI model and
the synchronous bridge. The follow-up checks declarations in the retained
script. Plain and tools isolate chat_llm with and without tool-delta forwarding.

Use --boundary http to include real LiteLLM provider adapters. The default
replays its normalized objects to isolate AI-Shifu. Both use local sinks in
place of external tracing and metering. No route, DB, network or model time.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import math
import os
import socket
import statistics
import sys
from argparse import ArgumentParser
from contextlib import redirect_stdout
from pathlib import Path
from time import monotonic, perf_counter_ns, process_time_ns, sleep
from typing import TYPE_CHECKING, Self
from unittest.mock import patch

import aiohttp
import httpcore
from flask import Flask

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Iterator

MODEL = "openai/gpt-4o"
_PROVIDERS = {
    "openai": (MODEL, "/responses"),
    "dashscope": ("dashscope/qwen-max", "/chat/completions"),
    "deepseek": ("deepseek/deepseek-chat", "/chat/completions"),
    "groq": ("groq/llama-3.3-70b-versatile", "/chat/completions"),
    "mistral": ("mistral/mistral-large-latest", "/chat/completions"),
    "openrouter": ("openrouter/openai/gpt-4o", "/chat/completions"),
    "anthropic": ("anthropic/claude-sonnet-4-5", "/messages"),
    "gemini": ("gemini/gemini-2.5-flash", ":streamGenerateContent"),
    "ollama_chat": ("ollama_chat/llama3.1", "/api/chat"),
    "ollama": ("ollama/llama3.1", "/api/generate"),
}
QUESTION = "Can you explain the next step?"
MESSAGES = [
    {"role": "system", "content": "Explain the lesson."},
    {"role": "user", "content": QUESTION},
]


class _Span:
    trace_id = "offline"
    id = "offline"

    def generation(self, **_kwargs: object) -> _Span:
        return self

    def end(self, **_kwargs: object) -> None:
        pass


def _sse(parts: list[str]) -> bytes:
    """Return an immediate Responses stream with explicit provider token counts."""
    events = [
        {
            "type": "response.output_text.delta",
            "sequence_number": i,
            "item_id": "msg-1",
            "output_index": 0,
            "content_index": 0,
            "delta": text,
            "logprobs": [],
        }
        for i, text in enumerate(parts)
    ]
    events.append(
        {
            "type": "response.completed",
            "sequence_number": len(parts),
            "response": {
                "id": "resp-1",
                "object": "response",
                "created_at": 1,
                "status": "completed",
                "model": "gpt-4o",
                "output": [
                    {
                        "id": "msg-1",
                        "type": "message",
                        "role": "assistant",
                        "status": "completed",
                        "content": [
                            {
                                "type": "output_text",
                                "text": "".join(parts),
                                "annotations": [],
                            }
                        ],
                    }
                ],
                "usage": {
                    "input_tokens": 100,
                    "input_tokens_details": {"cached_tokens": 0},
                    "output_tokens": len(parts),
                    "output_tokens_details": {"reasoning_tokens": 0},
                    "total_tokens": 100 + len(parts),
                },
                "parallel_tool_calls": False,
                "tools": [],
                "tool_choice": "auto",
            },
        }
    )
    return "".join(
        f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in events
    ).encode()


def _chat_events(model: str, parts: list[str]) -> Iterator[dict]:
    base = {
        "model": model,
        "id": "chatcmpl-offline",
        "object": "chat.completion.chunk",
        "created": 1,
    }
    for text in parts:
        yield {
            **base,
            "choices": [
                {"index": 0, "delta": {"content": text}, "finish_reason": None}
            ],
        }
    yield {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}
    yield {
        **base,
        "choices": [],
        "usage": {
            "prompt_tokens": 100,
            "completion_tokens": len(parts),
            "total_tokens": 100 + len(parts),
        },
    }


def _message_events(model: str, parts: list[str]) -> Iterator[dict]:
    yield {
        "type": "message_start",
        "message": {
            "id": "msg-1",
            "type": "message",
            "model": model,
            "role": "assistant",
            "content": [],
            "usage": {"input_tokens": 100, "output_tokens": 1},
        },
    }
    yield {
        "type": "content_block_start",
        "index": 0,
        "content_block": {"type": "text", "text": ""},
    }
    for text in parts:
        yield {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "text_delta", "text": text},
        }
    yield {"type": "content_block_stop", "index": 0}
    yield {
        "type": "message_delta",
        "delta": {"stop_reason": "end_turn", "stop_sequence": None},
        "usage": {"output_tokens": len(parts)},
    }
    yield {"type": "message_stop"}


def _candidate_events(model: str, parts: list[str]) -> Iterator[dict]:
    for i, text in enumerate(parts, start=1):
        candidate = {
            "index": 0,
            "content": {"role": "model", "parts": [{"text": text}]},
        }
        if i == len(parts):
            candidate["finishReason"] = "STOP"
        yield {
            "candidates": [candidate],
            "responseId": "reply-1",
            "modelVersion": model,
            "usageMetadata": {
                "promptTokenCount": 100,
                "candidatesTokenCount": i,
                "totalTokenCount": 100 + i,
            },
        }


def _json_lines(model: str, parts: list[str], *, chat: bool) -> bytes:
    """Emit per-record timestamps and the final token counts."""
    records = []
    for i, text in enumerate([*parts, ""]):
        done = i == len(parts)
        record = {
            "model": model,
            "created_at": f"2026-01-01T00:{i // 6000 % 60:02}:{i // 100 % 60:02}.{i % 100:02}Z",
            "done": done,
        }
        if chat:
            record["message"] = {"role": "assistant", "content": text}
        else:
            record["response"] = text
        if done:
            record.update(done_reason="stop", eval_count=i, prompt_eval_count=100)
        records.append(json.dumps(record) + "\n")
    return "".join(records).encode()


def _event_stream(provider: str, parts: list[str]) -> bytes:
    """Build the entire synthetic provider reply outside the timed section."""
    model, endpoint = _PROVIDERS[provider]
    local_id = model.partition("/")[2]
    if endpoint == "/responses":
        return _sse(parts)
    if endpoint in ("/api/chat", "/api/generate"):
        return _json_lines(local_id, parts, chat=endpoint == "/api/chat")
    if endpoint == "/messages":
        return "".join(
            f"event: {event['type']}\ndata: {json.dumps(event)}\n\n"
            for event in _message_events(local_id, parts)
        ).encode()
    if endpoint == "/chat/completions":
        events = _chat_events(local_id, parts)
        end = "data: [DONE]\n\n"
    else:
        events = _candidate_events(local_id, parts)
        end = ""
    return (
        "".join(f"data: {json.dumps(event)}\n\n" for event in events) + end
    ).encode()


class _Packets:
    """Supply offline bytes below HTTPX for both httpcore and aiohttp."""

    status = 200
    connection = None

    def __init__(self, packets: list[bytes], media: str) -> None:
        self._packets = packets
        self.headers = {"content-type": media}
        self.closed = False

    @property
    def content(self) -> _Packets:
        return self

    def __iter__(self) -> Iterator[bytes]:
        yield from self._packets

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for part in self._packets:
            yield part

    async def iter_chunked(self, size: int) -> AsyncIterator[bytes]:
        for part in self._packets:
            for i in range(0, len(part), size):
                yield part[i : i + size]

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        self.close()

    def close(self) -> None:
        self.closed = True

    async def aclose(self) -> None:
        self.close()


def _stream(
    kind: str,
    app: Flask,
    script: str,
    options: dict[str, bool],
    memory: dict[str, str] | None = None,
    *,
    model_id: str | None = None,
) -> Iterator[str]:
    from flaskr.api.llm import chat_llm
    from flaskr.api.markdownflow import (
        ContentDelta,
        Engine,
        ErrorEvent,
        GatewayModel,
        TurnDone,
        collected_names,
        iter_turn,
    )
    from flaskr.service.learn.agent.memory_admission import make_request_check
    from flaskr.service.learn.ask.memory_writer import (
        AskMemoryPatch,
        AskMemoryRun,
    )

    def model(name: str) -> GatewayModel:
        return GatewayModel(
            app,
            model_id or MODEL,
            user_id="learner",
            span=_Span(),
            generation_name=name,
            **(options if name in ("teaching", "user_follow_ask") else {}),
        )

    if kind == "teaching":
        engine = Engine(
            model("teaching"),
            memory_admission=True,
            memory_recall=True,
            memory_context_limit=32768,
            recall_history_compaction=False,
            exercise_statistics=True,
            feedback_contract=True,
            stream_answer_feedback=True,
            pauses_from_notation=True,
            memory_request_check=make_request_check(model("memory_check")),
        )

        async def events() -> AsyncIterator[object]:
            session = await engine.new_session(script, memory=memory)
            async for event in engine.run_turn(session):
                yield event

        complete = False
        failure = None
        for event in iter_turn(events):
            if isinstance(event, ErrorEvent):
                failure = event.message
                break
            if isinstance(event, TurnDone):
                complete = True
            if isinstance(event, ContentDelta) and event.text:
                yield event.text
        if failure or not complete:
            message = failure or "Teaching stream ended without TurnDone"
            raise RuntimeError(message)
    elif kind == "follow-up":
        run = AskMemoryRun(
            model("user_follow_ask"),
            patch=AskMemoryPatch(),
            current_input=QUESTION,
            declared_keys=collected_names(script),
            snapshot=memory or {},
            deleted_keys=frozenset(),
            generations={},
            reserved_keys=frozenset(),
            request_check=make_request_check(model("follow_up_memory_admission")),
        )
        for chunk in run.stream(MESSAGES):
            yield chunk.result
    else:
        for chunk in chat_llm(
            app,
            "learner",
            _Span(),
            model_id or MODEL,
            MESSAGES,
            emit_tool_calls=kind == "tools",
            **(options if kind == "plain" else {}),
        ):
            if chunk.result:
                yield chunk.result


def _settle() -> None:
    """Keep pending SDK work out of the next observation in this offline process."""
    from litellm.litellm_core_utils.thread_pool_executor import executor

    # When benchmarking an earlier revision, there may be no lesson worker.
    module = sys.modules.get("flaskr.api.llm.async_stream")
    loop = getattr(getattr(module, "_worker", None), "_loop", None)

    async def wait_for_callbacks() -> None:
        # This event loop serves only one synthetic request at a time.
        while tasks := asyncio.all_tasks() - {asyncio.current_task()}:
            await asyncio.wait(tasks)

    if loop is not None and loop.is_running():
        asyncio.run_coroutine_threadsafe(wait_for_callbacks(), loop).result(timeout=10)

    # The pinned SDK counts queued and running callbacks with a semaphore.
    # Observe it without submitting extra work or shutting down its pool.
    deadline = monotonic() + 10
    while executor._pending_slots._value < executor._max_pending_tasks:
        if monotonic() > deadline:
            message = "LiteLLM logging tasks did not finish between samples"
            raise TimeoutError(message)
        sleep(0.0005)


def _measure() -> None:
    from flaskr.api import llm
    from litellm.types.utils import ModelResponseStream, Usage

    # The same harness also runs on revisions before the async SDK option.
    params = inspect.signature(llm.chat_llm).parameters
    options = {"lesson_stream": True} if "lesson_stream" in params else {}

    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--iterations", type=int, default=50)
    parser.add_argument("--chunks", type=int, default=128)
    parser.add_argument("--boundary", choices=("frames", "http"), default="frames")
    parser.add_argument(
        "--provider", nargs="+", choices=(*_PROVIDERS, "all"), default=["openai"]
    )
    parser.add_argument(
        "--delivery",
        choices=("buffered", "separate", "fragmented"),
        default="buffered",
        help="Offer the HTTP reply in one body, one read per event, or 47-byte reads.",
    )
    parser.add_argument("--lesson", choices=("en", "cn", "short"), default="en")
    parser.add_argument(
        "--memory-entries",
        type=int,
        default=0,
        help="Seed teaching and follow-up with this many synthetic learner facts.",
    )
    parser.add_argument(
        "--unique-script",
        action="store_true",
        help="Use a new document revision per turn to measure cold author syntax.",
    )
    parser.add_argument(
        "--samples",
        action="store_true",
        help="Include all observed first and total durations in the JSON output.",
    )
    parser.add_argument(
        "--settle",
        action="store_true",
        help="Wait for SDK callbacks after each call and also report settled wall time and process CPU time.",
    )
    parser.add_argument(
        "--cases",
        nargs="+",
        choices=("teaching", "follow-up", "plain", "tools"),
        default=["teaching", "follow-up", "plain", "tools"],
    )
    args = parser.parse_args()
    if min(args.iterations, args.chunks) < 1:
        parser.error("iterations and chunks must be positive")
    if args.memory_entries < 0:
        parser.error("memory entries must be nonnegative")
    if args.boundary != "http" and args.delivery != "buffered":
        parser.error("--delivery requires --boundary http")
    if "all" in args.provider:
        args.provider = list(_PROVIDERS)
    if "gemini" in args.provider:
        # Enable the offline route after import-time model discovery.
        os.environ["GEMINI_API_KEY"] = "offline"
    memory = {
        f"fact-{i}": f"Learner's synthetic example {i} for this lesson."
        for i in range(args.memory_entries)
    }
    if args.lesson == "short":
        script = "Explain how to solve a linear equation."
    else:
        path = (
            Path(__file__).resolve().parents[1]
            / "demo_shifus"
            / f"{args.lesson}_demo.json"
        )
        script = json.loads(path.read_text(encoding="utf-8"))["outline_items"][
            2 if args.lesson == "en" else 7
        ]["content"]
    parts = [f" item{i}" for i in range(args.chunks)]
    expected = "".join(parts)
    frames = [
        ModelResponseStream(
            id="offline",
            choices=[{"index": 0, "delta": {"content": part}, "finish_reason": None}],
        )
        for part in parts
    ]
    frames.extend(
        [
            ModelResponseStream(
                id="offline",
                choices=[{"index": 0, "delta": {}, "finish_reason": "stop"}],
            ),
            ModelResponseStream(
                id="offline",
                choices=[],
                usage=Usage(
                    prompt_tokens=100,
                    completion_tokens=len(parts),
                    total_tokens=100 + len(parts),
                ),
            ),
        ]
    )
    app = Flask(__name__)
    recorded = []
    calls = []

    def reply(method: str, url: str) -> _Packets:
        path = url.partition("?")[0]
        if method == "POST" and ndjson and path.endswith("/api/show"):
            # The SDK can ask a local model for capabilities before a call.
            return _Packets(
                [b'{"template":"tools","model_info":{"context_length":32768}}'],
                "application/json",
            )
        if method != "POST" or not path.endswith(endpoint):
            message = "Unexpected HTTP request in offline benchmark"
            raise RuntimeError(message)
        body = _Packets(
            packets, "application/x-ndjson" if ndjson else "text/event-stream"
        )
        calls.append(body)
        return body

    def respond(_pool: object, request: httpcore.Request) -> httpcore.Response:
        body = reply(request.method.decode(), request.url.target.decode())
        return httpcore.Response(body.status, headers=body.headers, content=body)

    async def respond_async(
        pool: object, request: httpcore.Request
    ) -> httpcore.Response:
        return respond(pool, request)

    async def respond_aiohttp(
        _session: aiohttp.ClientSession, method: str, url: object, **_kwargs: object
    ) -> _Packets:
        return reply(method, str(url))

    async def async_completion(**_kwargs: object) -> AsyncIterator[ModelResponseStream]:
        async def replay() -> AsyncIterator[ModelResponseStream]:
            for frame in frames:
                yield frame

        return replay()

    def record(*_args: object, **kwargs: object) -> None:
        recorded.append(
            (kwargs["input"], kwargs["output"], kwargs["total"], kwargs["status"])
        )

    def sample(kind: str, index: int) -> tuple[float, ...]:
        recorded.clear()
        calls.clear()
        source = (
            f"{script}\n{kind} revision {index:07d}" if args.unique_script else script
        )
        cpu = process_time_ns() if args.settle else 0
        start = perf_counter_ns()
        chunks = _stream(kind, app, source, options, memory, model_id=model_id)
        first = next(chunks)
        visible = perf_counter_ns()
        output = first + "".join(chunks)
        end = perf_counter_ns()
        timing = ((visible - start) / 1e6, (end - start) / 1e6)
        if args.settle:
            _settle()
            timing += (
                (perf_counter_ns() - start) / 1e6,
                (process_time_ns() - cpu) / 1e6,
            )
        if (
            not first
            or output.strip() != expected.strip()
            or recorded != [(100, len(parts), 100 + len(parts), 0)]
            or len(calls) != int(args.boundary == "http")
        ):
            message = f"Unexpected {kind} output or usage: {len(output)} characters, counts {recorded}"
            raise RuntimeError(message)
        return timing

    completion = (
        llm.litellm.completion if args.boundary == "http" else lambda **_: iter(frames)
    )
    # Some SDKs print diagnostics to stdout. Keep the results machine-readable.
    output_file = sys.stdout
    with (
        redirect_stdout(sys.stderr),
        patch.object(httpcore.ConnectionPool, "handle_request", respond),
        patch.object(
            httpcore.AsyncConnectionPool, "handle_async_request", respond_async
        ),
        patch.object(aiohttp.ClientSession, "_request", respond_aiohttp),
        patch.object(
            llm.litellm,
            "acompletion",
            llm.litellm.acompletion if args.boundary == "http" else async_completion,
        ),
        patch.object(llm, "record_llm_usage", record),
        patch.object(llm.litellm, "completion", completion),
    ):
        for provider in args.provider:
            model_id, endpoint = _PROVIDERS[provider]
            ndjson = endpoint in ("/api/chat", "/api/generate")
            payload = _event_stream(provider, parts)
            packets = [payload]
            if args.delivery == "separate":
                separator = b"\n" if ndjson else b"\n\n"
                packets = [
                    part + separator for part in payload.split(separator) if part
                ]
            elif args.delivery == "fragmented":
                packets = [payload[i : i + 47] for i in range(0, len(payload), 47)]
            for kind in args.cases:
                for i in range(-3, 0):
                    sample(kind, i)
                samples = [sample(kind, i) for i in range(args.iterations)]
                row = {
                    "case": kind,
                    "boundary": args.boundary,
                    "model": model_id,
                    "delivery": args.delivery,
                    "lesson": args.lesson,
                    "unique_script": args.unique_script,
                    "memory_entries": args.memory_entries
                    if kind in ("teaching", "follow-up")
                    else 0,
                    "chunks": args.chunks,
                    "iterations": args.iterations,
                }
                labels = ["first", "total"]
                if args.settle:
                    labels.extend(("settled", "cpu"))
                for label, values in zip(
                    labels, zip(*samples, strict=True), strict=True
                ):
                    if args.samples:
                        row[f"{label}_samples_ms"] = [round(v, 6) for v in values]
                    row[f"{label}_p50_ms"] = round(statistics.median(values), 3)
                    row[f"{label}_p95_ms"] = round(
                        sorted(values)[math.ceil(0.95 * len(values)) - 1], 3
                    )
                print(json.dumps(row), file=output_file, flush=True)


if __name__ == "__main__":
    # Keep local development credentials and optional provider discovery out of this process.
    with (
        patch.object(
            socket.socket,
            "connect",
            side_effect=RuntimeError("Offline replay attempted a connection"),
        ),
        patch.dict(
            os.environ,
            {
                "OPENAI_API_KEY": "offline",
                "DASHSCOPE_API_KEY": "offline",
                "DEEPSEEK_API_KEY": "offline",
                "MISTRAL_API_KEY": "offline",
                "GROQ_API_KEY": "offline",
                "OPENROUTER_API_KEY": "offline",
                "ANTHROPIC_API_KEY": "offline",
                "GEMINI_API_KEY": "",
                "GOOGLE_API_KEY": "",
                "SKIP_LOAD_DOTENV": "1",
                "PYTHON_DOTENV_DISABLED": "1",
                "SKIP_APP_AUTOCREATE": "1",
                "LITELLM_LOCAL_MODEL_COST_MAP": "True",
                "LITELLM_OFFLINE_MODE": "true",
                "HF_HUB_OFFLINE": "1",
            },
        ),
    ):
        _measure()
