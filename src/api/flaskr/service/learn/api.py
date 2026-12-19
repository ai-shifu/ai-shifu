"""Stable public service contracts for learning integrations."""

from __future__ import annotations

from typing import TYPE_CHECKING

from flaskr.service.learn.agent.rewind import checkpoint_of
from flaskr.service.learn.agent.rewind import restore as restore_turn_checkpoint
from flaskr.service.learn.course_reporting import (
    build_ask_source_status_map,
    build_ask_user_keyword_filter,
    build_course_ask_base_subquery,
    load_ask_groups_for_progress_record,
    load_course_learned_lesson_count_map,
    resolve_ask_answer_content,
    resolve_ask_matching_outline_bids,
    resolve_ask_source,
)
from flaskr.service.learn.learn_dtos import (
    ElementDTO,
    GeneratedType,
    RunMarkdownFlowDTO,
)
from flaskr.service.learn.live_ask_config import (
    GEMINI_LIVE_MODEL_ID,
    is_live_ask_model,
    normalize_live_ask_course_config,
    normalize_live_ask_provider_config,
)
from flaskr.service.learn.preview_elements import PreviewElementRunAdapter

if TYPE_CHECKING:
    from sqlalchemy.sql.selectable import Subquery

# Existing integrations import these names from the public service facade.
build_follow_up_source_status_map = build_ask_source_status_map
build_follow_up_user_keyword_filter = build_ask_user_keyword_filter
is_live_follow_up_model = is_live_ask_model
load_follow_up_groups_for_progress_record = load_ask_groups_for_progress_record
normalize_live_follow_up_provider_config = normalize_live_ask_provider_config
resolve_follow_up_answer_content = resolve_ask_answer_content
resolve_follow_up_matching_outline_bids = resolve_ask_matching_outline_bids
resolve_follow_up_source = resolve_ask_source


def build_course_follow_up_base_subquery(shifu_bid: str) -> Subquery:
    """Expose the original column label for existing reporting integrations."""
    return build_course_ask_base_subquery(shifu_bid, content_label="follow_up_content")


def normalize_live_follow_up_course_config(
    *,
    course_model: object,
    course_follow_up_model: object,
    provider_config: object,
) -> tuple[dict[str, object], str | None]:
    """Keep the original model keyword for existing course integrations."""
    return normalize_live_ask_course_config(
        course_model=course_model,
        course_ask_model=course_follow_up_model,
        provider_config=provider_config,
    )


__all__ = [
    "GEMINI_LIVE_MODEL_ID",
    "ElementDTO",
    "GeneratedType",
    "PreviewElementRunAdapter",
    "RunMarkdownFlowDTO",
    "build_ask_source_status_map",
    "build_ask_user_keyword_filter",
    "build_course_ask_base_subquery",
    "build_course_follow_up_base_subquery",
    "build_follow_up_source_status_map",
    "build_follow_up_user_keyword_filter",
    "checkpoint_of",
    "is_live_ask_model",
    "is_live_follow_up_model",
    "load_ask_groups_for_progress_record",
    "load_course_learned_lesson_count_map",
    "load_follow_up_groups_for_progress_record",
    "normalize_live_ask_course_config",
    "normalize_live_ask_provider_config",
    "normalize_live_follow_up_course_config",
    "normalize_live_follow_up_provider_config",
    "resolve_ask_answer_content",
    "resolve_ask_matching_outline_bids",
    "resolve_ask_source",
    "resolve_follow_up_answer_content",
    "resolve_follow_up_matching_outline_bids",
    "resolve_follow_up_source",
    "restore_turn_checkpoint",
]
