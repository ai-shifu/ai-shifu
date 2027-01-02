"""Teach one lesson turn with the 2.0 engine, speaking the events 1.0 already produces.

This is the whole of a turn as the host sees it: pick up where the learner left off, decide what
this turn is a response to, run it, and hand back `RunMarkdownFlowDTO` events. What consumes those
-- persisting elements, TTS, the SSE frames -- is the existing 1.0 machinery, unchanged.

Three orderings here are not stylistic:

* **The session is saved before the turn's last event goes out.** The engine streams as it works,
  so a caller that forwarded a terminal event before the write leaves the learner believing a turn
  succeeded that the next request will not find -- answers, pending questions and the finished flag
  all revert.
* **Memory is staged, not committed, and staged before that save.** `stage_memory` writes through
  the profile writer without committing, and `save_agent_session` owns the transaction, so the two
  land together or not at all. A memory write that survived a failed session save would describe a
  learner who never said it.
* **The engine is given no memory store.** It runs on the bridge's producer thread, which has no
  app context and has no business doing synchronous database work. It emits `MemoryUpdated` and the
  host writes it here instead.

Nothing calls this yet: routing a lesson to it is the next change.
"""

from __future__ import annotations

import contextlib
import uuid
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from flaskr.api.markdownflow import (
    ContentDelta,
    ContinueTurn,
    ErrorEvent,
    InteractionRequest,
    InteractionResponseTurn,
    LessonPager,
    MemoryUpdated,
    MessageTurn,
    ScriptBundle,
    StartTurn,
    TurnDone,
    rebase_initial_script,
)
from flaskr.dao import db
from flaskr.dao.uow import app_context_scope, unit_of_work
from flaskr.i18n import _, translate_for_language
from flaskr.service.common.models import AppError
from flaskr.service.learn.agent.course_references import discard_course_references
from flaskr.service.learn.agent.deleted_memory import refresh_deleted_memory
from flaskr.service.learn.agent.echoed_memory import (
    EchoedMemoryFilter,
    strip_echoed_memory,
)
from flaskr.service.learn.agent.interaction_syntax import InteractionSyntaxFilter
from flaskr.service.learn.agent.legacy_protocol import (
    UnrepresentableInteractionError,
    render_narrated_interaction,
    translate,
)
from flaskr.service.learn.agent.lesson_record import (
    active_progress_record,
    apply_outline_progression,
    claim_for_writing,
    mark_lesson_finished,
    record_next_lesson_interaction,
    record_turn_content,
    retire_unused_block,
    stage_turn_block,
)
from flaskr.service.learn.agent.listen import LessonVoice
from flaskr.service.learn.agent.nickname import refresh_nickname
from flaskr.service.learn.agent.output_language import configure_output_language
from flaskr.service.learn.agent.rewind import (
    PendingAnswer,
    RewindPlan,
    RewindUnavailableError,
    checkpoint_of,
    restore,
    retire_abandoned_turns,
    stage_retirement,
    turn_record,
    validate_narrated_rewind,
    with_turn_interactions,
)
from flaskr.service.learn.agent.session_store import (
    StoredSessionUnusable,
    load_agent_session,
    save_agent_session,
    stage_lesson_attempt_source,
)
from flaskr.service.learn.agent.turn_liveness import hold_turn_liveness
from flaskr.service.learn.const import CONTEXT_INTERACTION_NEXT
from flaskr.service.learn.exceptions import DraftTurnAccessRevokedError
from flaskr.service.learn.learn_dtos import (
    GeneratedType,
    LearnStatus,
    OutlineItemUpdateDTO,
    RunMarkdownFlowDTO,
)
from flaskr.service.learn.learn_funcs import (
    get_current_lesson_outline,
    resolve_outline_progression,
)
from flaskr.service.learn.preview_permissions import require_shifu_preview_permission
from flaskr.service.memory.api import (
    MemoryUpdate,
    VariableMemoryUpdate,
    course_memory_deletion_state,
    is_course_reference,
    load_memory,
    stage_memory,
)
from flaskr.service.metering.consts import (
    BILL_USAGE_SCENE_DEBUG,
    BILL_USAGE_SCENE_LEARN,
    BILL_USAGE_SCENE_PREVIEW,
)
from flaskr.service.order.consts import (
    LEARN_STATUS_IN_PROGRESS,
    LEARN_STATUS_LOCKED,
    LEARN_STATUS_NOT_STARTED,
)
from flaskr.service.profile.api import SYS_USER_LANGUAGE, SYS_USER_NICKNAME
from flaskr.service.shifu.models import PublishedOutlineItem
from flaskr.util.uuid import generate_id

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable, Generator

    from flask import Flask
    from flaskr.api.markdownflow import Engine, Event, Session, TurnInput
    from flaskr.service.learn.agent.debug_session import DebugSessionStore
    from flaskr.service.learn.agent.langfuse_tracing import CourseTrace
    from flaskr.service.learn.agent.lesson_source import ResolvedLessonSource


def lesson_usage_scene(
    *, preview_mode: bool, debug_store: DebugSessionStore | None
) -> int:
    """Classify model and voice usage without changing how the lesson runs."""
    if debug_store is not None:
        return BILL_USAGE_SCENE_DEBUG
    return BILL_USAGE_SCENE_PREVIEW if preview_mode else BILL_USAGE_SCENE_LEARN


def learner_values(user_input: str | dict | None) -> list[str]:
    """Flatten what the browser sent into the values the learner chose or typed.

    Every lesson input arrives as a map, including free text: the study client normalises a plain
    string to `{"input": ["..."]}` before sending it. Values are kept apart rather than joined,
    because a multi-select answer is several of them and the engine matches each against the
    option it came from.
    """
    if isinstance(user_input, str):
        return [user_input] if user_input.strip() else []
    if not isinstance(user_input, dict):
        return []
    values: list[str] = []
    for value in user_input.values():
        if isinstance(value, list):
            values.extend(str(item) for item in value if item is not None)
        elif value is not None:
            values.append(str(value))
    return [value for value in values if value.strip()]


def _open_turn(
    app: Flask,
    *,
    user_bid: str,
    shifu_bid: str,
    outline_bid: str,
    generated_block_bid: str,
    position: int,
    lesson_version: ResolvedLessonSource | None = None,
) -> tuple[str, OutlineItemUpdateDTO | None]:
    """Settle where this turn's rows belong, before any of them are written.

    Committed here rather than with the turn, because the element rows the stream writes reference
    both of these while the turn is still running: the progress record is what history retrieval
    starts from, and the block is what the element pipeline reads that record off.
    """
    with app_context_scope(app), unit_of_work():
        if lesson_version is not None and lesson_version.progress_record_bid:
            record = claim_for_writing(
                user_bid=user_bid,
                shifu_bid=shifu_bid,
                outline_bid=outline_bid,
                progress_record_bid=lesson_version.progress_record_bid,
            )
            if record is None:
                raise _TurnDiscardedError
        else:
            record = active_progress_record(
                app, user_bid=user_bid, shifu_bid=shifu_bid, outline_bid=outline_bid
            )
        started = record.id is None or record.status in (
            LEARN_STATUS_NOT_STARTED,
            LEARN_STATUS_LOCKED,
        )
        if lesson_version is not None:
            if not lesson_version.progress_record_bid:
                db.session.flush()
                if (
                    claim_for_writing(
                        user_bid=user_bid,
                        shifu_bid=shifu_bid,
                        outline_bid=outline_bid,
                        progress_record_bid=record.progress_record_bid,
                    )
                    is None
                ):
                    raise _TurnDiscardedError
            if not stage_lesson_attempt_source(
                user_bid=user_bid,
                shifu_bid=shifu_bid,
                outline_bid=outline_bid,
                source=lesson_version.source,
            ):
                raise _TurnDiscardedError
        if started:
            record.status = LEARN_STATUS_IN_PROGRESS
        if record.id is not None:
            # A previous run of this attempt that died before saving left its block
            # behind; it never reached the session, so it leaves history now.
            retire_abandoned_turns(
                user_bid=user_bid,
                outline_bid=outline_bid,
                progress_record_bid=record.progress_record_bid,
            )
        stage_turn_block(
            user_bid=user_bid,
            shifu_bid=shifu_bid,
            outline_bid=outline_bid,
            progress_record_bid=record.progress_record_bid,
            generated_block_bid=generated_block_bid,
            position=position,
        )
        update = None
        if started:
            lesson = (
                lesson_version.outline
                if lesson_version is not None
                else _published_outline_for_progress(shifu_bid, outline_bid)
            )
            if lesson is not None:
                update = OutlineItemUpdateDTO(
                    outline_bid=outline_bid,
                    title=lesson.title or "",
                    status=LearnStatus.IN_PROGRESS,
                    has_children=False,
                )
        return record.progress_record_bid, update


def _published_outline_for_progress(
    shifu_bid: str, outline_bid: str
) -> PublishedOutlineItem | None:
    current = get_current_lesson_outline(
        shifu_bid=shifu_bid, outline_bid=outline_bid, preview_mode=False
    )
    if current is None:
        return None
    return PublishedOutlineItem.query.filter_by(
        id=current.id,
        shifu_bid=shifu_bid,
        outline_item_bid=outline_bid,
        deleted=0,
        hidden=0,
    ).first()


def _turn_input(
    session: Session, values: list[str], question_id: str | None = None
) -> TurnInput:
    """Decide what this turn is: a start, an answer, a remark, or simply carrying on.

    A session holding a pending interaction answers it, even with nothing: the engine refuses every
    other turn type while one is pending, so anything else ends the turn with an error and leaves
    the question unasked. An empty answer is not usable, which makes the engine ask it again --
    which is what a learner who pressed send on an empty box should see.

    On the first turn the learner's words join the opening prompt, because that is what the engine
    does with a `MessageTurn` there. Elsewhere, input with nothing pending is a remark to react to.
    """
    # Everything but an interaction answer is prose, so several values become one message the way
    # the 1.0 path joins them.
    text = ",".join(values)
    if not session.started:
        return MessageTurn(text=text) if text else StartTurn()
    if session.pending:
        if not any("![learner-image](" in value for value in values):
            return InteractionResponseTurn(id=question_id, values=list(values))
        from flaskr.service.learn.agent.image_answers import answer_with_images

        selected = next(
            (
                q
                for q in session.pending
                if question_id is None or q.tool_call_id == question_id
            ),
            None,
        )
        if selected is None:
            raise RewindUnavailableError
        answer = answer_with_images(selected.spec, list(values))
        return InteractionResponseTurn(
            id=question_id, values=answer.values, text=answer.text
        )
    if text:
        return MessageTurn(text=text)
    return ContinueTurn()


def _load_or_start(
    app: Flask,
    engine: Engine,
    *,
    user_bid: str,
    shifu_bid: str,
    outline_bid: str,
    script: str,
    teaching_brief: str = "",
    rewind: RewindPlan | None = None,
    debug_store: DebugSessionStore | None = None,
    preview_variables: dict[str, Any] | None = None,
    memory_generations: dict[str, int] | None = None,
    memory_deleted_keys: set[str] | None = None,
    use_learner_language: bool | None = None,
    on_session_loaded: Callable[[Session], None] | None = None,
    answer_target: PendingAnswer | None = None,
) -> tuple[Callable[[], Any], bool]:
    """Build the coroutine factory the bridge runs on its producer thread.

    Also says whether the stored lesson is already finished, which is known here and decides
    whether there is a turn to run at all.

    Reading happens out here because it needs the app context this thread has; the session itself
    is built in there, because everything the engine touches has to be created on the loop that
    will drive it.

    What the course knows about the learner is read on every turn rather than once at the start.
    The engine has no memory store to read it for itself, and a stored session carries only the
    snapshot taken when it was last saved, so an author editing a learner's profile would otherwise
    never reach the lesson already in progress.
    """
    script_edited = False
    if debug_store is not None:
        stored = debug_store.load(script=script)
        if stored is not None and stored.script.script != script:
            # Editor debug only: an author who edited the draft and answered expects the
            # rest of the lesson to follow the edited script (see follow_script_edits).
            stored.script = replace(stored.script, script=script)
            script_edited = True
    else:
        try:
            stored = load_agent_session(app, user_bid, outline_bid)
        except StoredSessionUnusable:
            # Written by code whose sessions this one cannot read. Starting over loses the
            # conversation, which is the point of comparing versions rather than parsing hopefully.
            stored = None
    if answer_target is not None:
        answer_target.validate(stored)
    if rewind is not None:
        if stored is None:
            # The rows say where to go back to, but there is no conversation to take back.
            raise RewindUnavailableError
        # Taken back before the turn is built, so the turn is whatever this state calls for: the
        # question the learner is now answering differently, or the turn being regenerated.
        validate_narrated_rewind(stored, rewind)
        restore(stored, rewind.checkpoint)
        if debug_store is not None:
            stored.user_memory = dict(rewind.checkpoint["user_memory"])
    if stored is not None and on_session_loaded is not None:
        on_session_loaded(stored)
    generations, deleted = (
        ({}, frozenset())
        if debug_store is not None
        else course_memory_deletion_state(user_bid, shifu_bid)
    )
    if memory_generations is not None:
        memory_generations.update(generations)
    if memory_deleted_keys is not None:
        memory_deleted_keys.update(deleted)
    user_memory = (
        dict(stored.user_memory)
        if debug_store is not None
        and stored is not None
        and (rewind is not None or preview_variables is None)
        else dict(preview_variables or {})
        if debug_store is not None
        else load_memory(
            app,
            user_bid,
            shifu_bid,
            include_course_variables=True,
            reference_text=(script, teaching_brief),
        ).as_variables()
    )
    user_memory = {k: v for k, v in user_memory.items() if not is_course_reference(k)}
    if use_learner_language is not None:
        user_memory = configure_output_language(
            engine,
            user_memory,
            enabled=use_learner_language,
            editor_debug=debug_store is not None,
        )
    # Give the model a localized way to address a learner with no nickname.
    # The fallback is presentation data and never changes the profile.
    if (
        SYS_USER_NICKNAME in user_memory
        and not str(user_memory[SYS_USER_NICKNAME] or "").strip()
    ):
        user_memory[SYS_USER_NICKNAME] = translate_for_language(
            "server.learn.defaultLearnerName",
            user_memory.get(SYS_USER_LANGUAGE) or "en-US",
        )

    async def make_session() -> Session:
        if stored is not None:
            discard_course_references(stored, teaching_brief=teaching_brief)
            if debug_store is None:
                refresh_nickname(stored, user_memory)
                # Deletion generations are permanent, so a key deleted once keeps one.
                # Refresh only deletions this session has not seen yet: an answer given
                # after a deletion must stay, while one given before it must go, even
                # when a later answer elsewhere has the same value.
                refreshed = frozenset(
                    key
                    for key, generation in generations.items()
                    if key in deleted
                    or stored.memory_generations.get(key) != generation
                )
                refresh_deleted_memory(stored, refreshed, current=user_memory)
                stored.memory_generations = dict(generations)
                # Answers are durable course values. Retain the answered marker,
                # but do not let its old session copy shadow another lesson's update.
                for key in stored.answered_memory_keys():
                    if key in user_memory:
                        stored.record_answer(key, user_memory[key])
            stored.user_memory = (
                {**stored.user_memory, **user_memory}
                if debug_store is not None
                else dict(user_memory)
            )
            # Keep engine context current without rewriting the initialized
            # conversation. Restart the session to apply a changed course prompt.
            stored.script = replace(stored.script, constraints=teaching_brief or None)
            if script_edited:
                # The model reads the script from the first user message, not from the
                # bundle, so the edited draft has to replace it there as well.
                rebased = rebase_initial_script(stored.messages, stored.script)
                if rebased is not None:
                    stored.messages = rebased
            return stored
        # `listen_mode=False` always. Listening is delivered by the host's spoken track, not by
        # the engine's own listen mode -- which we do not use, and which a session would keep
        # switched on for every later read-mode turn once it had been stored with it.
        # The brief travels with the script, not in the system prompt. The system prompt is
        # the engine's contract -- call the tool, never narrate, finish when done -- and author
        # text placed beside it carries the same authority: "don't ask questions, just teach"
        # would switch the tool protocol off. It is also the stable prefix every turn of every
        # lesson shares, so per-lesson text there costs the prefix cache. The engine already
        # has a slot for author-supplied rules that arrive as user content.
        # New sessions only: one already started keeps the form its first message was sent in.
        bundle = ScriptBundle(
            script=script, constraints=teaching_brief or None, parsed_controls=True
        )
        session = await engine.new_session(bundle, user_id=user_bid, listen_mode=False)
        session.user_memory = dict(user_memory)
        session.memory_generations = dict(generations)
        if on_session_loaded is not None:
            on_session_loaded(session)
        return session

    return make_session, bool(stored is not None and stored.finished)


def run_agent_lesson(
    app: Flask,
    *,
    engine: Engine,
    script: str,
    teaching_brief: str = "",
    content_revision: int | None = None,
    user_bid: str,
    shifu_bid: str,
    outline_bid: str,
    user_input: str | dict | None = None,
    listen: bool = False,
    preview_mode: bool = False,
    shifu_model: type | None = None,
    heartbeat_interval: float = 0.5,
    iter_turn: Callable[..., Any] | None = None,
    rewind: RewindPlan | None = None,
    debug_store: DebugSessionStore | None = None,
    preview_variables: dict[str, Any] | None = None,
    on_turn_opened: Callable[[str, str], None] | None = None,
    lesson_version: ResolvedLessonSource | None = None,
    use_learner_language: bool | None = None,
    tracing: CourseTrace | None = None,
    answer_target: PendingAnswer | None = None,
) -> Generator[RunMarkdownFlowDTO, None, TurnOutcome]:
    """Run one turn of a 2.0 lesson and yield the 1.0 events it produces.

    Returns how the turn ended (see `TurnOutcome`); the caller decides whether another follows.

    `on_turn_opened` binds host-owned usage to the opened progress record and
    block before session creation or any native model producer can run.

    `rewind` takes the lesson back to an earlier turn first (see `agent.rewind`): the session is
    restored, the turn runs from there, and the rows it supersedes are retired when it is written.

    `iter_turn` is injectable so a test can drive the turn without a thread; the default is the
    bridge, which runs the engine on its own loop and yields events as they arrive.

    `tracing` observes native events here, while committed outcomes are recorded only after
    persistence. Only the request's first automatic turn refines its request-level input.
    """
    from flaskr.api.markdownflow import iter_turn as bridge_iter_turn

    run_turn_on_thread = iter_turn or bridge_iter_turn
    session_observer = (
        tracing.prepare_turn(
            user_input=user_input,
            regenerate=rewind is not None,
            teaching_brief=teaching_brief,
            content_revision=content_revision,
        )
        if tracing is not None
        else None
    )

    memory_generations: dict[str, int] = {}
    memory_deleted_keys: set[str] = set()
    make_session, finished_already = _load_or_start(
        app,
        engine,
        user_bid=user_bid,
        shifu_bid=shifu_bid,
        outline_bid=outline_bid,
        script=script,
        teaching_brief=teaching_brief,
        rewind=rewind,
        debug_store=debug_store,
        preview_variables=preview_variables,
        memory_generations=memory_generations,
        memory_deleted_keys=memory_deleted_keys,
        use_learner_language=use_learner_language,
        on_session_loaded=session_observer,
        answer_target=answer_target,
    )
    # One turn is one generated block: TTS audio and element rows hang off this identifier, and a
    # turn is the smallest unit this engine produces that a learner sees as a whole.
    generated_block_bid = uuid.uuid4().hex
    if finished_already:
        # The browser asks for a turn every time the learner opens a lesson whose history does
        # not end on a question, a finished one included: it cannot tell the two apart. The
        # engine refuses to run a finished session and says so at once, and there is nothing to
        # write for that -- running it as a turn used to leave an empty block, an empty element
        # and the outline's rows behind on every visit. Nothing is sent either: a terminal event
        # yielded here is written down as an element of no block, while the stream's own closing
        # event, which it sends whenever a lesson's events end without one, is not.
        if tracing is not None:
            tracing.after_save(reason="finished", finished=True)
        return TurnOutcome(reason="finished", taught=False)
    # Regenerating content runs the turn again with the input it had; everything else, including
    # a question answered differently, runs with what the learner just sent.
    values = (
        rewind.replay_values
        if rewind is not None and rewind.replay_values is not None
        else learner_values(user_input)
    )
    # Resolved before the turn runs, and remembered: what it identifies is both where this turn's
    # elements will hang and the thing a reset marks, so a turn can tell afterwards whether the
    # lesson it started in is still the one it is finishing.
    # Ordinary draft and published lessons both anchor their elements and audio to
    # a durable block. Editor Debug uses only its own simulated attempt.
    liveness = contextlib.ExitStack()
    if debug_store is None:
        liveness.enter_context(hold_turn_liveness(app, generated_block_bid))
    with liveness:
        start_update = None
        if debug_store is not None:
            progress_record_bid = generate_id(app)
        else:
            try:
                progress_record_bid, start_update = _open_turn(
                    app,
                    user_bid=user_bid,
                    shifu_bid=shifu_bid,
                    outline_bid=outline_bid,
                    generated_block_bid=generated_block_bid,
                    position=0,
                    lesson_version=lesson_version,
                )
            except _TurnDiscardedError:
                if tracing is not None:
                    tracing.after_save(discarded=True)
                return TurnOutcome(reason=None, taught=False, discarded=True)
        session_holder: dict[str, Any] = {
            "rewind": rewind,
            "answer_target": answer_target,
            "content_revision": content_revision,
            "memory_generations": memory_generations,
        }

        def make_events() -> AsyncIterator[Event]:
            async def events() -> AsyncIterator[Event]:
                session = await make_session()
                session_holder["session"] = session
                # The state this turn starts from, kept on its block so the lesson can be taken back
                # to it later.
                checkpoint = checkpoint_of(session)
                if debug_store is not None:
                    checkpoint["user_memory"] = dict(session.user_memory)
                question_id = rewind.question_id if rewind else None
                siblings = set()
                if answer_target is not None:
                    question_id = answer_target.question_id
                    siblings = {
                        q.tool_call_id
                        for q in session.pending
                        if q.tool_call_id != question_id
                    }
                session_holder["turn_record"] = turn_record(
                    checkpoint, values, question_id=question_id
                )
                if debug_store is not None:
                    debug_store.save(
                        session,
                        generated_block_bid=generated_block_bid,
                        turn_record=session_holder["turn_record"],
                        rewind=rewind,
                    )
                deleted_policy = (
                    {"memory_deleted_keys": frozenset(memory_deleted_keys)}
                    if memory_deleted_keys
                    else {}
                )
                if (
                    deleted_policy
                    and rewind is not None
                    and rewind.replay_values is not None
                ):
                    deleted_policy["replaying_input"] = True
                async for event in engine.run_turn(
                    session, _turn_input(session, values, question_id), **deleted_policy
                ):
                    # The engine re-asks the next deferred question. Target-aware
                    # clients already have its original element and any draft.
                    if answer_target is not None and isinstance(
                        event, InteractionRequest
                    ):
                        if event.asked_before:
                            raise RewindUnavailableError
                        if event.id in siblings:
                            continue
                    yield event

            return events()

        voice = (
            LessonVoice(
                app,
                shifu_model=shifu_model,
                shifu_bid=shifu_bid,
                outline_bid=outline_bid,
                progress_record_bid=progress_record_bid,
                user_bid=user_bid,
                generated_block_bid=generated_block_bid,
                usage_scene=lesson_usage_scene(
                    preview_mode=preview_mode, debug_store=debug_store
                ),
                **(
                    {}
                    if lesson_version is None
                    else {"course_row_id": lesson_version.source.course_row_id}
                ),
            )
            if listen and progress_record_bid
            else None
        )
        # Every mode consumes the same typed elements. Only speech depends on listening; classroom
        # and reading still need the formatter to distinguish HTML and other visuals from prose.
        pager = LessonPager(clean_markers=True)
        try:
            if tracing is not None:
                tracing.bind_execution(progress_record_bid, generated_block_bid)
            if on_turn_opened is not None:
                on_turn_opened(progress_record_bid, generated_block_bid)
            requires_draft_permission = (
                lesson_version is not None and lesson_version.source.preview_mode
            )
            if start_update is not None:
                # The opening step has committed. Tell the directory before teaching so its
                # first-turn actions do not wait for completion or a page reload.
                if requires_draft_permission:
                    _require_draft_turn_permission(app, user_bid, shifu_bid)
                yield RunMarkdownFlowDTO(
                    outline_bid=outline_bid,
                    generated_block_bid="",
                    type=GeneratedType.OUTLINE_ITEM_UPDATE,
                    content=start_update,
                )
            turn = _stream_turn(
                app,
                run_turn_on_thread=run_turn_on_thread,
                voice=voice,
                pager=pager,
                make_events=make_events,
                session_holder=session_holder,
                user_bid=user_bid,
                shifu_bid=shifu_bid,
                outline_bid=outline_bid,
                preview_mode=preview_mode,
                progress_record_bid=progress_record_bid,
                generated_block_bid=generated_block_bid,
                heartbeat_interval=heartbeat_interval,
                debug_store=debug_store,
                requires_draft_permission=requires_draft_permission,
                tracing=tracing,
            )
            if not requires_draft_permission:
                return (yield from turn)
            with contextlib.closing(turn):
                while True:
                    try:
                        message = next(turn)
                    except StopIteration as done:
                        return done.value
                    _require_draft_turn_permission(app, user_bid, shifu_bid)
                    yield message
        except BaseException:
            # The turn died before it could record what it taught -- an engine error, or the learner
            # closing the page. The block reserved for it would otherwise stay behind as an empty
            # assistant turn. GeneratorExit is caught too: a disconnect is the common case.
            if debug_store is None:
                _retire_block(app, generated_block_bid=generated_block_bid)
            raise


def _require_draft_turn_permission(app: Flask, user_bid: str, shifu_bid: str) -> None:
    try:
        require_shifu_preview_permission(app, user_bid, shifu_bid)
    except AppError as error:
        raise DraftTurnAccessRevokedError(error.message, error.code) from error


def _retire_block(app: Flask, *, generated_block_bid: str) -> None:
    try:
        with app_context_scope(app), unit_of_work():
            retire_unused_block(generated_block_bid=generated_block_bid)
    except Exception:
        # Cleanup must not replace the failure that brought us here.
        app.logger.warning(
            "could not retire the unused block %s", generated_block_bid, exc_info=True
        )


def _on_this_page(
    events: object,
    *,
    pager: LessonPager,
    voice: LessonVoice | None,
) -> Generator[RunMarkdownFlowDTO, None, None]:
    """Classify translated lesson text before sending the following controls or boundary."""
    for event in events:
        if (
            getattr(event, "type", None) == GeneratedType.CONTENT
            and not event.get_mdflow_stream_parts()
        ):
            text = str(event.content or "")
            if text:
                yield from _pieces(
                    pager.add(text) + pager.flush(),
                    voice=voice,
                    outline_bid=event.outline_bid,
                    generated_block_bid=event.generated_block_bid,
                )
                continue
        yield event


def _question(
    event: InteractionRequest,
    *,
    pager: LessonPager,
    voice: LessonVoice | None,
    outline_bid: str,
    generated_block_bid: str,
    app: Flask,
    user_bid: str,
) -> Generator[RunMarkdownFlowDTO, None, None]:
    """Finish the preceding narration and deliver the question with its controls."""
    try:
        translated = translate(
            event, outline_bid=outline_bid, generated_block_bid=generated_block_bid
        )
    except UnrepresentableInteractionError:
        # The engine checks representability before asking. A saved question that no longer
        # renders must fail visibly rather than become unrelated lesson text.
        app.logger.warning(
            "interaction cannot be rendered as MarkdownFlow: user_bid=%s outline_bid=%s",
            user_bid,
            outline_bid,
            exc_info=True,
        )
        raise
    # Complete any buffered narration before finalising its audio and showing the controls.
    yield from _pieces(
        pager.start_block(),
        voice=voice,
        outline_bid=outline_bid,
        generated_block_bid=generated_block_bid,
    )
    if voice is not None:
        yield from voice.finish()
    yield RunMarkdownFlowDTO(
        outline_bid=outline_bid,
        generated_block_bid=generated_block_bid,
        type=GeneratedType.BREAK,
        content="",
    )
    yield from translated


def _narrated_question(
    span: str,
    *,
    voice: LessonVoice | None,
    outline_bid: str,
    generated_block_bid: str,
) -> Generator[RunMarkdownFlowDTO, None, None]:
    """Send a question the model wrote into its narration as the question it meant to be.

    Its original notation is preserved, with a localized hint added only when a text control
    lacks one. It arrives as the turn's question rather than as a line of prose.

    The engine did not ask, so no answer is pending for it and the learner's reply reaches the
    model as a remark to react to. That is a lesser wrong than a lesson that sprints past a
    question it has just put on the screen.

    Ordered as `_question` orders it: the text before it is already out, so its audio is finished
    and its block closed, and the question is written after both.
    """
    if voice is not None:
        yield from voice.finish()
    yield RunMarkdownFlowDTO(
        outline_bid=outline_bid,
        generated_block_bid=generated_block_bid,
        type=GeneratedType.BREAK,
        content="",
    )
    yield RunMarkdownFlowDTO(
        outline_bid=outline_bid,
        generated_block_bid=generated_block_bid,
        type=GeneratedType.INTERACTION,
        content=render_narrated_interaction(span),
    )


class _NarrationSyntax:
    """Apply narrated-interaction rules only to classified prose, preserving its identity."""

    def __init__(self, syntax: InteractionSyntaxFilter) -> None:
        """Keep the last prose identity for a suffix the syntax filter is holding."""
        self.syntax = syntax
        self._prose: tuple[str, int] | None = None

    def process(self, pieces: list[tuple[str, str, int]]) -> list[tuple[str, str, int]]:
        """Return typed pieces without reclassifying text after interaction removal."""
        out: list[tuple[str, str, int]] = []
        for content, stream_type, number in pieces:
            if stream_type not in {"text", "title"}:
                self.flush(out)
                out.append((content, stream_type, number))
                continue
            identity = (stream_type, number)
            if self._prose != identity:
                self.flush(out)
                self._prose = identity
            text = self.syntax.feed(content)
            if text:
                out.append((text, stream_type, number))
        return out

    def flush(
        self, pieces: list[tuple[str, str, int]] | None = None
    ) -> list[tuple[str, str, int]]:
        """Release a held suffix with the prose in this batch, preserving its identity."""
        out = [] if pieces is None else pieces
        text = self.syntax.flush()
        identity, self._prose = self._prose, None
        if text and identity is not None:
            stream_type, number = identity
            if out and out[-1][1:] == identity:
                out[-1] = (out[-1][0] + text, stream_type, number)
            else:
                out.append((text, stream_type, number))
        return out


def _prepared_lesson_text(text: str) -> str:
    """Project complete feedback through the same typed policy before committing it."""
    text = strip_echoed_memory(text)
    pager = LessonPager(clean_markers=True)
    narration = _NarrationSyntax(InteractionSyntaxFilter())
    pieces = narration.flush(narration.process(pager.add(text) + pager.flush()))
    return "".join(content for content, _, _ in pieces)


def _pieces(
    pieces: list[tuple[str, str, int]],
    *,
    voice: LessonVoice | None,
    outline_bid: str,
    generated_block_bid: str,
) -> Generator[RunMarkdownFlowDTO, None, None]:
    """Send formatted pieces the way a 1.0 lesson sends them: each typed and numbered, then spoken."""
    for content, stream_type, number in pieces:
        yield RunMarkdownFlowDTO(
            outline_bid=outline_bid,
            generated_block_bid=generated_block_bid,
            type=GeneratedType.CONTENT,
            content=content,
        ).set_mdflow_stream_parts([(content, stream_type, number)])
        if voice is not None:
            yield from voice.speak(
                content, stream_type=stream_type, stream_number=number
            )


def _outline_progression(
    app: Flask,
    *,
    user_bid: str,
    shifu_bid: str,
    outline_bid: str,
    progress_record_bid: str,
    preview_mode: bool,
) -> Generator[RunMarkdownFlowDTO, None, None]:
    """Report what the finished lesson changed in the outline, and write it down.

    A failure here is not allowed to take the lesson down with it. The learner has finished it and
    the turn is already saved; losing the outline update costs them a tick in the sidebar, while
    raising would cost them the end of the lesson.

    Nothing is reported that was not written. A reset that lands between the turn's commit and
    this one leaves no live record to complete, and the changes are dropped rather than recorded;
    telling the browser about them anyway would show a completion the database does not hold.
    """
    try:
        updates = resolve_outline_progression(
            app, shifu_bid=shifu_bid, outline_bid=outline_bid, preview_mode=preview_mode
        )
        if not updates:
            return
        applied = apply_outline_progression(
            app,
            user_bid=user_bid,
            shifu_bid=shifu_bid,
            outline_bid=outline_bid,
            progress_record_bid=progress_record_bid,
            updates=updates,
        )
    except Exception:
        app.logger.warning(
            "could not advance the outline: user_bid=%s outline_bid=%s",
            user_bid,
            outline_bid,
            exc_info=True,
        )
        return
    if not applied:
        return
    for update in updates:
        yield RunMarkdownFlowDTO(
            outline_bid=update.outline_bid,
            generated_block_bid="",
            type=GeneratedType.OUTLINE_ITEM_UPDATE,
            content=update,
        )
    next_lesson = next(
        (
            update
            for update in updates
            if update.outline_bid != outline_bid
            and update.status == LearnStatus.IN_PROGRESS
            and not update.has_children
        ),
        None,
    )
    if next_lesson is None:
        return
    button = f"?[{_('server.learn.nextChapterButton')}//{CONTEXT_INTERACTION_NEXT}]"
    try:
        block_bid = record_next_lesson_interaction(
            app,
            user_bid=user_bid,
            shifu_bid=shifu_bid,
            outline_bid=outline_bid,
            progress_record_bid=progress_record_bid,
            content=button,
        )
    except Exception:
        app.logger.warning(
            "could not record next lesson interaction: user_bid=%s outline_bid=%s",
            user_bid,
            outline_bid,
            exc_info=True,
        )
        return
    if block_bid:
        yield RunMarkdownFlowDTO(
            outline_bid=outline_bid,
            generated_block_bid=block_bid,
            type=GeneratedType.INTERACTION,
            content=button,
        )


def _stream_turn(
    app: Flask,
    *,
    run_turn_on_thread: Callable[..., Any],
    voice: LessonVoice | None,
    pager: LessonPager,
    make_events: Callable[[], Any],
    session_holder: dict[str, Any],
    user_bid: str,
    shifu_bid: str,
    outline_bid: str,
    preview_mode: bool,
    progress_record_bid: str,
    generated_block_bid: str,
    heartbeat_interval: float,
    debug_store: DebugSessionStore | None = None,
    tracing: CourseTrace | None = None,
    requires_draft_permission: bool = False,
) -> Generator[RunMarkdownFlowDTO, None, TurnOutcome]:
    """Stream one turn's events, translating and persisting as they arrive."""
    pending_memory: list[MemoryUpdated] = []
    question_ids: list[str] = []
    taught: list[str] = []
    persisted = False
    # A question the model typed into its narration instead of asking for one. Held aside while
    # the turn runs: what becomes of it depends on whether the model also called the tool.
    syntax = InteractionSyntaxFilter()
    narration = _NarrationSyntax(syntax)
    # The model's copy of the `<memory>` section it was given, written out instead of a
    # `remember` call. Input to the model, never lesson text.
    echoes = EchoedMemoryFilter()
    asked = False
    error_code = None
    error_type = None
    error_reason = None
    kept = True

    events = run_turn_on_thread(make_events, heartbeat_interval=heartbeat_interval)
    for event in tracing.observe(events) if tracing is not None else events:
        if isinstance(event, ContentDelta):
            session = session_holder.get("session")
            prepared = event.prepared_content if session is not None else None
            if not persisted and prepared is not None:
                # Streaming hosts may already have shown the prose. Commit the
                # complete text and pending correction before exposing the control
                # so a disconnect cannot restore the original answered question.
                prepared = _prepared_lesson_text(prepared)
                if debug_store is not None:
                    debug_store.save(
                        session,
                        generated_block_bid=generated_block_bid,
                        turn_record=session_holder.get("turn_record", ""),
                        rewind=session_holder.get("rewind"),
                        question_ids=question_ids
                        or [p.tool_call_id for p in session.pending],
                        course_updates=_debug_course_updates(pending_memory),
                    )
                    kept = True
                else:
                    kept = _persist(
                        app,
                        session,
                        memory=pending_memory,
                        user_bid=user_bid,
                        shifu_bid=shifu_bid,
                        outline_bid=outline_bid,
                        progress_record_bid=progress_record_bid,
                        generated_block_bid=generated_block_bid,
                        taught=prepared,
                        turn_record=session_holder.get("turn_record", ""),
                        question_ids=[p.tool_call_id for p in session.pending],
                        rewind=session_holder.get("rewind"),
                        memory_generations=session_holder.get("memory_generations"),
                        content_revision=session_holder.get("content_revision"),
                        requires_draft_permission=requires_draft_permission,
                    )
                if not kept:
                    if tracing is not None:
                        tracing.after_save(discarded=True)
                    return TurnOutcome(reason=None, taught=False, discarded=True)
                persisted = True
                pending_memory = []
                if tracing is not None:
                    tracing.after_save(session=session)
            if not event.text:
                continue
            pieces = narration.process(pager.add(echoes.feed(event.text)))
            taught.extend(content for content, _, _ in pieces)
            yield from _pieces(
                pieces,
                voice=voice,
                outline_bid=outline_bid,
                generated_block_bid=generated_block_bid,
            )
            continue

        if isinstance(event, ErrorEvent):
            error_code = event.code
            error_type = event.error_type
            error_reason = event.error_reason

        if isinstance(event, MemoryUpdated):
            # Held rather than written now: the turn may still fail, and a memory write that
            # outlived a failed session save would describe a learner who never said it.
            pending_memory.append(event)
            continue

        if isinstance(event, (InteractionRequest, TurnDone, ErrorEvent)):
            # A question or turn boundary ends the text before it. The formatter holds the
            # last line until it sees its end, and prose syntax may hold a fragment; released
            # only at the end of the turn, the lesson's closing sentence landed after the
            # question's controls, so the last thing in the learner's history was text rather
            # than the question -- and the browser, seeing no question to answer, asked the
            # lesson to continue with nothing.
            #
            # Tool events do not end content: a tag, code fence, or echoed memory block may
            # straddle one. Keep all filters and the formatter buffered across those events.
            echoed = (
                echoes.flush()
                if isinstance(event, (InteractionRequest, TurnDone))
                else ""
            )
            pieces = narration.process(pager.add(echoed) + pager.flush())
            narration.flush(pieces)
            taught.extend(content for content, _, _ in pieces)
            yield from _pieces(
                pieces,
                voice=voice,
                outline_bid=outline_bid,
                generated_block_bid=generated_block_bid,
            )
        if isinstance(event, InteractionRequest):
            # Finalise the narration before its interaction, so history ends with the pending
            # controls. The question title belongs to those controls rather than lesson text.
            asked = True
            for question_payload in _question(
                event,
                pager=pager,
                voice=voice,
                outline_bid=outline_bid,
                generated_block_bid=generated_block_bid,
                app=app,
                user_bid=user_bid,
            ):
                if question_payload.type == GeneratedType.INTERACTION:
                    question_ids.append(event.id)
                yield question_payload
            continue

        # Only a `TurnDone` ends a turn. An `ErrorEvent` may not: a blank answer to a pending
        # question emits one and then re-asks the question and ends the turn properly, so treating
        # it as terminal would write the turn twice and stage its block twice.
        if isinstance(event, TurnDone):
            session_holder["reason"] = event.reason
        if isinstance(event, TurnDone) and voice is not None:
            # Whatever is still mid-synthesis when the text runs out, which is usually the last
            # sentence of the turn.
            yield from voice.finish()

        if isinstance(event, TurnDone) and not persisted:
            session = session_holder.get("session")
            if session is not None:
                persisted = True
                if debug_store is not None:
                    debug_store.save(
                        session,
                        generated_block_bid=generated_block_bid,
                        turn_record=session_holder.get("turn_record", ""),
                        rewind=session_holder.get("rewind"),
                        question_ids=question_ids,
                        course_updates=_debug_course_updates(pending_memory),
                    )
                    kept = True
                else:
                    kept = _persist(
                        app,
                        session,
                        memory=pending_memory,
                        user_bid=user_bid,
                        shifu_bid=shifu_bid,
                        outline_bid=outline_bid,
                        progress_record_bid=progress_record_bid,
                        generated_block_bid=generated_block_bid,
                        taught="".join(taught),
                        turn_record=session_holder.get("turn_record", ""),
                        question_ids=question_ids,
                        rewind=session_holder.get("rewind"),
                        memory_generations=session_holder.get("memory_generations"),
                        content_revision=session_holder.get("content_revision"),
                        requires_draft_permission=requires_draft_permission,
                    )
                pending_memory = []
                if tracing is not None:
                    tracing.after_save(
                        session=session, reason=event.reason, discarded=not kept
                    )
                if not kept:
                    # A reset or rewind refused this save. Stop before the boundary is
                    # translated: the element adapter finalizes the turn's elements on
                    # it, and nothing of a discarded turn may be written. The caller ends
                    # the stream quietly and does not carry the lesson on from here.
                    return TurnOutcome(
                        reason=event.reason,
                        taught=bool("".join(taught).strip()),
                        discarded=True,
                    )
                if session.finished and kept and debug_store is None:
                    # Before the terminal event, because the browser stops reading the stream on
                    # it. These are the only thing that ticks the lesson off in the outline, ends
                    # the chapter it belonged to, and hands the learner on to what is next -- and
                    # the only thing that tells the page the lesson is over, without which it
                    # goes on asking for a continuation that does not exist.
                    yield from _outline_progression(
                        app,
                        user_bid=user_bid,
                        shifu_bid=shifu_bid,
                        outline_bid=outline_bid,
                        progress_record_bid=progress_record_bid,
                        preview_mode=preview_mode,
                    )

        finished = bool(getattr(session_holder.get("session"), "finished", False))
        if isinstance(event, TurnDone) and not asked and not finished and syntax.spans:
            # The model typed a question rather than asking for one. Sent before the event that
            # ends the turn, so it is the last thing written: a turn ending on text is the host's
            # signal to carry on, and carrying on would run the lesson past the question the
            # learner is still reading.
            #
            # Not on a lesson the model has just finished. The engine refuses a turn on a
            # finished session, so the question could never be answered, and the lesson is over
            # in any case -- a question typed on the way out is not one to put to the learner.
            # Only the last span is asked: a turn holds one question, and it is the one the
            # narration ends on.
            yield from _narrated_question(
                syntax.spans[-1],
                voice=voice,
                outline_bid=outline_bid,
                generated_block_bid=generated_block_bid,
            )
            # The engine ended the turn out of content, but the learner has a question in front
            # of them all the same, and a caller carrying the lesson on from an "end" would run it
            # past that question before they could answer.
            session_holder["reason"] = "interaction"

        if isinstance(event, TurnDone) and tracing is not None:
            tracing.after_save(
                reason=session_holder.get("reason"),
                finished=finished,
                discarded=not kept,
            )
        try:
            yield from _on_this_page(
                translate(
                    event,
                    outline_bid=outline_bid,
                    generated_block_bid=generated_block_bid,
                ),
                pager=pager,
                voice=voice,
            )
        except UnrepresentableInteractionError:
            app.logger.warning(
                "interaction cannot be rendered as MarkdownFlow: user_bid=%s outline_bid=%s",
                user_bid,
                outline_bid,
                exc_info=True,
            )
            raise

    # A turn can end without a `TurnDone`: the engine emits a bare `ErrorEvent` and returns for
    # the failures it cannot continue past. What the turn produced still has to be written, or the
    # learner replays an exchange that already happened.
    if not persisted:
        # A turn that died has no `TurnDone`, so nothing above will have asked what the model
        # typed. Putting it back as text loses nothing: it is what the model wrote, and the
        # learner is being shown a failure rather than a question either way.
        pieces = narration.process(pager.add(echoes.flush()) + pager.flush())
        narration.flush(pieces)
        # A failed turn has no interaction to promote these spans into: retain its source.
        restored = "".join(syntax.spans)
        if restored:
            pieces.extend(pager.add(restored) + pager.flush())
        taught.extend(content for content, _, _ in pieces)
        yield from _pieces(
            pieces,
            voice=voice,
            outline_bid=outline_bid,
            generated_block_bid=generated_block_bid,
        )
    if voice is not None and not persisted:
        # Speech buffered when the turn died would otherwise never reach the learner, while the
        # synthesis already submitted carries on with nowhere to go.
        yield from voice.finish()
    session = session_holder.get("session")
    discarded = False
    if not persisted and session is not None:
        target = session_holder.get("answer_target")
        if (
            target is not None
            and not session.pending
            and not "".join(taught).strip()
            and not question_ids
        ):
            # A failed final answer is retryable when the learner saw nothing.
            # The engine may have cleared its answers after producing output
            # filtered by the host. A partial answer still has pending siblings.
            _retire_block(app, generated_block_bid=generated_block_bid)
        elif debug_store is not None:
            debug_store.save(
                session,
                generated_block_bid=generated_block_bid,
                turn_record=session_holder.get("turn_record", ""),
                rewind=session_holder.get("rewind"),
                question_ids=question_ids,
            )
        else:
            discarded = not _persist(
                app,
                session,
                memory=pending_memory,
                user_bid=user_bid,
                shifu_bid=shifu_bid,
                outline_bid=outline_bid,
                progress_record_bid=progress_record_bid,
                generated_block_bid=generated_block_bid,
                taught="".join(taught),
                turn_record=session_holder.get("turn_record", ""),
                question_ids=question_ids,
                rewind=session_holder.get("rewind"),
                memory_generations=session_holder.get("memory_generations"),
                content_revision=session_holder.get("content_revision"),
                requires_draft_permission=requires_draft_permission,
            )

    if tracing is not None and session_holder.get("reason") is None:
        tracing.after_save(discarded=discarded)
    return TurnOutcome(
        reason=session_holder.get("reason"),
        taught=bool("".join(taught).strip()),
        error_code=error_code,
        error_type=error_type,
        error_reason=error_reason,
        discarded=discarded,
    )


@dataclass(frozen=True)
class TurnOutcome:
    """How a turn ended, for the caller that decides whether the lesson goes on.

    `reason` is the engine's: "interaction" (waiting on the learner), "finished", "end" (out of
    content for this turn, the lesson not over), or None when the turn died. `taught` says whether
    the turn put any text in front of the learner. `discarded` says a reset rejected its save.
    """

    reason: str | None
    taught: bool
    error_code: str | None = None
    error_type: str | None = None
    error_reason: str | None = None
    discarded: bool = False


class _TurnDiscardedError(Exception):
    """The lesson was reset while this turn ran, so nothing it produced may be written."""


def _is_durable_memory_update(update: MemoryUpdated) -> bool:
    return update.scope == "user" or update.source == "interaction"


def _debug_course_updates(memory: list[MemoryUpdated]) -> dict[str, str]:
    """Keep the last cross-lesson write per key, excluding lesson working notes."""
    return {
        update.key: "" if update.value is None else str(update.value)
        for update in memory
        if _is_durable_memory_update(update) and not is_course_reference(update.key)
    }


def _persist(
    app: Flask,
    session: Session,
    *,
    memory: list[MemoryUpdated],
    user_bid: str,
    shifu_bid: str,
    outline_bid: str,
    progress_record_bid: str,
    generated_block_bid: str,
    taught: str,
    turn_record: str = "",
    rewind: RewindPlan | None = None,
    memory_generations: dict[str, int] | None = None,
    question_ids: list[str] | None = None,
    content_revision: int | None = None,
    requires_draft_permission: bool = False,
) -> bool:
    """Write what the turn produced, memory first so it commits with the session.

    `stage_memory` stages without committing and `save_agent_session` owns the transaction, so the
    two land together. Ordering them the other way would commit the session and leave the memory
    staged for whoever commits next.

    Returns whether the turn was kept. A lesson reset while the turn ran discards it, and the
    caller has to know: the outline changes that follow a finished lesson would otherwise be
    applied on behalf of a turn that wrote nothing, putting back the completion the learner had
    just cleared and carrying them past the lesson they had asked to take again.
    """

    def stage_everything() -> None:
        """Everything this turn writes, inside the session's own transaction.

        The claim comes first and holds a lock until the transaction commits, so a reset either
        happens before it -- and this turn writes nothing -- or after, when it can see the session
        and clear it. Staging anything ahead of that check would leave it in the session for
        whoever commits next, a write from a turn that was meant to be discarded.
        """
        record = claim_for_writing(
            user_bid=user_bid,
            shifu_bid=shifu_bid,
            outline_bid=outline_bid,
            progress_record_bid=progress_record_bid,
        )
        if record is None:
            raise _TurnDiscardedError
        if requires_draft_permission:
            _require_draft_turn_permission(app, user_bid, shifu_bid)

        # Session-scoped facts stay in the session, which `save_agent_session` serializes. Writing
        # them to the profile would leak a turn's working notes into preview and Ask
        # prompts, and outlive the session that made sense of them. The `remember` tool defaults to
        # session scope, so this is the common case, not the rare one.
        #
        # Persist eligible answers in course memory so later lessons can use
        # them when the author describes the earlier answer they need.
        durable = [update for update in memory if _is_durable_memory_update(update)]
        for update in durable:
            if is_course_reference(update.key):
                session.memory.pop(update.key, None)
                session.user_memory.pop(update.key, None)
        durable = [update for update in durable if not is_course_reference(update.key)]
        if durable and memory_generations is not None:
            current, deleted = course_memory_deletion_state(
                user_bid, shifu_bid, lock=True
            )
            durable = [
                update
                for update in durable
                if current.get(update.key, 0) == memory_generations.get(update.key, 0)
                and not (
                    update.key in deleted
                    and rewind is not None
                    and rewind.replay_values is not None
                )
            ]
        if durable:
            stage_memory(
                app,
                user_bid,
                shifu_bid,
                MemoryUpdate(
                    variables=[
                        VariableMemoryUpdate(
                            key=update.key,
                            value="" if update.value is None else str(update.value),
                        )
                        for update in durable
                    ]
                ),
            )
        if rewind is not None:
            # With the session it restored, or not at all: rows retired by a turn that was
            # then discarded would leave history ending where the session does not.
            stage_retirement(rewind, user_bid=user_bid, outline_bid=outline_bid)
        record_turn_content(
            generated_block_bid=generated_block_bid,
            content=taught,
            turn_record=with_turn_interactions(
                turn_record, session=session, question_ids=question_ids or []
            ),
        )
        if session.finished:
            mark_lesson_finished(record)
        # A rewind does not reopen a lesson already completed. Going back to answer
        # differently is revisiting it, and the completion was earned: reopening only this
        # record would also leave its chapter completed and the next lesson started, ahead of
        # a lesson that says it is unfinished -- which is why the outline never reopens a
        # finished lesson either (see `apply_outline_progression`).

    try:
        save_agent_session(
            app,
            session,
            user_bid=user_bid,
            shifu_bid=shifu_bid,
            outline_item_bid=outline_bid,
            stage=stage_everything,
            content_revision=content_revision,
        )
    except _TurnDiscardedError:
        app.logger.info(
            "discarding a turn whose lesson was reset while it ran: "
            "user_bid=%s outline_bid=%s",
            user_bid,
            outline_bid,
        )
        return False
    return True
