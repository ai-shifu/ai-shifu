"""Define learning-session DTOs and element payloads."""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from flaskr.common.swagger import register_schema_to_swagger
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, PrivateAttr


@register_schema_to_swagger
class LearnStatus(Enum):
    """Enumerate supported learn status values."""

    NOT_STARTED = "not_started"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    LOCKED = "locked"

    def __json__(self) -> str:
        """Return the serialized enum value."""
        return self.value


@register_schema_to_swagger
class OutlineType(Enum):
    """Enumerate supported outline type values."""

    NORMAL = "normal"
    TRIAL = "trial"
    GUEST = "guest"

    def __json__(self) -> str:
        """Return the serialized enum value."""
        return self.value


@register_schema_to_swagger
class GeneratedType(Enum):
    """Enumerate supported generated type values."""

    CONTENT = "content"
    BREAK = "break"
    INTERACTION = "interaction"
    VARIABLE_UPDATE = "variable_update"
    OUTLINE_ITEM_UPDATE = "outline_item_update"
    DONE = "done"
    # Audio types for TTS
    AUDIO_SEGMENT = "audio_segment"
    AUDIO_COMPLETE = "audio_complete"
    AUDIO_BACKFILL_READY = "audio_backfill_ready"
    # Internal ask event (listen adapter only, not exposed to non-listen consumers)
    ASK = "ask"

    def __json__(self) -> str:
        """Return the serialized enum value."""
        return self.value


@register_schema_to_swagger
class ElementType(Enum):
    """Enumerate supported element type values."""

    HTML = "html"
    SVG = "svg"
    DIFF = "diff"
    IMG = "img"
    INTERACTION = "interaction"
    ASK = "ask"
    ANSWER = "answer"
    TABLES = "tables"
    CODE = "code"
    LATEX = "latex"
    MD_IMG = "md_img"
    MERMAID = "mermaid"
    TITLE = "title"
    TEXT = "text"

    # Legacy aliases kept for backward-compatible deserialization only.
    # New code must not produce these values.
    _SANDBOX = "sandbox"
    _PICTURE = "picture"
    _VIDEO = "video"

    def __json__(self) -> str:
        """Return the serialized enum value."""
        return self.value


@register_schema_to_swagger
class ElementChangeType(Enum):
    """Enumerate supported element change type values."""

    RENDER = "render"
    DIFF = "diff"

    def __json__(self) -> str:
        """Return the serialized enum value."""
        return self.value


@register_schema_to_swagger
class LikeStatus(Enum):
    """Enumerate supported like status values."""

    LIKE = "like"
    DISLIKE = "dislike"
    NONE = "none"

    def __json__(self) -> str:
        """Return the serialized enum value."""
        return self.value


@register_schema_to_swagger
class BlockType(Enum):
    """Enumerate supported block type values."""

    CONTENT = "content"
    INTERACTION = "interaction"
    ERROR_MESSAGE = "error_message"
    ASK = "ask"
    ANSWER = "answer"

    def __json__(self) -> str:
        """Return the serialized enum value."""
        return self.value


@register_schema_to_swagger
class VariableUpdateDTO(BaseModel):
    """Represent the variable update API payload."""

    variable_name: str = Field(..., description="variable name")
    variable_value: str = Field(..., description="variable value")

    def __init__(
        self,
        variable_name: str,
        variable_value: str,
    ) -> None:
        """Build the variable update payload."""
        super().__init__(variable_name=variable_name, variable_value=variable_value)

    def __json__(self) -> dict:
        """Return the variable update as JSON-compatible data."""
        return {
            "variable_name": self.variable_name,
            "variable_value": self.variable_value,
        }


@register_schema_to_swagger
class OutlineItemUpdateDTO(BaseModel):
    """Represent the outline item update API payload."""

    outline_bid: str = Field(..., description="outline item id")
    title: str = Field(..., description="outline item name")
    status: LearnStatus = Field(..., description="outline item status")
    has_children: bool = Field(..., description="outline item has children")

    def __init__(
        self,
        outline_bid: str,
        title: str,
        status: LearnStatus,
        has_children: bool,
    ) -> None:
        """Build the outline item update payload."""
        super().__init__(
            outline_bid=outline_bid,
            title=title,
            status=status,
            has_children=has_children,
        )

    def __json__(self) -> dict:
        """Return the outline item update as JSON-compatible data."""
        return {
            "outline_bid": self.outline_bid,
            "title": self.title,
            "status": self.status.value,
            "has_children": self.has_children,
        }


@register_schema_to_swagger
class LearnShifuInfoDTO(BaseModel):
    """Represent the learn shifu info API payload."""

    bid: str = Field(..., description="shifu id")
    title: str = Field(..., description="shifu title")
    description: str = Field(..., description="shifu description")
    keywords: list[str] = Field(..., description="shifu keywords")
    avatar: str = Field(..., description="shifu avatar")
    price: str = Field(..., description="shifu price")
    tts_enabled: bool = Field(default=False, description="tts enabled")
    default_listen_mode_enabled: bool = Field(
        default=False,
        description="Default learner mode to listen when TTS is enabled",
    )
    is_owner: bool = Field(default=False, description="viewer owns shifu")

    def __init__(
        self,
        bid: str,
        title: str,
        description: str,
        keywords: list[str],
        avatar: str,
        price: str,
        tts_enabled: bool = False,
        default_listen_mode_enabled: bool = False,
        is_owner: bool = False,
    ) -> None:
        """Build the learner-facing course information payload."""
        super().__init__(
            bid=bid,
            title=title,
            description=description,
            keywords=keywords,
            avatar=avatar,
            price=price,
            tts_enabled=tts_enabled,
            default_listen_mode_enabled=default_listen_mode_enabled,
            is_owner=is_owner,
        )

    def __json__(self) -> dict:
        """Return learner-facing course information as JSON-compatible data."""
        return {
            "bid": self.bid,
            "title": self.title,
            "description": self.description,
            "keywords": self.keywords,
            "avatar": self.avatar,
            "price": self.price,
            "tts_enabled": self.tts_enabled,
            "default_listen_mode_enabled": self.default_listen_mode_enabled,
            "is_owner": self.is_owner,
        }


class LearnBannerInfoDTO(BaseModel):
    """Represent the learn banner info API payload."""

    title: str = Field(..., description="banner title")
    pop_up_title: str = Field(..., description="banner pop up title")
    pop_up_content: str = Field(..., description="banner pop up content")
    pop_up_confirm_text: str = Field(..., description="banner pop up confirm text")
    pop_up_cancel_text: str = Field(..., description="banner pop up cancel text")

    def __init__(
        self,
        title: str,
        pop_up_title: str,
        pop_up_content: str,
        pop_up_confirm_text: str,
        pop_up_cancel_text: str,
    ) -> None:
        """Build the learner banner payload."""
        super().__init__(
            title=title,
            pop_up_title=pop_up_title,
            pop_up_content=pop_up_content,
            pop_up_confirm_text=pop_up_confirm_text,
            pop_up_cancel_text=pop_up_cancel_text,
        )

    def __json__(self) -> dict:
        """Return the learner banner as JSON-compatible data."""
        return {
            "title": self.title,
            "pop_up_title": self.pop_up_title,
            "pop_up_content": self.pop_up_content,
            "pop_up_confirm_text": self.pop_up_confirm_text,
            "pop_up_cancel_text": self.pop_up_cancel_text,
        }


@register_schema_to_swagger
class LearnOutlineItemInfoDTO(BaseModel):
    """Represent the learn outline item info API payload."""

    bid: str = Field(..., description="outline id")
    position: str = Field(..., description="outline position")
    title: str = Field(..., description="outline title")
    status: LearnStatus = Field(..., description="outline status")
    type: OutlineType = Field(..., description="outline type")
    is_paid: bool = Field(..., description="outline is paid")
    has_content_update_for_current_user: bool = Field(
        default=False,
        description="Whether the current lesson body differs from this user's active teaching baseline",
    )
    live_provider: Literal["openai", "google"] | None = None
    follow_up_mode: Literal["text", "live_voice", "disabled"] = Field(
        default="text",
        description="Backend-resolved learner follow-up presentation mode",
    )
    children: list[LearnOutlineItemInfoDTO] = Field(..., description="outline children")

    def __init__(
        self,
        bid: str,
        position: str,
        title: str,
        status: LearnStatus,
        type: OutlineType,  # noqa: A002 - serialized DTO field name
        is_paid: bool,
        children: list[LearnOutlineItemInfoDTO],
        has_content_update_for_current_user: bool = False,
        live_provider: Literal["openai", "google"] | None = None,
        follow_up_mode: Literal["text", "live_voice", "disabled"] = "text",
    ) -> None:
        """Build a learner-facing outline item payload."""
        super().__init__(
            bid=bid,
            position=position,
            title=title,
            status=status,
            children=children,
            type=type,
            is_paid=is_paid,
            has_content_update_for_current_user=has_content_update_for_current_user,
            follow_up_mode=follow_up_mode,
            live_provider=live_provider,
        )

    def __json__(self) -> dict:
        """Return the learner outline item as JSON-compatible data."""
        return {
            "bid": self.bid,
            "position": self.position,
            "title": self.title,
            "status": self.status.value,
            "is_paid": self.is_paid,
            "has_content_update_for_current_user": self.has_content_update_for_current_user,
            "follow_up_mode": self.follow_up_mode,
            **({"live_provider": self.live_provider} if self.live_provider else {}),
            "children": self.children,
            "type": self.type.value,
        }


@register_schema_to_swagger
class LearnOutlineItemsWithBannerInfoDTO(BaseModel):
    """Represent the learn outline items with banner info API payload."""

    banner_info: LearnBannerInfoDTO | None = Field(..., description="banner info")
    outline_items: list[LearnOutlineItemInfoDTO] = Field(
        ..., description="outline items"
    )
    title_language: str | None = Field(
        default=None, description="Authored outline title language when known"
    )
    content_language: str | None = Field(
        default=None, description="Course output language when explicitly known"
    )

    def __init__(
        self,
        banner_info: LearnBannerInfoDTO | None,
        outline_items: list[LearnOutlineItemInfoDTO],
        title_language: str | None = None,
        content_language: str | None = None,
    ) -> None:
        """Combine the learner banner and outline item payloads."""
        super().__init__(
            banner_info=banner_info,
            outline_items=outline_items,
            title_language=title_language,
            content_language=content_language,
        )

    def __json__(self) -> dict:
        """Return the learner banner and outline collection as JSON-compatible data."""
        payload = {
            "banner_info": None
            if self.banner_info is None
            else self.banner_info.__json__(),
            "outline_items": self.outline_items,
        }
        if self.title_language is not None:
            payload["title_language"] = self.title_language
        if self.content_language is not None:
            payload["content_language"] = self.content_language
        return payload


@register_schema_to_swagger
class AudioSegmentDTO(BaseModel):
    """DTO for streaming audio segment during TTS synthesis."""

    position: int = Field(
        default=0, description="Audio position within the block (0-based)"
    )
    stream_element_number: int | None = Field(
        default=None,
        description="Target mdflow stream element number when audio is bound directly",
    )
    stream_element_type: str | None = Field(
        default=None,
        description="Target mdflow stream element type when audio is bound directly",
    )
    av_contract: dict[str, Any] | None = Field(
        default=None, description="AV boundary contract metadata"
    )
    segment_index: int = Field(..., description="Segment sequence number")
    audio_data: str = Field(..., description="Base64-encoded audio data")
    duration_ms: int = Field(default=0, description="Segment duration in milliseconds")
    is_final: bool = Field(
        default=False, description="Whether this is the last segment"
    )
    subtitle_cues: list[SubtitleCueDTO] = Field(
        default_factory=list,
        description="Subtitle cues available up to the current streamed segment",
    )

    def __init__(
        self,
        segment_index: int,
        audio_data: str,
        duration_ms: int = 0,
        is_final: bool = False,
        position: int = 0,
        stream_element_number: int | None = None,
        stream_element_type: str | None = None,
        av_contract: dict[str, object] | None = None,
        subtitle_cues: list[SubtitleCueDTO] | None = None,
    ) -> None:
        """Build the audio segment payload."""
        super().__init__(
            position=position,
            stream_element_number=stream_element_number,
            stream_element_type=stream_element_type,
            av_contract=av_contract,
            segment_index=segment_index,
            audio_data=audio_data,
            duration_ms=duration_ms,
            is_final=is_final,
            subtitle_cues=subtitle_cues or [],
        )

    def __json__(self) -> dict:
        """Return the audio segment as JSON-compatible data."""
        ret = {
            "position": self.position,
            "segment_index": self.segment_index,
            "audio_data": self.audio_data,
            "duration_ms": self.duration_ms,
            "is_final": self.is_final,
        }
        if self.stream_element_number is not None:
            ret["stream_element_number"] = int(self.stream_element_number)
        if self.stream_element_type is not None:
            ret["stream_element_type"] = self.stream_element_type
        if self.av_contract is not None:
            ret["av_contract"] = self.av_contract
        if self.subtitle_cues:
            ret["subtitle_cues"] = [cue.__json__() for cue in self.subtitle_cues]
        return ret


@register_schema_to_swagger
class AudioCompleteDTO(BaseModel):
    """DTO for completed TTS audio with OSS URL."""

    position: int = Field(
        default=0, description="Audio position within the block (0-based)"
    )
    stream_element_number: int | None = Field(
        default=None,
        description="Target mdflow stream element number when audio is bound directly",
    )
    stream_element_type: str | None = Field(
        default=None,
        description="Target mdflow stream element type when audio is bound directly",
    )
    av_contract: dict[str, Any] | None = Field(
        default=None, description="AV boundary contract metadata"
    )
    audio_url: str = Field(..., description="OSS URL of complete audio")
    audio_bid: str = Field(..., description="Audio business identifier")
    duration_ms: int = Field(..., description="Total audio duration in milliseconds")
    subtitle_cues: list[SubtitleCueDTO] = Field(
        default_factory=list,
        description="Subtitle cue list aligned with synthesized TTS segments",
    )

    def __init__(
        self,
        audio_url: str,
        audio_bid: str,
        duration_ms: int,
        position: int = 0,
        stream_element_number: int | None = None,
        stream_element_type: str | None = None,
        av_contract: dict[str, object] | None = None,
        subtitle_cues: list[SubtitleCueDTO] | None = None,
    ) -> None:
        """Build the completed-audio payload."""
        super().__init__(
            position=position,
            stream_element_number=stream_element_number,
            stream_element_type=stream_element_type,
            av_contract=av_contract,
            audio_url=audio_url,
            audio_bid=audio_bid,
            duration_ms=duration_ms,
            subtitle_cues=subtitle_cues or [],
        )

    def __json__(self) -> dict:
        """Return completed-audio metadata as JSON-compatible data."""
        ret = {
            "position": self.position,
            "audio_url": self.audio_url,
            "audio_bid": self.audio_bid,
            "duration_ms": self.duration_ms,
        }
        if self.stream_element_number is not None:
            ret["stream_element_number"] = int(self.stream_element_number)
        if self.stream_element_type is not None:
            ret["stream_element_type"] = self.stream_element_type
        if self.av_contract is not None:
            ret["av_contract"] = self.av_contract
        if self.subtitle_cues:
            ret["subtitle_cues"] = [cue.__json__() for cue in self.subtitle_cues]
        return ret


@register_schema_to_swagger
class ElementVisualDTO(BaseModel):
    """Represent the element visual API payload."""

    visual_type: str = Field(..., description="Visual payload type")
    content: str = Field(..., description="Visual payload content")

    def __init__(self, visual_type: str, content: str) -> None:
        """Build the element visual payload."""
        super().__init__(visual_type=visual_type, content=content)

    def __json__(self) -> dict:
        """Return the element visual as JSON-compatible data."""
        return {"visual_type": self.visual_type, "content": self.content}


@register_schema_to_swagger
class SubtitleCueDTO(BaseModel):
    """Represent the subtitle cue API payload."""

    text: str = Field(..., description="Cue text")
    start_ms: int = Field(..., description="Cue start in ms")
    end_ms: int = Field(..., description="Cue end in ms")
    segment_index: int = Field(..., description="TTS segment index for this cue")
    position: int = Field(default=0, description="Audio position within the block")

    def __init__(
        self,
        text: str,
        start_ms: int,
        end_ms: int,
        segment_index: int,
        position: int = 0,
    ) -> None:
        """Build the subtitle cue payload."""
        super().__init__(
            text=text or "",
            start_ms=int(start_ms or 0),
            end_ms=int(end_ms or 0),
            segment_index=int(segment_index or 0),
            position=int(position or 0),
        )

    def __json__(self) -> dict:
        """Return the subtitle cue as JSON-compatible data."""
        return {
            "text": self.text or "",
            "start_ms": int(self.start_ms or 0),
            "end_ms": int(self.end_ms or 0),
            "segment_index": int(self.segment_index or 0),
            "position": int(self.position or 0),
        }


@register_schema_to_swagger
class ElementAudioDTO(BaseModel):
    """Represent the element audio API payload."""

    position: int = Field(default=0, description="Audio position within the element")
    audio_url: str = Field(..., description="Audio URL")
    audio_bid: str = Field(..., description="Audio business identifier")
    duration_ms: int = Field(..., description="Audio duration in ms")
    subtitle_cues: list[SubtitleCueDTO] = Field(
        default_factory=list,
        description="Subtitle cue list aligned with the final audio",
    )

    def __init__(
        self,
        audio_url: str,
        audio_bid: str,
        duration_ms: int,
        position: int = 0,
        subtitle_cues: list[SubtitleCueDTO] | None = None,
    ) -> None:
        """Build the element audio payload."""
        super().__init__(
            position=position,
            audio_url=audio_url,
            audio_bid=audio_bid,
            duration_ms=duration_ms,
            subtitle_cues=subtitle_cues or [],
        )

    def __json__(self) -> dict:
        """Return the element audio as JSON-compatible data."""
        ret = {
            "position": int(self.position or 0),
            "audio_url": self.audio_url,
            "audio_bid": self.audio_bid,
            "duration_ms": int(self.duration_ms or 0),
        }
        if self.subtitle_cues:
            ret["subtitle_cues"] = [cue.__json__() for cue in self.subtitle_cues]
        return ret


@register_schema_to_swagger
class ElementPayloadDTO(BaseModel):
    """Represent the element payload API payload."""

    audio: ElementAudioDTO | None = Field(
        default=None, description="Final merged audio payload"
    )
    previous_visuals: list[ElementVisualDTO] = Field(
        default_factory=list, description="Visual snapshots for the element"
    )
    anchor_element_bid: str | None = Field(
        default=None,
        description="Anchor element bid for ask sidecar elements",
    )
    ask_element_bid: str | None = Field(
        default=None,
        description="Ask element bid referenced by answer sidecar elements",
    )
    user_input: str | None = Field(
        default=None,
        description="Interaction user input when available",
    )
    interaction_question: str | None = Field(
        default=None,
        description="Question title displayed with the interaction controls",
    )
    diff_payload: list[dict[str, Any]] | None = Field(
        default=None, description="Optional diff payload for incremental updates"
    )
    asks: list[dict[str, Any]] | None = Field(
        default=None,
        description="Ask Q&A pairs embedded in anchor element",
    )
    interaction_mode: Literal["text", "live_voice"] | None = Field(
        default=None,
        description="Transport used for this follow-up turn",
    )
    live_provider: Literal["openai", "google"] | None = None
    live_session_bid: str | None = Field(
        default=None,
        description="Stable Live voice session identifier",
    )
    live_turn_index: int | None = Field(
        default=None,
        description="Stable turn index within a Live voice session",
    )
    live_message_id: str | None = Field(
        default=None, description="Stable displayed speaker message identifier"
    )
    interrupted: bool | None = Field(
        default=None,
        description="Whether the model response was interrupted by the learner",
    )

    def __init__(
        self,
        audio: ElementAudioDTO | None = None,
        previous_visuals: list[ElementVisualDTO] | None = None,
        anchor_element_bid: str | None = None,
        ask_element_bid: str | None = None,
        user_input: str | None = None,
        diff_payload: list[dict[str, object]] | None = None,
        asks: list[dict[str, object]] | None = None,
        interaction_mode: Literal["text", "live_voice"] | None = None,
        live_provider: Literal["openai", "google"] | None = None,
        live_session_bid: str | None = None,
        live_turn_index: int | None = None,
        interrupted: bool | None = None,
        interaction_question: str | None = None,
        live_message_id: str | None = None,
    ) -> None:
        """Build the composite element payload."""
        super().__init__(
            audio=audio,
            previous_visuals=previous_visuals or [],
            anchor_element_bid=anchor_element_bid,
            ask_element_bid=ask_element_bid,
            user_input=user_input,
            interaction_question=interaction_question,
            diff_payload=diff_payload,
            asks=asks,
            interaction_mode=interaction_mode,
            live_provider=live_provider,
            live_session_bid=live_session_bid,
            live_turn_index=live_turn_index,
            live_message_id=live_message_id,
            interrupted=interrupted,
        )

    def __json__(self) -> dict:
        """Return the composite element payload as JSON-compatible data."""
        ret = {
            "audio": self.audio.__json__() if self.audio is not None else None,
            "previous_visuals": [
                item.__json__() if isinstance(item, BaseModel) else item
                for item in self.previous_visuals
            ],
        }
        if self.anchor_element_bid is not None:
            ret["anchor_element_bid"] = self.anchor_element_bid
        if self.ask_element_bid is not None:
            ret["ask_element_bid"] = self.ask_element_bid
        if self.diff_payload is not None:
            ret["diff_payload"] = self.diff_payload
        if self.user_input is not None:
            ret["user_input"] = self.user_input
        if self.interaction_question is not None:
            ret["interaction_question"] = self.interaction_question
        if self.asks is not None:
            ret["asks"] = self.asks
        if self.interaction_mode is not None:
            ret["interaction_mode"] = self.interaction_mode
        if self.live_provider:
            ret["live_provider"] = self.live_provider
        if self.live_session_bid is not None:
            ret["live_session_bid"] = self.live_session_bid
        if self.live_turn_index is not None:
            ret["live_turn_index"] = self.live_turn_index
        if self.live_message_id is not None:
            ret["live_message_id"] = self.live_message_id
        if self.interrupted is not None:
            ret["interrupted"] = self.interrupted
        return ret


@register_schema_to_swagger
class ElementDTO(BaseModel):
    """Represent the element API payload."""

    model_config = ConfigDict(populate_by_name=True)

    run_session_bid: str | None = Field(
        default=None, description="Run session business identifier"
    )
    run_event_seq: int | None = Field(default=None, description="Run event sequence")
    event_type: str = Field(default="element", description="Element event type")
    element_bid: str = Field(..., description="Element business identifier")
    generated_block_bid: str = Field(
        default="", description="Source generated block identifier"
    )
    element_index: int = Field(..., description="Global element order index")
    role: str = Field(..., description="Element role")
    element_type: ElementType = Field(..., description="Element type")
    element_type_code: int = Field(..., description="Element type code")
    change_type: ElementChangeType | None = Field(
        default=None, description="Optional change type"
    )
    target_element_bid: str | None = Field(
        default=None, description="Diff target element identifier"
    )
    is_renderable: bool = Field(
        default=True, description="Whether this element participates in rendering"
    )
    is_new: bool = Field(
        default=True,
        description="Whether this creates a new element; false means patch to existing",
    )
    is_marker: bool = Field(
        default=False,
        description="Whether this is a forward/backward navigation anchor",
    )
    sequence_number: int = Field(
        default=0, description="Element generation sequence within the run session"
    )
    is_speakable: bool = Field(
        default=False, description="Whether this element needs TTS synthesis"
    )
    audio_url: str = Field(
        default="", description="Complete audio URL; empty until audio is finalized"
    )
    audio_segments: list[dict[str, Any]] = Field(
        default_factory=list, description="Streaming audio segment trail"
    )
    is_navigable: int = Field(default=1, description="Navigation flag")
    is_final: bool = Field(default=False, description="Final snapshot flag")
    content: str = Field(
        default="",
        description="Element content snapshot",
        validation_alias=AliasChoices("content", "content_text"),
    )
    payload: ElementPayloadDTO | None = Field(
        default=None, description="Element payload"
    )

    @property
    def content_text(self) -> str:
        """Return the element's learner-visible text."""
        return self.content

    @content_text.setter
    def content_text(self, value: str) -> None:
        object.__setattr__(self, "content", value or "")

    _PATCH_FIELDS = (
        "is_renderable",
        "content",
        "is_speakable",
        "audio_url",
        "audio_segments",
        "payload",
        "is_navigable",
        "is_final",
        "run_session_bid",
        "run_event_seq",
        "sequence_number",
    )

    def apply_patch(self, patch: ElementDTO) -> None:
        """Apply an incremental patch to this element."""
        for field_name in self._PATCH_FIELDS:
            setattr(self, field_name, getattr(patch, field_name))

    def _audio_segments_for_output(self) -> list[dict[str, Any]]:
        segments: list[dict[str, Any]] = []
        for item in self.audio_segments or []:
            if not isinstance(item, dict):
                continue
            segments.append(dict(item))
        if not self.is_final:
            return segments
        for item in segments:
            item["is_final"] = True
        return segments

    def __json__(self) -> dict:
        """Return the element as JSON-compatible data."""
        ret = {
            "event_type": self.event_type,
            "element_bid": self.element_bid,
            "generated_block_bid": self.generated_block_bid,
            "element_index": int(self.element_index or 0),
            "role": self.role,
            "element_type": self.element_type.value,
            "element_type_code": int(self.element_type_code or 0),
            "is_renderable": self.is_renderable,
            "is_new": self.is_new,
            "is_marker": self.is_marker,
            "sequence_number": int(self.sequence_number or 0),
            "is_speakable": self.is_speakable,
            "audio_url": self.audio_url or "",
            "audio_segments": self._audio_segments_for_output(),
            "is_navigable": int(self.is_navigable or 0),
            "is_final": bool(self.is_final),
            "content": self.content or "",
            "payload": self.payload.__json__() if self.payload is not None else None,
        }
        if self.run_session_bid is not None:
            ret["run_session_bid"] = self.run_session_bid
        if self.run_event_seq is not None:
            ret["run_event_seq"] = int(self.run_event_seq)
        if self.change_type is not None:
            ret["change_type"] = self.change_type.value
        if self.target_element_bid:
            ret["target_element_bid"] = self.target_element_bid
        return ret


@register_schema_to_swagger
class AudioBackfillReadyDTO(BaseModel):
    """Represent the audio backfill ready API payload."""

    generated_block_bid: str = Field(
        ..., description="Generated block ready for persisted audio backfill"
    )
    element_bids: list[str] = Field(
        default_factory=list,
        description="Persisted final element identifiers in this generated block",
    )

    def __json__(self) -> dict:
        """Return audio-backfill readiness as JSON-compatible data."""
        return {
            "generated_block_bid": self.generated_block_bid,
            "element_bids": self.element_bids,
        }


@register_schema_to_swagger
class RunElementSSEMessageDTO(BaseModel):
    """Represent the run element SSE message API payload."""

    type: str = Field(..., description="Run event type")
    event_type: str = Field(..., description="Run event type mirror")
    code: int | None = Field(default=None, description="Optional business error code")
    generated_block_bid: str | None = Field(
        default=None, description="Source generated block identifier"
    )
    run_session_bid: str | None = Field(
        default=None, description="Run session business identifier"
    )
    run_event_seq: int | None = Field(default=None, description="Run event sequence")
    is_terminal: bool | None = Field(
        default=None,
        description="Whether this event marks the terminal end of the run stream",
    )
    content: (
        str
        | ElementDTO
        | VariableUpdateDTO
        | OutlineItemUpdateDTO
        | AudioSegmentDTO
        | AudioCompleteDTO
        | AudioBackfillReadyDTO
    ) = Field(..., description="Run event content")

    def __json__(self) -> dict:
        """Return the run element SSE message as JSON-compatible data."""
        ret = {
            "type": self.type,
            "event_type": self.event_type,
            "content": self.content.__json__()
            if isinstance(self.content, BaseModel)
            else self.content,
        }
        if self.code is not None:
            ret["code"] = self.code
        if self.generated_block_bid is not None:
            ret["generated_block_bid"] = self.generated_block_bid
        if self.run_session_bid is not None:
            ret["run_session_bid"] = self.run_session_bid
        if self.run_event_seq is not None:
            ret["run_event_seq"] = int(self.run_event_seq)
        if self.is_terminal is not None:
            ret["is_terminal"] = bool(self.is_terminal)
        return ret


@register_schema_to_swagger
class RunMarkdownFlowDTO(BaseModel):
    """Represent the run markdown flow API payload."""

    # Pydantic copies an empty private default for each event. A factory
    # makes it inspect the built-in list signature for every text delta.
    _mdflow_stream_parts: list[tuple[str, str, int]] = PrivateAttr(default=[])

    outline_bid: str = Field(..., description="outline id")
    generated_block_bid: str = Field(..., description="generated block id")
    type: GeneratedType = Field(..., description="generated type")
    content: (
        str
        | VariableUpdateDTO
        | OutlineItemUpdateDTO
        | AudioSegmentDTO
        | AudioCompleteDTO
    ) = Field(..., description="generated content")
    anchor_element_bid: str = Field(
        default="",
        description="Anchor element bid for ASK events",
    )
    interaction_question: str | None = Field(
        default=None,
        description="Question title carried by an interaction event",
    )

    def __init__(
        self,
        outline_bid: str,
        generated_block_bid: str,
        type: GeneratedType,  # noqa: A002 - serialized DTO field name
        content: str
        | VariableUpdateDTO
        | OutlineItemUpdateDTO
        | AudioSegmentDTO
        | AudioCompleteDTO,
        anchor_element_bid: str = "",
        interaction_question: str | None = None,
    ) -> None:
        """Build the MarkdownFlow execution payload."""
        super().__init__(
            outline_bid=outline_bid,
            generated_block_bid=generated_block_bid,
            type=type,
            content=content,
            anchor_element_bid=anchor_element_bid,
            interaction_question=interaction_question,
        )

    def set_mdflow_stream_parts(
        self, parts: list[tuple[str, str, int]] | None
    ) -> RunMarkdownFlowDTO:
        """Attach incremental MarkdownFlow stream parts."""
        normalized_parts: list[tuple[str, str, int]] = []
        for item in parts or []:
            if not isinstance(item, tuple) or len(item) != 3:
                continue
            content, stream_type, stream_number = item
            content_text = str(content or "")
            stream_type_text = str(stream_type or "")
            if not content_text or not stream_type_text:
                continue
            try:
                normalized_number = int(stream_number)
            except (TypeError, ValueError):
                continue
            normalized_parts.append((content_text, stream_type_text, normalized_number))
        self._mdflow_stream_parts = normalized_parts
        return self

    def get_mdflow_stream_parts(self) -> list[tuple[str, str, int]]:
        """Return attached MarkdownFlow stream parts."""
        return list(self._mdflow_stream_parts)

    def __json__(self) -> dict:
        """Return the MarkdownFlow execution payload as JSON-compatible data."""
        content = (
            self.content.__json__()
            if isinstance(self.content, BaseModel)
            else self.content
        )
        ret = {
            "outline_bid": self.outline_bid,
            "generated_block_bid": self.generated_block_bid,
            "type": self.type.value,
            "content": content,
        }
        if self.anchor_element_bid:
            ret["anchor_element_bid"] = self.anchor_element_bid
        if self.interaction_question is not None:
            ret["interaction_question"] = self.interaction_question
        return ret


class PlaygroundPreviewRequest(BaseModel):
    """Represent the playground preview request API payload."""

    content: str | None = Field(
        default=None, description="Markdown-Flow document content"
    )
    block_index: int = Field(..., description="Block index to preview")
    variables: dict[str, Any] | None = Field(
        default=None,
        description="Variables to replace inside Markdown-Flow document",
    )
    user_input: dict[str, list[str]] | None = Field(
        default=None, description="User input when previewing interaction blocks"
    )
    reload_generated_block_bid: str | None = Field(
        default=None,
        min_length=1,
        max_length=128,
        description="Debug turn to regenerate together with its following steps",
    )

    reload_element_bid: str | None = Field(
        default=None,
        min_length=1,
        max_length=128,
        description="Exact Debug interaction whose answer is being revised",
    )

    request_generation: int | None = Field(
        default=None,
        strict=True,
        ge=1,
        le=9007199254740991,
        description="Increasing client request generation within this Debug session",
    )

    def get_document(self) -> str:
        """Return the requested playground document."""
        return self.content or ""


@register_schema_to_swagger
class LearnElementRecordDTO(BaseModel):
    """Represent the learn element record API payload."""

    elements: list[ElementDTO] = Field(
        default_factory=list, description="Listen-mode final element snapshots"
    )
    events: list[RunElementSSEMessageDTO] | None = Field(
        default=None, description="Optional listen-mode event stream replay"
    )
    last_progress_updated_at: str | None = Field(
        default=None,
        description="Latest update time for the learner's progress on this lesson",
    )
    has_content_update_for_current_user: bool = Field(
        default=False,
        description="Whether the current lesson body differs from the active teaching baseline",
    )

    live_provider: Literal["openai", "google"] | None = None
    follow_up_mode: Literal["text", "live_voice", "disabled"] | None = Field(
        default=None,
        description="Follow-up mode of the retained teaching attempt when known",
    )
    outline_progress_updates: list[OutlineItemUpdateDTO] = Field(
        default_factory=list,
        description="Current outline progress reconciled when reopening completed history",
    )

    def __init__(
        self,
        elements: list[ElementDTO] | None = None,
        events: list[RunElementSSEMessageDTO] | None = None,
        last_progress_updated_at: str | None = None,
        has_content_update_for_current_user: bool = False,
        live_provider: Literal["openai", "google"] | None = None,
        follow_up_mode: Literal["text", "live_voice", "disabled"] | None = None,
        outline_progress_updates: list[OutlineItemUpdateDTO] | None = None,
    ) -> None:
        """Build the recorded learner-element payload."""
        super().__init__(
            elements=elements or [],
            events=events,
            last_progress_updated_at=last_progress_updated_at,
            has_content_update_for_current_user=has_content_update_for_current_user,
            follow_up_mode=follow_up_mode,
            live_provider=live_provider,
            outline_progress_updates=outline_progress_updates or [],
        )

    def __json__(self) -> dict:
        """Return the learner element record as JSON-compatible data."""
        ret = {
            "has_content_update_for_current_user": self.has_content_update_for_current_user,
            "elements": [
                item.__json__() if isinstance(item, BaseModel) else item
                for item in self.elements
            ],
        }
        if self.events is not None:
            ret["events"] = [
                item.__json__() if isinstance(item, BaseModel) else item
                for item in self.events
            ]
        if self.last_progress_updated_at is not None:
            ret["last_progress_updated_at"] = self.last_progress_updated_at
        if self.live_provider:
            ret["live_provider"] = self.live_provider
        if self.follow_up_mode is not None:
            ret["follow_up_mode"] = self.follow_up_mode
        if self.outline_progress_updates:
            ret["outline_progress_updates"] = [
                item.__json__() for item in self.outline_progress_updates
            ]
        return ret


@register_schema_to_swagger
class RunStatusDTO(BaseModel):
    """Represent the run status API payload."""

    is_running: bool = Field(..., description="is running")
    running_time: int = Field(..., description="running time")

    def __init__(
        self,
        is_running: bool,
        running_time: int,
    ) -> None:
        """Build the run status payload."""
        super().__init__(is_running=is_running, running_time=running_time)

    def __json__(self) -> dict:
        """Return the run status as JSON-compatible data."""
        return {
            "is_running": self.is_running,
            "running_time": self.running_time,
        }


@register_schema_to_swagger
class GeneratedInfoDTO(BaseModel):
    """Represent the generated info API payload."""

    position: int = Field(..., description="generated block position")
    outline_name: str = Field(..., description="outline item name")
    is_trial_lesson: bool = Field(
        ..., description="whether the outline item is a trial lesson"
    )

    def __init__(
        self,
        position: int,
        outline_name: str,
        is_trial_lesson: bool,
    ) -> None:
        """Build generated-outline metadata."""
        super().__init__(
            position=position,
            outline_name=outline_name,
            is_trial_lesson=is_trial_lesson,
        )

    def __json__(self) -> dict:
        """Return generated-outline metadata as JSON-compatible data."""
        return {
            "position": self.position,
            "outline_name": self.outline_name,
            "is_trial_lesson": self.is_trial_lesson,
        }
