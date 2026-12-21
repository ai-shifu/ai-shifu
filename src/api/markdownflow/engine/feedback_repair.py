"""Repair missing or rejected feedback without repeating delivered teaching."""

from __future__ import annotations

import json
from dataclasses import replace
from typing import TYPE_CHECKING

from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.exceptions import UnexpectedModelBehavior
from pydantic_ai.messages import (
    ModelRequest,
    ModelResponse,
    RetryPromptPart,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
)

from .direction import has_direction
from .tools import Deps, remember_target

if TYPE_CHECKING:
    from pydantic_ai import RunContext
    from pydantic_ai.models import ModelRequestContext


_TERMINAL_TOOLS = frozenset({"interact", "finish"})
# Each repair answers the rejection it is shown. A weaker model can fix one mistake and make a
# different one: replaying a CN production lesson (2026-11-29), DeepSeek Flash first omitted the
# question, then asked the author's hint as the question, and one repair was not enough. Two keep
# the extra latency bounded to one more request.
MAX_FEEDBACK_REPAIRS = 2


class FeedbackRepairError(UnexpectedModelBehavior):
    """An answer-feedback turn that its repairs could not complete.

    `reason` is a fixed slug with no learner or provider text, so a host can log it
    where it must not log the message.
    """

    def __init__(self, message: str, *, reason: str) -> None:
        """Carry the fixed reason beside the internal message."""
        super().__init__(message)
        self.reason = reason

    def __reduce__(self) -> tuple[object, tuple[str, str]]:
        """Rebuild with the reason; the base class would pass a body in its place."""
        return _rebuild_repair_error, (self.message, self.reason)


def _rebuild_repair_error(message: str, reason: str) -> FeedbackRepairError:
    return FeedbackRepairError(message, reason=reason)


def _remember_call_target(deps: Deps, call: ToolCallPart) -> tuple[str, str] | None:
    args = call.args_as_dict()
    key, scope = args.get("key"), args.get("scope", "session")
    if not isinstance(key, str) or scope not in ("session", "user"):
        return None
    return remember_target(deps, key, scope)


def _memory_repair_targets(
    deps: Deps,
    response: ModelResponse,
    retries: list[RetryPromptPart],
    returned: list[ToolReturnPart],
) -> dict[int, tuple[str, str]]:
    """Bind repair slots to failed memory calls by the original call ID."""
    writes = [
        part
        for part in response.parts
        if isinstance(part, ToolCallPart) and part.tool_name == "remember"
    ]
    targets = {part.tool_call_id: _remember_call_target(deps, part) for part in writes}
    completed = {
        target
        for part in returned
        if part.tool_name == "remember"
        for target in deps.feedback_remember_writes.get(part.tool_call_id, ())
    }
    repair_targets = {}
    for index, retry in enumerate(retries):
        if retry.tool_name != "remember":
            continue
        target = targets.get(retry.tool_call_id)
        if len(targets) != len(writes) or target is None or target in completed:
            message = (
                "Cannot safely identify a distinct target for the rejected memory write"
            )
            raise FeedbackRepairError(message, reason="memory_target_ambiguous")
        repair_targets[index] = target
    return repair_targets


class CompleteFeedback(AbstractCapability[Deps]):
    """Request only missing teaching and failed actions on a native retry."""

    async def before_model_request(
        self, ctx: RunContext[Deps], request_context: ModelRequestContext
    ) -> ModelRequestContext:
        """Pass tool errors and the next expected action to the model."""
        deps = ctx.deps
        if not deps.stream_answer_feedback:
            return request_context
        deps.feedback_repair_prose = False
        missing_prose = deps.feedback_prose_missing
        deps.feedback_prose_missing = False
        last = request_context.messages[-1]
        retries = (
            [part for part in last.parts if isinstance(part, RetryPromptPart)]
            if isinstance(last, ModelRequest)
            else []
        )
        if not isinstance(last, ModelRequest) or not retries:
            deps.feedback_repair_tools = None
            return request_context
        if deps.feedback_repairs_remaining is None:
            deps.feedback_repairs_remaining = MAX_FEEDBACK_REPAIRS
        if deps.feedback_repairs_remaining == 0:
            message = (
                "Answer feedback tool calls remain incomplete after "
                f"{MAX_FEEDBACK_REPAIRS} repairs"
            )
            raise FeedbackRepairError(message, reason="repair_exhausted")
        deps.feedback_repair_memory_targets = {}

        rejected = tuple(p.tool_name for p in retries if p.tool_name is not None)
        offered_tools = {
            tool.name
            for tool in request_context.model_request_parameters.function_tools
        }
        returned = [part for part in last.parts if isinstance(part, ToolReturnPart)]
        completed = {part.tool_name for part in returned}
        response = next(
            (
                m
                for m in reversed(request_context.messages[:-1])
                if isinstance(m, ModelResponse)
            ),
            None,
        )
        answer_id = next(iter(deps.direction_sections))
        answer = deps.direction_answers.get(answer_id)
        # Name the current answer itself: across correction rounds the model quoted the
        # previous round's answer, and its ID, while told only the current ID.
        current = (
            f" The current answer {answer_id} is {json.dumps(answer, ensure_ascii=False)}; "
            "copy any submission quote from it, not from an earlier answer."
            if answer is not None
            else ""
        )
        # A successful note or lookup does not supply the missing teaching
        # or decide whether the lesson needs another attempt.
        retry_silent_interaction = (
            missing_prose
            and rejected == ("interact",)
            and not completed.intersection(_TERMINAL_TOOLS)
        )
        if (
            len(retries) == 1
            and (not completed or retry_silent_interaction)
            and not (set(rejected) & (offered_tools - _TERMINAL_TOOLS))
        ):
            # Only a printed control commits the retry to interact. The rejected
            # branch may itself have been wrong, even on the final answer.
            if deps.interaction_markup_pending:
                deps.feedback_repair_tools = ("interact",)
                action = "interact"
            else:
                deps.feedback_repair_tools = ()
                action = "interact or finish"
            # A streamed acknowledgement alone does not ask the question.
            deps.feedback_repair_prose = missing_prose or (
                not deps.feedback_text_delivered
                and response is not None
                and any(
                    isinstance(p, ToolCallPart) and has_direction(p)
                    for p in response.parts
                )
            )
            if deps.feedback_repair_prose:
                instruction = (
                    "If you already asked, replace the rejected `question`: "
                    "copy the visible question verbatim, without adding instructions. "
                    "Otherwise write only the missing question in prose. Never repeat earlier feedback."
                    if deps.feedback_text_delivered
                    else "Recheck the answer against the authored stage. "
                    "Write the complete correction and ask the question in visible prose if another attempt is needed. "
                    "For a passing answer give the authored confirmation."
                )
                notice = (
                    f"{instruction} Make exactly one {action} call with feedback for current answer_id {answer_id}. "
                    "For a correction, call interact with the question asked in prose. "
                    "Do not skip a required learner action." + current
                )
                if completed:
                    notice += " Do not repeat successful tools."
            else:
                notice = (
                    f"Send only the actual {action} tool call for the next authored "
                    f"action, with feedback for current answer_id {answer_id}. "
                    "Use ordinary authored_help with its exact rule when there is no authored "
                    "checking-direction count. Do not skip a required learner action."
                    + current
                )
        else:
            if (
                len(rejected) != len(retries)
                or not set(rejected) <= offered_tools
                or completed.intersection(rejected) - {"remember"}
            ):
                message = "Cannot safely identify the rejected feedback tool batch"
                raise FeedbackRepairError(message, reason="rejected_batch_ambiguous")
            deps.feedback_repair_tools = rejected
            notice = (
                f"Retry only the rejected calls, in this order: {', '.join(rejected)}. "
                f"Use current answer_id {answer_id}. Do not repeat successful tools."
                + current
            )
            if "remember" in rejected:
                if response is None:
                    message = "Cannot find the response with the rejected memory write"
                    raise FeedbackRepairError(message, reason="memory_response_missing")
                deps.feedback_repair_memory_targets = _memory_repair_targets(
                    deps, response, retries, returned
                )
                notice += " Keep each rejected remember call's original key and scope."
        deps.feedback_repairs_remaining -= 1
        parts = [
            replace(
                part,
                content=(
                    part.content
                    if isinstance(part.content, str)
                    else part.model_response()
                )
                + "\n\n"
                + notice
                + ("" if deps.feedback_repair_prose else " Do not write any prose."),
            )
            if isinstance(part, RetryPromptPart)
            else part
            for part in last.parts
        ]
        return replace(
            request_context,
            messages=[*request_context.messages[:-1], replace(last, parts=parts)],
        )

    async def after_model_request(
        self,
        ctx: RunContext[Deps],
        *,
        request_context: ModelRequestContext,  # noqa: ARG002 - Capability hook signature.
        response: ModelResponse,
    ) -> ModelResponse:
        """Drop repeated teaching and reject unrelated tool calls before execution."""
        deps = ctx.deps
        if not deps.stream_answer_feedback:
            return response
        # The preceding batch has already supplied its results to the retry hook.
        deps.feedback_remember_writes.clear()
        if response.finish_reason not in (None, "stop", "tool_call"):
            # This hook runs before the SDK records the response in history.
            if any(isinstance(part, TextPart) for part in response.parts):
                deps.interrupted_feedback_response = response
            message = "Answer feedback response was interrupted"
            raise FeedbackRepairError(message, reason="response_interrupted")
        expected = deps.feedback_repair_tools
        if expected is None:
            return response
        calls = [part for part in response.parts if isinstance(part, ToolCallPart)]
        matches = (
            tuple(call.tool_name for call in calls) == expected
            if expected
            else len(calls) == 1 and calls[0].tool_name in _TERMINAL_TOOLS
        )
        if not matches:
            message = "Answer feedback repair did not provide the requested tools"
            raise FeedbackRepairError(message, reason="repair_wrong_tools")
        if any(
            _remember_call_target(deps, calls[index]) != target
            for index, target in deps.feedback_repair_memory_targets.items()
        ):
            message = "Answer feedback repair changed a rejected memory write's target"
            raise FeedbackRepairError(message, reason="memory_target_changed")
        if deps.feedback_repair_prose:
            return response
        return replace(
            response,
            parts=[part for part in response.parts if not isinstance(part, TextPart)],
        )
