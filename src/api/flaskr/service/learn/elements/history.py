"""Read persisted listen-mode element history."""

from __future__ import annotations

from collections import OrderedDict
from typing import TYPE_CHECKING, Any

from flaskr.api.dictation import get_dictation_model
from flaskr.service.learn.agent.interaction_history import project_interaction_inputs
from flaskr.service.learn.const import CONTEXT_INTERACTION_NEXT
from flaskr.service.learn.elements.legacy_record_builder import (
    LegacyLearnRecord,
    build_legacy_record_for_progress,
)
from flaskr.service.learn.elements.rows import (
    _element_from_row,
    _event_from_row,
    _normalize_record_element,
)
from flaskr.service.learn.learn_dtos import (
    BlockType,
    ElementAudioDTO,
    ElementDTO,
    ElementPayloadDTO,
    ElementType,
    GeneratedType,
    LearnElementRecordDTO,
    RunElementSSEMessageDTO,
)
from flaskr.service.learn.models import (
    LearnGeneratedBlock,
    LearnGeneratedElement,
    LearnProgressRecord,
)
from flaskr.service.learn.progress_ordering import progress_record_rank
from flaskr.service.order.consts import LEARN_STATUS_COMPLETED, LEARN_STATUS_RESET
from flaskr.service.shifu.consts import (
    BLOCK_TYPE_MDANSWER_VALUE,
    BLOCK_TYPE_MDASK_VALUE,
    BLOCK_TYPE_MDINTERACTION_VALUE,
)
from flaskr.service.tts.models import AUDIO_STATUS_COMPLETED, LearnGeneratedAudio
from flaskr.service.tts.subtitle_utils import normalize_subtitle_cues
from flaskr.util.datetime import to_utc_iso
from sqlalchemy import and_, or_
from sqlalchemy.orm import load_only

if TYPE_CHECKING:
    from collections.abc import Callable

    from flask import Flask


def _load_interaction_user_input_by_block_bid(
    rows: list[LearnGeneratedElement],
    *,
    repeated_controls: dict[str, dict[str, str]] | None = None,
) -> dict[str, str]:
    interaction_block_bids = {
        row.generated_block_bid or ""
        for row in rows
        if row.event_type == "element"
        and str(row.element_type or "") == ElementType.INTERACTION.value
        and (row.generated_block_bid or "")
    }
    if not interaction_block_bids:
        return {}

    # Only an interaction block's generated content is the learner's answer. A 2.0 turn keeps its
    # question in the content block that holds what the turn taught; read as an answer, that
    # text pre-filled the question and was submitted as the learner's choice.
    interaction_blocks = (
        LearnGeneratedBlock.query.filter(
            LearnGeneratedBlock.generated_block_bid.in_(list(interaction_block_bids)),
            LearnGeneratedBlock.type == BLOCK_TYPE_MDINTERACTION_VALUE,
            LearnGeneratedBlock.deleted == 0,
            LearnGeneratedBlock.status == 1,
        )
        .order_by(LearnGeneratedBlock.id.asc())
        .all()
    )
    interaction_user_input_by_block_bid: dict[str, str] = {}
    for interaction_block in interaction_blocks:
        interaction_user_input_by_block_bid[
            interaction_block.generated_block_bid or ""
        ] = str(interaction_block.generated_content or "")
    # MDF 2.0 stores submitted values on the following turn, together with the
    # exact pending control. Scope the look-ahead to the same learner and attempt.
    scopes = {
        (row.user_bid, row.shifu_bid, row.outline_item_bid, row.progress_record_bid)
        for row in rows
        if row.generated_block_bid in interaction_block_bids and row.progress_record_bid
    }
    missing_progress = {
        (row.user_bid, row.shifu_bid, row.outline_item_bid, row.generated_block_bid)
        for row in rows
        if row.generated_block_bid in interaction_block_bids
        and not row.progress_record_bid
    }
    if missing_progress:
        owned_blocks = LearnGeneratedBlock.query.filter(
            or_(
                *[
                    and_(
                        LearnGeneratedBlock.user_bid == user,
                        LearnGeneratedBlock.shifu_bid == course,
                        LearnGeneratedBlock.outline_item_bid == lesson,
                        LearnGeneratedBlock.generated_block_bid == bid,
                    )
                    for user, course, lesson, bid in sorted(missing_progress)
                ]
            ),
            LearnGeneratedBlock.deleted == 0,
            LearnGeneratedBlock.status == 1,
        ).options(
            load_only(
                LearnGeneratedBlock.user_bid,
                LearnGeneratedBlock.shifu_bid,
                LearnGeneratedBlock.outline_item_bid,
                LearnGeneratedBlock.progress_record_bid,
            )
        )
        scopes.update(
            (
                block.user_bid,
                block.shifu_bid,
                block.outline_item_bid,
                block.progress_record_bid,
            )
            for block in owned_blocks
            if block.progress_record_bid
        )
    if scopes:
        turn_blocks = (
            LearnGeneratedBlock.query.filter(
                or_(
                    *[
                        and_(
                            LearnGeneratedBlock.user_bid == user,
                            LearnGeneratedBlock.shifu_bid == course,
                            LearnGeneratedBlock.outline_item_bid == lesson,
                            LearnGeneratedBlock.progress_record_bid == progress,
                        )
                        for user, course, lesson, progress in sorted(scopes)
                    ]
                ),
                LearnGeneratedBlock.type.notin_(
                    [BLOCK_TYPE_MDASK_VALUE, BLOCK_TYPE_MDANSWER_VALUE]
                ),
                LearnGeneratedBlock.deleted == 0,
                LearnGeneratedBlock.status == 1,
            )
            .options(
                load_only(
                    LearnGeneratedBlock.generated_block_bid,
                    LearnGeneratedBlock.user_bid,
                    LearnGeneratedBlock.shifu_bid,
                    LearnGeneratedBlock.outline_item_bid,
                    LearnGeneratedBlock.progress_record_bid,
                    LearnGeneratedBlock.block_content_conf,
                    LearnGeneratedBlock.position,
                )
            )
            .order_by(LearnGeneratedBlock.position.asc(), LearnGeneratedBlock.id.asc())
            .all()
        )
        interaction_user_input_by_block_bid.update(
            project_interaction_inputs(
                turn_blocks, rows, repeated_controls=repeated_controls
            )
        )
    return interaction_user_input_by_block_bid


def _historical_user_input(row: LearnGeneratedElement, inputs: dict[str, str]) -> str:
    """Prefer the 2.0 interaction element; legacy answers belong to their own block."""
    return inputs.get(
        row.element_bid or "",
        inputs.get(
            row.target_element_bid or "", inputs.get(row.generated_block_bid or "", "")
        ),
    )


def load_attempt_interaction_aliases(
    anchor: LearnGeneratedElement,
) -> tuple[list[LearnGeneratedElement], dict[str, str]]:
    """Match reissued questions within a single saved attempt."""
    rows = LearnGeneratedElement.query.filter_by(
        progress_record_bid=anchor.progress_record_bid,
        user_bid=anchor.user_bid,
        shifu_bid=anchor.shifu_bid,
        outline_item_bid=anchor.outline_item_bid,
        event_type="element",
        element_type=ElementType.INTERACTION.value,
        deleted=0,
        status=1,
    ).all()
    aliases: dict[str, dict[str, str]] = {}
    _load_interaction_user_input_by_block_bid(rows, repeated_controls=aliases)
    return rows, aliases.get(anchor.progress_record_bid, {})


def is_teaching_dictation_anchor(row: LearnGeneratedElement) -> bool:
    """Recognize stored teaching elements, including final lesson controls."""
    if row.role == "ui":
        return row.element_type == ElementType.INTERACTION.value and bool(row.is_final)
    return row.role == "teacher" and row.element_type not in {
        ElementType.ASK.value,
        ElementType.ANSWER.value,
    }


def is_pending_lesson_answer(anchor: LearnGeneratedElement) -> bool:
    """Check that the retained lesson has not advanced past this answer."""
    scope = {
        "progress_record_bid": anchor.progress_record_bid,
        "shifu_bid": anchor.shifu_bid,
        "outline_item_bid": anchor.outline_item_bid,
        "user_bid": anchor.user_bid,
        "deleted": 0,
        "status": 1,
    }
    latest = (
        LearnGeneratedBlock.query.filter_by(**scope)
        .filter(
            LearnGeneratedBlock.type.notin_(
                [BLOCK_TYPE_MDASK_VALUE, BLOCK_TYPE_MDANSWER_VALUE]
            ),
        )
        .order_by(LearnGeneratedBlock.position.desc(), LearnGeneratedBlock.id.desc())
        .first()
    )
    if latest is None:
        if anchor.generated_block_bid:
            return False
        # Older standalone element history still has an ordered teaching position.
        current = (
            LearnGeneratedElement.query.with_entities(LearnGeneratedElement.id)
            .filter_by(**scope, role="teacher", event_type="element")
            .filter(
                LearnGeneratedElement.element_type.notin_(
                    [ElementType.ASK.value, ElementType.ANSWER.value]
                )
            )
            .order_by(
                LearnGeneratedElement.sequence_number.desc(),
                LearnGeneratedElement.run_event_seq.desc(),
                LearnGeneratedElement.id.desc(),
            )
            .first()
        )
        return current is not None and current.id == anchor.id
    if latest.type == BLOCK_TYPE_MDINTERACTION_VALUE:
        return (
            latest.generated_block_bid == anchor.generated_block_bid
            and not (latest.generated_content or "").strip()
        )
    if latest.generated_block_bid == anchor.generated_block_bid:
        return True

    # Reloaded history keeps the first element ID for a question that is
    # reissued. Require a proven alias on the latest turn in this attempt.
    controls, aliases = load_attempt_interaction_aliases(anchor)
    anchor_bid = anchor.target_element_bid or anchor.element_bid
    original_bid = aliases.get(anchor_bid, anchor_bid)
    return any(
        row.generated_block_bid == latest.generated_block_bid
        and is_teaching_dictation_anchor(row)
        and row.is_final
        and aliases.get(row.target_element_bid or row.element_bid) == original_bid
        for row in controls
    )


def _load_progress_bid_by_generated_block_bid(
    progress_record_bids: list[str],
) -> tuple[dict[str, str], dict[str, list[LearnGeneratedBlock]]]:
    if not progress_record_bids:
        return {}, {}

    blocks = (
        LearnGeneratedBlock.query.filter(
            LearnGeneratedBlock.progress_record_bid.in_(progress_record_bids),
            LearnGeneratedBlock.deleted == 0,
            LearnGeneratedBlock.status == 1,
        )
        .order_by(
            LearnGeneratedBlock.progress_record_bid.asc(),
            LearnGeneratedBlock.position.asc(),
            LearnGeneratedBlock.id.asc(),
        )
        .all()
    )
    progress_bid_by_generated_block_bid: dict[str, str] = {}
    active_blocks_by_progress_bid: dict[str, list[LearnGeneratedBlock]] = {}
    for block in blocks:
        generated_block_bid = block.generated_block_bid or ""
        progress_record_bid = block.progress_record_bid or ""
        if not progress_record_bid:
            continue
        active_blocks_by_progress_bid.setdefault(progress_record_bid, []).append(block)
        if generated_block_bid:
            progress_bid_by_generated_block_bid[generated_block_bid] = (
                progress_record_bid
            )
    return progress_bid_by_generated_block_bid, active_blocks_by_progress_bid


def _build_final_elements_from_rows(
    rows: list[LearnGeneratedElement],
    *,
    interaction_user_input_by_block_bid: dict[str, str],
    include_non_navigable: bool = False,
) -> tuple[list[ElementDTO], list[RunElementSSEMessageDTO] | None]:
    if not rows:
        return [], [] if include_non_navigable else None

    sorted_rows = sorted(
        rows,
        key=lambda row: (
            int(getattr(row, "sequence_number", 0) or 0),
            int(getattr(row, "run_event_seq", 0) or 0),
            int(getattr(row, "id", 0) or 0),
        ),
    )
    latest_by_bid: OrderedDict[str, ElementDTO] = OrderedDict()
    for row in sorted_rows:
        if row.event_type != "element" or not row.element_bid:
            continue
        dto = _element_from_row(
            row,
            interaction_user_input=_historical_user_input(
                row, interaction_user_input_by_block_bid
            ),
        )
        if not dto.is_new and dto.target_element_bid:
            if dto.target_element_bid in latest_by_bid:
                latest_by_bid[dto.target_element_bid].apply_patch(dto)
                continue
            dto.element_bid = dto.target_element_bid
            dto.target_element_bid = None
            dto.is_new = True
        latest_by_bid[dto.element_bid] = dto

    events = None
    if include_non_navigable:
        events = [
            _event_from_row(
                row,
                interaction_user_input=_historical_user_input(
                    row, interaction_user_input_by_block_bid
                ),
            )
            for row in sorted_rows
            if row.event_type != GeneratedType.AUDIO_COMPLETE.value
        ]

    final_elements = _enrich_elements_with_persisted_audio(
        [_normalize_record_element(element) for element in latest_by_bid.values()]
    )
    return (
        final_elements,
        events,
    )


def _load_latest_audio_by_block_position(
    generated_block_bids: list[str],
) -> dict[tuple[str, int], LearnGeneratedAudio]:
    normalized_block_bids = [str(block_bid or "") for block_bid in generated_block_bids]
    normalized_block_bids = [
        block_bid for block_bid in normalized_block_bids if block_bid
    ]
    if not normalized_block_bids:
        return {}

    audio_records = (
        LearnGeneratedAudio.query.filter(
            LearnGeneratedAudio.generated_block_bid.in_(normalized_block_bids),
            LearnGeneratedAudio.status == AUDIO_STATUS_COMPLETED,
            LearnGeneratedAudio.deleted == 0,
        )
        .order_by(
            LearnGeneratedAudio.generated_block_bid.asc(),
            LearnGeneratedAudio.position.asc(),
            LearnGeneratedAudio.id.desc(),
        )
        .all()
    )
    latest_by_block_position: dict[tuple[str, int], LearnGeneratedAudio] = {}
    for audio_record in audio_records:
        block_bid = str(audio_record.generated_block_bid or "")
        position = int(getattr(audio_record, "position", 0) or 0)
        key = (block_bid, position)
        if key in latest_by_block_position:
            continue
        if not audio_record.oss_url:
            continue
        latest_by_block_position[key] = audio_record
    return latest_by_block_position


def _explicit_payload_audio_position(
    payload_audio: ElementAudioDTO | None,
) -> int | None:
    if payload_audio is None:
        return None

    position = int(getattr(payload_audio, "position", 0) or 0)
    has_complete_audio = bool(
        (getattr(payload_audio, "audio_url", "") or "").strip()
        or (getattr(payload_audio, "audio_bid", "") or "").strip()
        or int(getattr(payload_audio, "duration_ms", 0) or 0) > 0
        or getattr(payload_audio, "subtitle_cues", None)
    )
    if has_complete_audio or position != 0:
        return position
    return None


def _build_implicit_audio_position_by_element(
    elements: list[ElementDTO],
    *,
    available_positions_by_block: dict[str, list[int]],
) -> dict[int, int]:
    speakable_elements_by_block: dict[str, list[ElementDTO]] = {}
    for element in elements:
        block_bid = str(element.generated_block_bid or "")
        if not block_bid or not element.is_speakable:
            continue
        speakable_elements_by_block.setdefault(block_bid, []).append(element)

    position_by_element_id: dict[int, int] = {}
    for block_bid, speakable_elements in speakable_elements_by_block.items():
        available_positions = available_positions_by_block.get(block_bid, [])
        if not available_positions:
            continue

        used_positions: set[int] = set()
        for element in speakable_elements:
            payload = element.payload or ElementPayloadDTO()
            explicit_position = _explicit_payload_audio_position(payload.audio)
            if (
                explicit_position is None
                or explicit_position not in available_positions
            ):
                continue
            position_by_element_id[id(element)] = explicit_position
            used_positions.add(explicit_position)

        fallback_elements: list[ElementDTO] = []
        for index, element in enumerate(speakable_elements):
            element_identity = id(element)
            if element_identity in position_by_element_id:
                continue

            preferred_position = index if index in available_positions else None
            if (
                preferred_position is not None
                and preferred_position not in used_positions
            ):
                position_by_element_id[element_identity] = preferred_position
                used_positions.add(preferred_position)
                continue
            fallback_elements.append(element)

        for element in fallback_elements:
            element_identity = id(element)
            if element_identity in position_by_element_id:
                continue
            fallback_position = next(
                (
                    position
                    for position in available_positions
                    if position not in used_positions
                ),
                None,
            )
            if fallback_position is not None:
                position_by_element_id[element_identity] = fallback_position
                used_positions.add(fallback_position)

    return position_by_element_id


def _enrich_elements_with_persisted_audio(
    elements: list[ElementDTO],
) -> list[ElementDTO]:
    generated_block_bids = {
        str(element.generated_block_bid or "")
        for element in elements
        if element.generated_block_bid
    }
    latest_audio_by_key = _load_latest_audio_by_block_position(
        list(generated_block_bids)
    )
    if not latest_audio_by_key:
        return elements

    available_positions_by_block: dict[str, list[int]] = {}
    for block_bid, position in latest_audio_by_key:
        available_positions_by_block.setdefault(block_bid, []).append(position)
    available_positions_by_block = {
        block_bid: sorted(set(positions))
        for block_bid, positions in available_positions_by_block.items()
    }
    implicit_position_by_element_id = _build_implicit_audio_position_by_element(
        elements,
        available_positions_by_block=available_positions_by_block,
    )

    for element in elements:
        block_bid = str(element.generated_block_bid or "")
        if not block_bid:
            continue

        payload = element.payload or ElementPayloadDTO()
        payload_audio = payload.audio
        should_enrich = bool(
            payload_audio is not None or element.is_speakable or element.audio_url
        )
        if not should_enrich:
            continue

        resolved_position: int | None = None
        explicit_position = _explicit_payload_audio_position(payload_audio)
        if explicit_position is not None:
            resolved_position = explicit_position
        else:
            available_positions = available_positions_by_block.get(block_bid, [])
            if element.is_speakable:
                resolved_position = implicit_position_by_element_id.get(id(element))
            elif len(available_positions) == 1:
                resolved_position = int(available_positions[0])
            elif element.audio_url and 0 in available_positions:
                resolved_position = 0

        if resolved_position is None:
            continue

        audio_record = latest_audio_by_key.get((block_bid, resolved_position))
        if audio_record is None:
            continue

        payload.audio = ElementAudioDTO(
            audio_url=audio_record.oss_url or "",
            audio_bid=audio_record.audio_bid or "",
            duration_ms=int(audio_record.duration_ms or 0),
            position=resolved_position,
            subtitle_cues=normalize_subtitle_cues(
                getattr(audio_record, "subtitle_cues", None)
            ),
        )
        element.payload = payload
        element.audio_url = audio_record.oss_url or element.audio_url

    return elements


def _query_element_rows(
    *,
    user_bid: str,
    shifu_bid: str,
    outline_bid: str,
    progress_record_bids: list[str],
) -> tuple[
    list[LearnGeneratedElement],
    dict[str, str],
    dict[str, list[LearnGeneratedBlock]],
]:
    (
        progress_bid_by_generated_block_bid,
        active_blocks_by_progress_bid,
    ) = _load_progress_bid_by_generated_block_bid(progress_record_bids)
    relevant_generated_block_bids = list(progress_bid_by_generated_block_bid.keys())
    progress_row_filter = LearnGeneratedElement.progress_record_bid.in_(
        progress_record_bids
    )
    if relevant_generated_block_bids:
        progress_row_filter = or_(
            progress_row_filter,
            and_(
                or_(
                    LearnGeneratedElement.progress_record_bid == "",
                    LearnGeneratedElement.progress_record_bid.is_(None),
                ),
                LearnGeneratedElement.generated_block_bid.in_(
                    relevant_generated_block_bids
                ),
            ),
        )
    rows = (
        LearnGeneratedElement.query.filter(
            LearnGeneratedElement.user_bid == user_bid,
            LearnGeneratedElement.shifu_bid == shifu_bid,
            LearnGeneratedElement.outline_item_bid == outline_bid,
            progress_row_filter,
            LearnGeneratedElement.deleted == 0,
            LearnGeneratedElement.status == 1,
        )
        .order_by(
            LearnGeneratedElement.sequence_number.asc(),
            LearnGeneratedElement.run_event_seq.asc(),
            LearnGeneratedElement.id.asc(),
        )
        .all()
    )
    active_generated_block_bids = set(progress_bid_by_generated_block_bid.keys())
    if active_generated_block_bids:
        rows = [
            row
            for row in rows
            if not (row.generated_block_bid or "")
            or (row.generated_block_bid or "") in active_generated_block_bids
        ]
    return rows, progress_bid_by_generated_block_bid, active_blocks_by_progress_bid


def get_final_elements_for_generated_block(
    *,
    generated_block_bid: str,
    user_bid: str = "",
    shifu_bid: str = "",
    include_non_navigable: bool = False,
) -> list[ElementDTO]:
    """Return final elements for generated block."""
    if not generated_block_bid:
        return []

    filters = [
        LearnGeneratedElement.generated_block_bid == generated_block_bid,
        LearnGeneratedElement.event_type == "element",
        LearnGeneratedElement.deleted == 0,
        LearnGeneratedElement.status == 1,
    ]
    if user_bid:
        filters.append(LearnGeneratedElement.user_bid == user_bid)
    if shifu_bid:
        filters.append(LearnGeneratedElement.shifu_bid == shifu_bid)

    rows = (
        LearnGeneratedElement.query.filter(*filters)
        .order_by(
            LearnGeneratedElement.sequence_number.asc(),
            LearnGeneratedElement.run_event_seq.asc(),
            LearnGeneratedElement.id.asc(),
        )
        .all()
    )
    if not rows:
        return []

    interaction_user_input_by_block_bid = _load_interaction_user_input_by_block_bid(
        rows
    )
    final_elements, _ = _build_final_elements_from_rows(
        rows,
        interaction_user_input_by_block_bid=interaction_user_input_by_block_bid,
        include_non_navigable=include_non_navigable,
    )
    return final_elements


def _dedupe_progress_records_by_block_position(
    progress_records: list[LearnProgressRecord],
) -> list[LearnProgressRecord]:
    latest_by_key: dict[tuple[str, str], LearnProgressRecord] = {}
    for progress_record in progress_records:
        if progress_record is None:
            continue
        block_position = getattr(progress_record, "block_position", None)
        if block_position is None:
            key = ("bid", str(progress_record.progress_record_bid or ""))
        else:
            key = ("position", str(int(block_position)))
        current = latest_by_key.get(key)
        if current is None or progress_record_rank(
            progress_record
        ) >= progress_record_rank(current):
            latest_by_key[key] = progress_record
    return sorted(
        latest_by_key.values(),
        key=lambda item: (
            int(getattr(item, "block_position", 0) or 0),
            int(item.id or 0),
        ),
    )


def _group_elements_by_generated_block_bid(
    elements: list[ElementDTO],
) -> OrderedDict[str, list[ElementDTO]]:
    grouped: OrderedDict[str, list[ElementDTO]] = OrderedDict()
    for index, element in enumerate(elements):
        group_key = element.generated_block_bid or f"__ungrouped__:{index}"
        grouped.setdefault(group_key, []).append(element)
    return grouped


def _merge_ask_elements_after_anchor(
    elements: list[ElementDTO],
) -> list[ElementDTO]:
    ask_by_anchor_bid: dict[str, list[ElementDTO]] = {}
    ordered_non_ask_elements: list[ElementDTO] = []

    for element in elements:
        payload = element.payload or ElementPayloadDTO()
        anchor_element_bid = (payload.anchor_element_bid or "").strip()
        if (
            element.element_type in {ElementType.ASK, ElementType.ANSWER}
            and anchor_element_bid
        ):
            ask_by_anchor_bid.setdefault(anchor_element_bid, []).append(element)
            continue
        ordered_non_ask_elements.append(element)

    if not ask_by_anchor_bid:
        return elements

    merged_elements: list[ElementDTO] = []
    appended_element_ids: set[int] = set()

    for element in ordered_non_ask_elements:
        merged_elements.append(element)
        appended_element_ids.add(id(element))
        anchor_element_bid = element.element_bid or ""
        for ask_element in ask_by_anchor_bid.get(anchor_element_bid, []):
            merged_elements.append(ask_element)
            appended_element_ids.add(id(ask_element))

    for element in elements:
        if id(element) in appended_element_ids:
            continue
        merged_elements.append(element)

    return merged_elements


def _attach_ask_history_to_anchor_payload(
    elements: list[ElementDTO],
) -> list[ElementDTO]:
    ask_history_by_anchor_bid: dict[str, list[dict[str, Any]]] = {}

    for element in elements:
        payload = element.payload or ElementPayloadDTO()
        anchor_element_bid = (payload.anchor_element_bid or "").strip()
        if (
            element.element_type not in {ElementType.ASK, ElementType.ANSWER}
            or not anchor_element_bid
        ):
            continue

        ask_history_by_anchor_bid.setdefault(anchor_element_bid, []).append(
            {
                "role": (
                    "student" if element.element_type == ElementType.ASK else "teacher"
                ),
                "content": element.content_text or "",
                "generated_block_bid": element.generated_block_bid or "",
            }
        )

    if not ask_history_by_anchor_bid:
        return elements

    for element in elements:
        anchor_asks = ask_history_by_anchor_bid.get(element.element_bid or "")
        if not anchor_asks:
            continue
        payload = element.payload or ElementPayloadDTO()
        payload.asks = anchor_asks
        element.payload = payload

    return elements


def _remap_ask_anchor(element: ElementDTO, aliases: dict[str, str]) -> None:
    if element.element_type not in {ElementType.ASK, ElementType.ANSWER}:
        return
    if element.payload and element.payload.anchor_element_bid in aliases:
        element.payload.anchor_element_bid = aliases[element.payload.anchor_element_bid]


def _merge_progress_elements(
    *,
    progress_records: list[LearnProgressRecord],
    rows: list[LearnGeneratedElement],
    progress_bid_by_generated_block_bid: dict[str, str],
    active_blocks_by_progress_bid: dict[str, list[LearnGeneratedBlock]],
    user_bid: str,
    shifu_bid: str,
    outline_bid: str,
    include_non_navigable: bool,
    build_record_from_legacy: Callable[[LegacyLearnRecord], LearnElementRecordDTO],
    build_legacy_record_for_progress_fn: Callable[..., LegacyLearnRecord],
) -> tuple[list[ElementDTO], list[RunElementSSEMessageDTO] | None]:
    rows_by_progress: dict[str, list[LearnGeneratedElement]] = {}
    for row in rows:
        progress_bid = (
            row.progress_record_bid
            or progress_bid_by_generated_block_bid.get(
                row.generated_block_bid or "", ""
            )
        )
        if not progress_bid:
            continue
        rows_by_progress.setdefault(progress_bid, []).append(row)

    repeated_controls: dict[str, dict[str, str]] = {}
    interaction_user_input_by_block_bid = _load_interaction_user_input_by_block_bid(
        rows, repeated_controls=repeated_controls
    )

    collected_elements: list[ElementDTO] = []
    collected_events: list[RunElementSSEMessageDTO] | None = (
        [] if include_non_navigable else None
    )
    for progress_record in progress_records:
        progress_bid = progress_record.progress_record_bid or ""
        progress_rows = rows_by_progress.get(progress_bid, [])
        active_blocks = active_blocks_by_progress_bid.get(str(progress_bid), [])
        aliases = repeated_controls.get(progress_bid, {})
        persisted_elements, persisted_events = _build_final_elements_from_rows(
            [
                row
                for row in progress_rows
                if row.element_type != ElementType.INTERACTION.value
                or (row.target_element_bid or row.element_bid) not in aliases
            ],
            interaction_user_input_by_block_bid=interaction_user_input_by_block_bid,
            include_non_navigable=include_non_navigable,
        )
        for element in persisted_elements:
            _remap_ask_anchor(element, aliases)
        for event in persisted_events or ():
            if isinstance(event.content, ElementDTO):
                _remap_ask_anchor(event.content, aliases)
        persisted_block_bids = {
            row.generated_block_bid or ""
            for row in progress_rows
            if row.event_type == "element" and (row.generated_block_bid or "")
        }

        legacy_record = build_legacy_record_for_progress_fn(
            progress_record,
            user_bid=user_bid,
            shifu_bid=shifu_bid,
            outline_bid=outline_bid,
            include_like_status=False,
            dedupe_blocks_by_bid=True,
            dedupe_audio_by_block_position=True,
            skip_empty_content=True,
        )
        block_order_by_generated_block_bid = {
            str(block.generated_block_bid or ""): index
            for index, block in enumerate(active_blocks)
            if str(block.generated_block_bid or "")
        }
        next_block_order = len(block_order_by_generated_block_bid)
        for record in legacy_record.records:
            record_block_bid = str(record.generated_block_bid or "")
            if (
                record_block_bid
                and record_block_bid not in block_order_by_generated_block_bid
            ):
                block_order_by_generated_block_bid[record_block_bid] = next_block_order
                next_block_order += 1
        legacy_records = [
            record
            for record in legacy_record.records
            if (record.generated_block_bid or "") not in persisted_block_bids
        ]
        legacy_elements: list[ElementDTO] = []
        if legacy_records:
            built_record = build_record_from_legacy(
                LegacyLearnRecord(records=legacy_records)
            )
            legacy_elements = [
                _normalize_record_element(element) for element in built_record.elements
            ]
            if include_non_navigable and collected_events is not None:
                for event in built_record.events or []:
                    collected_events.append(event)

        persisted_groups = _group_elements_by_generated_block_bid(
            list(persisted_elements)
        )
        legacy_groups = _group_elements_by_generated_block_bid(legacy_elements)
        source_group_order: dict[str, int] = {}
        for group_key in list(persisted_groups.keys()) + list(legacy_groups.keys()):
            if group_key not in source_group_order:
                source_group_order[group_key] = len(source_group_order)

        merged_elements: list[ElementDTO] = []
        ordered_group_keys = list(source_group_order.keys())
        ordered_group_keys.sort(
            key=lambda group_key: (
                0 if group_key in block_order_by_generated_block_bid else 1,
                block_order_by_generated_block_bid.get(group_key, 0),
                source_group_order[group_key],
            )
        )
        for group_key in ordered_group_keys:
            merged_elements.extend(persisted_groups.get(group_key, []))
            merged_elements.extend(legacy_groups.get(group_key, []))
        # Defer Ask history assembly to a global pass below so that an
        # ask whose progress_record_bid differs from its anchor's (a common
        # outcome when the main run had not yet committed and the ask session
        # created its own LearnProgressRecord under MVCC isolation) can still
        # locate its anchor across progress boundaries.
        collected_elements.extend(merged_elements)
        if include_non_navigable and collected_events is not None:
            for event in persisted_events or []:
                collected_events.append(event)

    collected_elements = _attach_ask_history_to_anchor_payload(collected_elements)
    collected_elements = _merge_ask_elements_after_anchor(collected_elements)
    return collected_elements, collected_events


def get_listen_element_record(
    *,
    app: Flask,
    shifu_bid: str,
    outline_bid: str,
    user_bid: str,
    include_non_navigable: bool = False,
    build_record_from_legacy: Callable[[LegacyLearnRecord], LearnElementRecordDTO],
    load_fallback_record: Callable[[str | None], LegacyLearnRecord],
    build_legacy_record_for_progress_fn: Callable[
        ..., LegacyLearnRecord
    ] = build_legacy_record_for_progress,
) -> LearnElementRecordDTO:
    """Return listen element record."""
    dictation = get_dictation_model(app) is not None
    progress_records = (
        LearnProgressRecord.query.filter(
            LearnProgressRecord.user_bid == user_bid,
            LearnProgressRecord.shifu_bid == shifu_bid,
            LearnProgressRecord.outline_item_bid == outline_bid,
            LearnProgressRecord.deleted == 0,
            LearnProgressRecord.status != LEARN_STATUS_RESET,
        )
        .order_by(LearnProgressRecord.id.asc())
        .all()
    )
    latest_progress_updated_at_dt = None
    for progress_record in progress_records:
        updated_at = getattr(progress_record, "updated_at", None)
        if updated_at is None:
            continue
        if (
            latest_progress_updated_at_dt is None
            or updated_at > latest_progress_updated_at_dt
        ):
            latest_progress_updated_at_dt = updated_at
    latest_progress_updated_at = to_utc_iso(latest_progress_updated_at_dt)
    progress_records = _dedupe_progress_records_by_block_position(progress_records)
    latest_progress = max(progress_records, key=progress_record_rank, default=None)
    progress_record_bids = [
        pr.progress_record_bid for pr in progress_records if pr.progress_record_bid
    ]

    if progress_record_bids:
        rows, progress_bid_map, active_blocks_by_progress_bid = _query_element_rows(
            user_bid=user_bid,
            shifu_bid=shifu_bid,
            outline_bid=outline_bid,
            progress_record_bids=progress_record_bids,
        )
        collected_elements, collected_events = _merge_progress_elements(
            progress_records=progress_records,
            rows=rows,
            progress_bid_by_generated_block_bid=progress_bid_map,
            active_blocks_by_progress_bid=active_blocks_by_progress_bid,
            user_bid=user_bid,
            shifu_bid=shifu_bid,
            outline_bid=outline_bid,
            include_non_navigable=include_non_navigable,
            build_record_from_legacy=build_record_from_legacy,
            build_legacy_record_for_progress_fn=build_legacy_record_for_progress_fn,
        )
        if collected_elements:
            # Only the active attempt can navigate. The legacy builder also checks the current
            # outline, so a hidden or removed successor invalidates even a persisted control.
            navigation_records = (
                [
                    record
                    for record in load_fallback_record(
                        latest_progress.progress_record_bid
                    ).records
                    if record.block_type == BlockType.INTERACTION
                    and CONTEXT_INTERACTION_NEXT in record.content
                ]
                if latest_progress is not None
                and latest_progress.status == LEARN_STATUS_COMPLETED
                else []
            )
            valid_navigation_bids = {
                record.generated_block_bid for record in navigation_records
            }
            # Merged history can include other attempts and synthetic controls.
            active_anchor_bids = (
                {
                    bid
                    for row in rows
                    if latest_progress is not None
                    and row.progress_record_bid == latest_progress.progress_record_bid
                    and row.event_type == "element"
                    and is_teaching_dictation_anchor(row)
                    for bid in (row.element_bid, row.target_element_bid)
                    if bid
                }
                if dictation
                else set()
            )
            has_current_navigation = False
            current_elements: list[ElementDTO] = []
            for element in collected_elements:
                if dictation:
                    element.is_dictation_anchor = (
                        element.element_bid in active_anchor_bids
                    )
                is_navigation = (
                    element.element_type == ElementType.INTERACTION
                    and CONTEXT_INTERACTION_NEXT in element.content
                )
                if not is_navigation:
                    current_elements.append(element)
                elif (
                    element.generated_block_bid in valid_navigation_bids
                    and not has_current_navigation
                ):
                    current_elements.append(element)
                    has_current_navigation = True
            if navigation_records and not has_current_navigation:
                navigation = build_record_from_legacy(
                    LegacyLearnRecord(records=navigation_records[:1])
                )
                for element in navigation.elements:
                    normalized = _normalize_record_element(element)
                    if dictation:
                        normalized.is_dictation_anchor = False
                    current_elements.append(normalized)
            return LearnElementRecordDTO(
                elements=current_elements,
                events=collected_events,
                last_progress_updated_at=latest_progress_updated_at,
            )

    built_record = build_record_from_legacy(
        load_fallback_record(
            latest_progress.progress_record_bid if latest_progress is not None else None
        )
    )
    elements = [_normalize_record_element(element) for element in built_record.elements]
    if dictation:
        for element in elements:
            element.is_dictation_anchor = False
    return LearnElementRecordDTO(
        elements=elements,
        events=built_record.events,
        last_progress_updated_at=latest_progress_updated_at,
    )
