"""Typed MCP tools mapped to current course and analytics services."""

import base64
import inspect
import json
from collections.abc import Callable
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal

from flask import Flask, current_app, g
from flaskr.dao.uow import unit_of_work
from flaskr.service.check_risk.api import check_text_with_risk_control
from flaskr.service.common.image_upload_limit import (
    IMAGE_UPLOAD_MAX_BYTES,
    reserve_image_upload,
)
from flaskr.service.creator_analytics.api import run_credit_detail, run_dsl
from flaskr.service.shifu import shifu_draft_funcs as drafts
from flaskr.service.shifu import shifu_mdflow_funcs as lessons
from flaskr.service.shifu import shifu_outline_funcs as outlines
from flaskr.service.shifu.course_activity import load_course_activity_map
from flaskr.service.shifu.funcs import shifu_permission_verification, upload_file
from flaskr.service.shifu.models import DraftShifu, PublishedShifu
from flaskr.service.shifu.outline_write_lock import lock_shifu_for_outline_write
from flaskr.service.shifu.shifu_history_manager import (
    get_shifu_draft_meta,
)
from flaskr.service.shifu.shifu_import_export_funcs import export_shifu
from flaskr.service.shifu.shifu_publish_funcs import publish_shifu_draft
from pydantic import BaseModel, ConfigDict, Field, create_model
from werkzeug.datastructures import FileStorage

from .oauth import site

LESSON_REVISION_UNAVAILABLE = "lesson_revision_unavailable"
REVISION_CONFLICT = "revision_conflict"
TTS_CONFIGURATION_UNAVAILABLE = "tts_configuration_unavailable"
IMAGE_TOO_LARGE = "image_too_large"


class ToolError(Exception):
    """Indicate a recoverable error with the requested course action."""

    def __init__(self, code: str) -> None:
        """Store the internal error code separately from exception diagnostics."""
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Tool:
    """Bind a discoverable schema and the permission required by its handler."""

    handler: Callable
    inputs: type[BaseModel]
    scope: str
    permission: str | None


TOOLS: dict[str, Tool] = {}
ID = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")]
Title = Annotated[str, Field(min_length=1, max_length=100)]
Revision = Annotated[int, Field(ge=0)]


def tool(scope: str, permission: str | None = None) -> Callable:
    """Derive discovery schemas and runtime validation from the same signatures."""

    def register(fn: Callable) -> Callable:
        fields = {
            p.name: (
                p.annotation,
                ... if p.default is inspect.Parameter.empty else p.default,
            )
            for p in inspect.signature(fn).parameters.values()
        }
        inputs = create_model(
            fn.__name__ + "_inputs",
            __config__=ConfigDict(extra="forbid", strict=True),
            **fields,
        )
        TOOLS[fn.__name__] = Tool(fn, inputs, scope, permission)
        return fn

    return register


def app() -> Flask:
    """Resolve the concrete Flask app for the current execution context."""
    return current_app._get_current_object()


def user() -> str:
    """Resolve identity exclusively from the validated grant."""
    return g.course_mcp_user


def check_permission(bid: str, permission: str) -> None:
    """Apply the same course permission as the HTTP authoring route."""
    if not shifu_permission_verification(app(), user(), bid, permission):
        msg = "course_permission_denied"
        raise ToolError(msg)


def check_revision(bid: str, revision: int | None) -> None:
    """Lock a course before comparing its baseline and writing changes."""
    lock_shifu_for_outline_write(bid)
    if (
        revision is not None
        and get_shifu_draft_meta(app(), bid, for_update=True).get("revision")
        != revision
    ):
        raise ToolError(REVISION_CONFLICT)


@tool("courses:read")
def list_courses(
    page_index: Annotated[int, Field(ge=1)] = 1,
    page_size: Annotated[int, Field(ge=1, le=100)] = 20,
    archived: bool = False,
) -> dict:
    """List one page of the connected creator's visible courses, including shared courses."""
    page = drafts.get_shifu_draft_list(
        app(), user(), page_index, page_size, is_favorite=False, archived=archived
    )
    rows = page.model_dump()
    ids = [row["bid"] for row in rows["data"]]
    if ids:
        published = (
            PublishedShifu.query.filter(
                PublishedShifu.shifu_bid.in_(ids), PublishedShifu.deleted == 0
            )
            .order_by(PublishedShifu.id)
            .all()
        )
        titles = {row.shifu_bid: row.title for row in published}
        latest = (
            DraftShifu.query.filter(
                DraftShifu.shifu_bid.in_(ids), DraftShifu.deleted == 0
            )
            .order_by(DraftShifu.id)
            .all()
        )
        activity = load_course_activity_map(
            list({row.shifu_bid: row for row in latest}.values()),
            [],
            include_published_outline=False,
        )
        for row in rows["data"]:
            row.update(
                draft_title=row["name"],
                published_title=titles.get(row["bid"]),
                updated_at=activity.get(row["bid"], {}).get("updated_at"),
            )
    return rows


@tool("courses:read")
def find_courses(keyword: Annotated[str, Field(min_length=2, max_length=160)]) -> list:
    """Find courses by current draft or published title, across every visible page."""
    needle = keyword.replace(" ", "").lower()
    if len(needle) < 2:
        msg = "keyword_too_short"
        raise ToolError(msg)
    found = []
    index = 1
    while True:
        page = list_courses(index, 100)
        found.extend(
            row
            for row in page["data"]
            if any(
                needle in (row[k] or "").replace(" ", "").lower()
                for k in ("draft_title", "published_title")
            )
        )
        if index >= page["page_count"] or not page["data"]:
            return found
        index += 1


@tool("courses:read", "view")
def get_course(shifu_bid: ID) -> dict:
    """Read draft details, outline and current revision."""
    return {
        "detail": drafts.get_shifu_draft_info(app(), user(), shifu_bid, site(app())),
        "outlines": outlines.get_outline_tree(app(), user(), shifu_bid),
        "metadata": get_shifu_draft_meta(app(), shifu_bid),
    }


@tool("courses:read", "view")
def get_lesson(shifu_bid: ID, outline_bid: ID) -> dict:
    """Read the current MarkdownFlow content and edit baseline."""
    return {
        "lesson": lessons.get_shifu_mdflow(app(), shifu_bid, outline_bid),
        "metadata": get_shifu_draft_meta(app(), shifu_bid, outline_bid),
    }


@tool("courses:read", "view")
def get_lesson_history(
    shifu_bid: ID, outline_bid: ID, revision: int | None = None
) -> object:
    """Read past lesson revisions or a selected historical version."""
    if revision is None:
        return lessons.get_shifu_mdflow_history(app(), shifu_bid, outline_bid)
    return lessons.get_shifu_mdflow_history_version_detail(
        app(), shifu_bid, outline_bid, revision
    )


@tool("courses:read", "view")
def export_course(shifu_bid: ID) -> dict:
    """Export structured course JSON for download, import or workspace synchronization."""
    with TemporaryDirectory() as directory:
        path = Path(directory) / "course.json"
        export_shifu(app(), shifu_bid, str(path))
        return json.loads(path.read_text(encoding="utf-8"))


@tool("courses:write")
def create_empty_course(name: Title, description: str = "") -> object:
    """Create an empty course draft with the platform defaults."""
    return drafts.create_shifu_draft(app(), user(), name, description, "")


def _patch(bid: str, fields: dict, base_revision: int | None) -> object:
    with unit_of_work(discard=True):
        observed_revision = get_shifu_draft_meta(app(), bid)["revision"]
        draft = drafts.get_latest_shifu_draft(bid)
        if draft is None or (
            base_revision is not None and observed_revision != base_revision
        ):
            raise ToolError(REVISION_CONFLICT)
        candidate = draft.clone()
        for field, attribute in (
            ("name", "title"),
            ("description", "description"),
            ("system_prompt", "llm_system_prompt"),
        ):
            if fields.get(field) is not None:
                setattr(candidate, attribute, fields[field])
        candidate.ask_llm_system_prompt = candidate.ask_llm_system_prompt or ""
        checked_text = candidate.get_str_to_check()
    check_text_with_risk_control(app(), bid, user(), checked_text)

    with unit_of_work():
        check_revision(bid, observed_revision)
        return drafts.save_shifu_draft_info(
            app(),
            user(),
            bid,
            fields.get("name"),
            fields.get("description"),
            fields.get("avatar"),
            None,
            None,
            None,
            None,
            fields.get("system_prompt"),
            site(app()),
            _prechecked_text=checked_text,
            **{k: v for k, v in fields.items() if k.startswith("tts_")},
        )


@tool("courses:write", "edit")
def update_course(
    shifu_bid: ID,
    name: Title | None = None,
    description: Annotated[str, Field(max_length=500)] | None = None,
    system_prompt: str | None = None,
    base_revision: Revision | None = None,
) -> object:
    """Patch supplied course content fields; preserve omitted values."""
    return _patch(
        shifu_bid,
        {"name": name, "description": description, "system_prompt": system_prompt},
        base_revision,
    )


@tool("courses:write", "edit")
def add_outline(
    shifu_bid: ID, name: Title, parent_bid: ID | None = None, content: str = ""
) -> object:
    """Create a chapter or child lesson and save its optional body in the same transaction."""
    prepared = outlines.prepare_outline_creation(app(), user(), name)
    if content:
        check_text_with_risk_control(app(), prepared[1], user(), content)
    with unit_of_work():
        node = outlines.create_outline(
            app(), user(), shifu_bid, parent_bid or "", name, _prepared_outline=prepared
        )
        if content:
            result = lessons.save_shifu_mdflow(
                app(), user(), shifu_bid, node.bid, content, _prechecked_content=content
            )
            if result.get("conflict"):
                raise ToolError(REVISION_CONFLICT)
        return node


@tool("courses:write", "edit")
def update_lesson(
    shifu_bid: ID, outline_bid: ID, content: str, base_revision: Revision
) -> object:
    """Save lesson content against the observed baseline; inspect conflicts before retrying."""
    result = lessons.save_shifu_mdflow(
        app(),
        user(),
        shifu_bid,
        outline_bid,
        content,
        base_revision,
        strict_revision=True,
    )
    if isinstance(result, dict) and result.get("conflict"):
        raise ToolError(REVISION_CONFLICT)
    return result


@tool("courses:write", "edit")
def edit_outline(
    shifu_bid: ID,
    outline_bid: ID,
    name: Title | None = None,
    access: Literal["guest", "trial", "normal"] | None = None,
    hidden: bool | None = None,
) -> object:
    """Change a lesson title, learning access or visibility, preserving omitted fields."""
    return outlines.modify_unit(
        app(),
        user(),
        shifu_bid,
        outline_bid,
        unit_name=name,
        unit_type=access,
        unit_is_hidden=hidden,
    )


@tool("courses:write", "edit")
def reorder_outlines(shifu_bid: ID, order: list[ID]) -> object:
    """Apply the complete order of the siblings under one parent."""
    return outlines.reorder_outline_siblings(app(), user(), shifu_bid, order)


@tool("courses:write", "edit")
def delete_outline(shifu_bid: ID, outline_bid: ID) -> object:
    """Delete the selected outline item from the draft."""
    return outlines.delete_unit(app(), user(), shifu_bid, outline_bid)


@tool("courses:publish", "publish")
def publish_course(shifu_bid: ID) -> object:
    """Publish the current course draft."""
    return publish_shifu_draft(app(), user(), shifu_bid, site(app()))


@tool("courses:write", "view")
def set_course_archive(shifu_bid: ID, archived: bool) -> dict:
    """Archive or restore a course in the current user's course list."""
    action = drafts.archive_shifu if archived else drafts.unarchive_shifu
    action(app(), user(), shifu_bid)
    return {"archived": archived}


@tool("analytics:read", "view")
def query_learning_data(shifu_bid: ID, query: dict) -> dict:
    """Run a creator analytics DSL query for one accessible course."""
    if query.get("shifu_bid", shifu_bid) != shifu_bid:
        msg = "conflicting_course_id"
        raise ToolError(msg)
    return run_dsl(app(), user(), {**query, "shifu_bid": shifu_bid})


@tool("analytics:read", "view")
def get_credit_detail(shifu_bid: ID, filters: dict) -> dict:
    """Read filtered and paginated course credit consumption."""
    if filters.get("shifu_bid", shifu_bid) != shifu_bid:
        msg = "conflicting_course_id"
        raise ToolError(msg)
    return run_credit_detail(app(), user(), {**filters, "shifu_bid": shifu_bid})


@tool("courses:write")
def upload_image(
    filename: Annotated[str, Field(max_length=200)], image_base64: str
) -> str:
    """Upload a host-provided image to the connected account and return its verified URL."""
    from PIL import Image, UnidentifiedImageError

    reserve_image_upload(app(), user(), purpose="course")
    max_base64_length = 4 * ((IMAGE_UPLOAD_MAX_BYTES + 2) // 3)
    if len(image_base64) > max_base64_length:
        raise ToolError(IMAGE_TOO_LARGE)
    try:
        raw = base64.b64decode(image_base64, validate=True)
        if len(raw) > IMAGE_UPLOAD_MAX_BYTES:
            raise ToolError(IMAGE_TOO_LARGE)
        with Image.open(BytesIO(raw)) as im:
            extension = {"JPEG": "jpg", "PNG": "png", "GIF": "gif"}.get(im.format)
            if not extension:
                msg = "unsupported_image_format"
                raise ToolError(msg)
            media_type = Image.MIME[im.format]
            if im.width * im.height > 40_000_000:
                raise ToolError(IMAGE_TOO_LARGE)
            im.verify()
    except (ValueError, KeyError, OSError, UnidentifiedImageError) as exc:
        msg = "invalid_image"
        raise ToolError(msg) from exc
    return upload_file(
        app(),
        user(),
        "",
        FileStorage(
            BytesIO(raw),
            filename=Path(filename).stem[:128] + "." + extension,
            content_type=media_type,
        ),
    )


@tool("courses:write", "edit")
def set_course_avatar(
    shifu_bid: ID,
    filename: str,
    image_base64: str,
    base_revision: Revision | None = None,
) -> object:
    """Upload the teacher image and apply it to the course."""
    url = upload_image(filename, image_base64)
    return _patch(shifu_bid, {"avatar": url}, base_revision)


@tool("courses:write")
def upload_image_url(url: Annotated[str, Field(max_length=2048)]) -> str:
    """Rehost a remote image through the same restricted downloader as the course editor."""
    from flaskr.service.shifu.funcs import upload_url

    reserve_image_upload(app(), user(), purpose="course")
    return upload_url(app(), user(), url)


@tool("courses:write", "edit")
def set_listen_mode(
    shifu_bid: ID,
    enabled: bool,
    speed: Annotated[float, Field(gt=0, allow_inf_nan=False)] | None = None,
    base_revision: Revision | None = None,
) -> object:
    """Change listen mode using this site's configured default provider, model and voice."""
    from flaskr.api.tts import get_all_provider_configs, get_provider_capabilities

    fields = {"tts_enabled": enabled}
    if enabled:
        config = get_all_provider_configs()
        providers = config.get("providers", [])
        options = config.get("model_options", [])
        option = next(
            (o for o in options if o.get("is_default")), options[0] if options else {}
        )
        provider = (
            next(
                (p for p in providers if p["name"].lower() == option.get("provider")),
                None,
            )
            if options
            else next(iter(providers), None)
        )
        if not provider:
            raise ToolError(TTS_CONFIGURATION_UNAVAILABLE)
        provider_name = provider["name"].lower()
        model = option.get("model") or next(
            (m["value"] for m in provider.get("models", []) if m.get("value")), ""
        )
        voices = [v for v in provider.get("voices", []) if v.get("value")]
        if any(v.get("resource_id") for v in voices):
            voices = [v for v in voices if v.get("resource_id") == model]
        if not voices or (
            not model and get_provider_capabilities(provider_name).requires_model
        ):
            raise ToolError(TTS_CONFIGURATION_UNAVAILABLE)
        default = provider.get("speed")
        default = default.get("default") if isinstance(default, dict) else default
        fields.update(
            tts_provider=provider_name,
            tts_model=model,
            tts_voice_id=voices[0]["value"],
            tts_speed=speed if speed is not None else default or 1.0,
            tts_pitch=0,
            tts_emotion="",
        )
    return _patch(shifu_bid, fields, base_revision)


@tool("courses:read")
def get_connection() -> dict:
    """Identify the site and authenticated creator for this connection."""
    return {"site": site(app()), "user_id": user()}


@tool("courses:read", "view")
def get_draft_revision(shifu_bid: ID, outline_bid: ID | None = None) -> dict:
    """Read the current draft or lesson version before a local sync or edit."""
    return get_shifu_draft_meta(app(), shifu_bid, outline_bid)


@tool("courses:read", "view")
def get_course_snapshot(shifu_bid: ID) -> dict:
    """Return course files and their immutable editing baselines for the offline workspace helper."""
    before = get_shifu_draft_meta(app(), shifu_bid)
    course = get_course(shifu_bid)
    versions = {}

    def collect(nodes: list) -> None:
        for item in nodes:
            rev = get_shifu_draft_meta(app(), shifu_bid, item.bid).get("revision")
            if not isinstance(rev, int) or rev <= 0:
                raise ToolError(LESSON_REVISION_UNAVAILABLE)
            version = lessons.get_shifu_mdflow_history_version_detail(
                app(), shifu_bid, item.bid, rev
            )
            if version.get("version_id") != rev or not isinstance(
                version.get("content"), str
            ):
                raise ToolError(LESSON_REVISION_UNAVAILABLE)
            if not item.children or version["content"]:
                versions[item.bid] = {"revision": rev, "content": version["content"]}
            if item.children:
                collect(item.children)

    collect(course["outlines"])
    with unit_of_work(discard=True):
        current_revision = get_shifu_draft_meta(app(), shifu_bid, for_update=True)[
            "revision"
        ]
        if current_revision != before["revision"]:
            raise ToolError(REVISION_CONFLICT)
    return {
        "site": site(app()),
        "shifu_bid": shifu_bid,
        "account": user(),
        "detail": course["detail"],
        "outlines": course["outlines"],
        "course": before,
        "lessons": versions,
    }
