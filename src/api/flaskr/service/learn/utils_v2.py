"""Build prompts, variables, Ask metadata, and generated blocks."""

from __future__ import annotations

from typing import TYPE_CHECKING

from flaskr.api.llm.model_selection import selection_metadata, selection_model
from flaskr.service.common import raise_error
from flaskr.service.learn.models import LearnGeneratedBlock
from flaskr.service.learn.prompt_fields import extract_variables, safe_format_template
from flaskr.service.memory.api import load_memory
from flaskr.service.shifu.consts import ASK_MODE_DEFAULT, ASK_MODE_DISABLE
from flaskr.service.shifu.models import (
    DraftOutlineItem,
    DraftShifu,
    PublishedOutlineItem,
    PublishedShifu,
)
from flaskr.service.shifu.shifu_draft_funcs import normalize_ask_provider_config
from flaskr.service.shifu.shifu_struct_manager import HistoryItem, get_shifu_struct
from flaskr.service.shifu.struct_utils import find_node_with_parents
from flaskr.util.uuid import generate_id

if TYPE_CHECKING:
    from flask import Flask
    from flaskr.service.learn.agent.lesson_source import ResolvedLessonSource


class AskInfo:
    """Ask settings."""

    ask_model: str
    ask_prompt: str
    ask_history_count: int
    ask_limit_count: int
    model_args: dict
    ask_mode: int
    ask_provider_config: dict

    def __init__(
        self,
        ask_model: object,
        ask_prompt: object,
        ask_history_count: object,
        ask_limit_count: object,
        model_args: object,
        ask_mode: object,
        ask_provider_config: object = None,
        usage_metadata: dict | None = None,
    ) -> None:
        """Capture Ask model, prompt, and limit settings."""
        self.ask_model = ask_model
        self.ask_prompt = ask_prompt
        self.ask_history_count = ask_history_count
        self.ask_limit_count = ask_limit_count
        self.model_args = model_args
        self.ask_mode = ask_mode
        self.ask_provider_config = ask_provider_config or {}
        self.usage_metadata = usage_metadata or {}

    def __json__(self) -> dict:
        """Return the Ask settings as JSON-compatible data."""
        return {
            "ask_model": self.ask_model,
            "ask_prompt": self.ask_prompt,
            "ask_history_count": self.ask_history_count,
            "ask_limit_count": self.ask_limit_count,
            "model_args": self.model_args,
            "ask_mode": self.ask_mode,
            "ask_provider_config": self.ask_provider_config,
        }


def init_generated_block(
    app: Flask,
    shifu_bid: str,
    outline_item_bid: str,
    progress_record_bid: str,
    user_bid: str,
    block_type: int,
    mdflow: str,
    block_index: int,
) -> LearnGeneratedBlock:
    """Initialize generated block."""
    generated_block: LearnGeneratedBlock = LearnGeneratedBlock()
    generated_block.progress_record_bid = progress_record_bid
    generated_block.user_bid = user_bid
    generated_block.outline_item_bid = outline_item_bid
    generated_block.shifu_bid = shifu_bid
    generated_block.block_bid = ""
    generated_block.type = block_type
    generated_block.generated_block_bid = generate_id(app)
    generated_block.generated_content = ""
    generated_block.status = 1
    generated_block.block_content_conf = mdflow
    generated_block.position = block_index
    return generated_block


def get_fmt_prompt(
    app: Flask,
    user_id: str,
    course_id: str,
    profile_tmplate: str,
    user_input: str | None = None,
    *,
    profile_overrides: dict | None = None,
    resolved_profiles: dict | None = None,
) -> str:
    """Get fmt prompt.

    Args:
        app: Flask application instance
        user_id: User id
        course_id: Course id
        profile_tmplate: Profile template
        user_input: Fallback when the profile template is empty
        profile_overrides: Request-local profile values that take precedence
        resolved_profiles: Already-resolved profile values for this request
    Returns:
        str: Fmt prompt.

    """
    profiles = (
        dict(resolved_profiles)
        if resolved_profiles is not None
        else load_memory(app, user_id, course_id).as_variables()
    )
    if profile_overrides:
        profiles.update(profile_overrides)
    keys = extract_variables(profile_tmplate)
    fmt_keys = {}
    for key in keys:
        if key in profiles:
            fmt_keys[key] = profiles[key]
    app.logger.info(
        "Prompt variables resolved: requested=%s matched=%s", len(keys), len(fmt_keys)
    )
    if not keys:
        prompt = profile_tmplate or user_input
    else:
        prompt = safe_format_template(profile_tmplate, fmt_keys)
    return prompt


def get_ask_info_v2(
    app: Flask,
    shifu_bid: str,
    outline_item_bid: str,
    attend_id: str = "",
    is_preview: bool = False,
    *,
    struct: HistoryItem | None = None,
    allow_retired_draft: bool = False,
    resolved: ResolvedLessonSource | None = None,
) -> AskInfo:
    """Get Ask settings.

    Args:
        app (Flask): The Flask application instance.
        shifu_bid (str): The shifu business ID.
        outline_item_bid (str): The outline item business ID.
        attend_id (str, optional): Legacy attendance ID, unused for configuration.
        is_preview (bool, optional): Whether to retrieve the Ask settings in preview mode.
            If True, retrieves data as it would appear in preview (unpublished) state; if False,
            retrieves data as it appears in the published state. Defaults to False.
        struct (HistoryItem, optional): The structure already bound to a learning run.
        allow_retired_draft: The caller authorized and resolved a retained draft source.
        resolved: Teaching rows authorized and read in this request.

    Returns:
        AskInfo: The Ask settings for the given parameters.

    """
    _ = attend_id
    if resolved is not None:
        struct = resolved.structure
        is_preview = resolved.source.preview_mode
        if struct is None:
            resolved = None
    struct_info = (
        struct if struct is not None else get_shifu_struct(app, shifu_bid, is_preview)
    )
    path = find_node_with_parents(struct_info, outline_item_bid)
    if not path:
        if struct is not None:
            raise_error("server.shifu.lessonNotFoundInCourse")
        return AskInfo(
            ask_model="",
            ask_prompt="",
            ask_history_count=10,
            ask_limit_count=10,
            model_args={"temperature": 0.0},
            ask_mode=ASK_MODE_DISABLE,
            ask_provider_config=normalize_ask_provider_config({}),
        )
    path = list(reversed(path))
    shifu_path = [p for p in path if p.type == "shifu"]
    path: list[HistoryItem] = [p for p in path if p.type == "outline"]
    outline_ids = [p.id for p in path]
    outline_model = PublishedOutlineItem if not is_preview else DraftOutlineItem
    shifu_model = PublishedShifu if not is_preview else DraftShifu
    outline_filters = [outline_model.id.in_(outline_ids)]
    shifu_filters = [shifu_model.shifu_bid == shifu_bid]
    if struct is not None:
        if len(shifu_path) != 1 or shifu_path[0].bid != shifu_bid:
            raise_error("server.shifu.shifuNotFound")
        shifu_filters.append(shifu_model.id == shifu_path[0].id)
        outline_filters.append(outline_model.shifu_bid == shifu_bid)
        if resolved is not None:
            if (
                resolved.course.id != shifu_path[0].id
                or resolved.course.shifu_bid != shifu_bid
            ):
                raise_error("server.shifu.shifuNotFound")
        elif is_preview and not allow_retired_draft:
            shifu_filters.append(shifu_model.deleted == 0)
            outline_filters.append(outline_model.deleted == 0)
        elif not shifu_model.query.filter(
            shifu_model.shifu_bid == shifu_bid, shifu_model.deleted == 0
        ).first():
            raise_error("server.shifu.shifuNotFound")
        # A run retains physical publication rows across block commits.
        # Republish retires those rows without changing its Ask settings.
    else:
        shifu_filters.append(shifu_model.deleted == 0)
    outline_infos: list[PublishedOutlineItem | DraftOutlineItem] = (
        [resolved.outline]
        if resolved is not None and outline_ids == [resolved.outline.id]
        else outline_model.query.filter(*outline_filters).all()
    )
    if struct is not None:
        outline_by_id = {o.id: o for o in outline_infos}
        if any(
            p.id not in outline_by_id or outline_by_id[p.id].outline_item_bid != p.bid
            for p in path
        ):
            raise_error("server.shifu.outlineItemNotFound")
    outline_infos_map: dict[str, PublishedOutlineItem | DraftOutlineItem] = {
        o.outline_item_bid: o for o in outline_infos
    }

    shifu_info: PublishedShifu | DraftShifu = (
        resolved.course
        if resolved is not None
        else shifu_model.query.filter(*shifu_filters)
        .order_by(shifu_model.id.desc())
        .first()
    )
    if struct is not None and shifu_info is None:
        raise_error("server.shifu.shifuNotFound")
    shifu_ask_provider_config = normalize_ask_provider_config(
        getattr(shifu_info, "ask_provider_config", "{}")
    )
    ask_model = selection_model(shifu_info, ask=True)
    usage_metadata = selection_metadata(shifu_info, ask=True)

    for p in path:
        if p.type == "outline":
            outline_info = outline_infos_map.get(p.bid)
            if outline_info.ask_enabled_status != ASK_MODE_DEFAULT:
                return AskInfo(
                    ask_model=ask_model,
                    usage_metadata=usage_metadata,
                    ask_prompt=outline_info.ask_llm_system_prompt,
                    ask_history_count=10,
                    ask_limit_count=10,
                    model_args={"temperature": shifu_info.ask_llm_temperature},
                    ask_mode=outline_info.ask_enabled_status,
                    ask_provider_config=shifu_ask_provider_config,
                )

    ask_prompt = shifu_info.ask_llm_system_prompt
    ask_history_count = 10
    ask_limit_count = 10
    model_args = {"temperature": shifu_info.ask_llm_temperature}
    return AskInfo(
        ask_model,
        ask_prompt,
        ask_history_count,
        ask_limit_count,
        model_args,
        shifu_info.ask_enabled_status,
        shifu_ask_provider_config,
        usage_metadata=usage_metadata,
    )
