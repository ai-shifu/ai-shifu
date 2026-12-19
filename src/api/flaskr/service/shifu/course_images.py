"""Authorize and coordinate replacements of shared course images."""

from __future__ import annotations

import hashlib
import json
import tempfile
import uuid
from typing import TYPE_CHECKING

from flaskr.dao.uow import on_commit, require_transaction_owner, unit_of_work
from flaskr.service.common.models import raise_error
from flaskr.service.common.oss_utils import get_image_content_type
from flaskr.service.common.storage import (
    CourseImageCopyError,
    resolve_course_image,
)
from flaskr.service.resource.models import Resource
from flaskr.util.datetime import now_utc

if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import BinaryIO

    from flask import Flask
    from flaskr.service.common.storage import CourseImageTarget
    from werkzeug.datastructures import FileStorage


def image_digest(stream: BinaryIO) -> str:
    """Hash a seekable upload or snapshot without holding the whole image in memory."""
    stream.seek(0)
    checksum = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 128), b""):
        checksum.update(chunk)
    stream.seek(0)
    return checksum.hexdigest()


def image_origin(target: CourseImageTarget, user_id: str) -> str:
    """Bind a new image to its uploader and destination without storing credentials."""
    fields = [
        user_id,
        target.provider,
        target.location,
        target.bucket,
        target.object_key,
        target.url,
    ]
    return hashlib.sha256(json.dumps(fields).encode()).hexdigest()


def _verified_row(
    target: CourseImageTarget, user_id: str, *, token: str | None = None
) -> Resource:
    key = target.object_key
    rows = (
        Resource.query.filter(
            (Resource.resource_id == key)
            | ((Resource.oss_bucket == target.bucket) & (Resource.oss_name == key))
            | (Resource.url == target.url)
        )
        .populate_existing()
        .with_for_update()
        .limit(2)
        .all()
    )
    if len(rows) != 1:
        raise_error("server.shifu.noPermission")
    row = rows[0]
    if (
        not user_id
        or row.created_by != user_id
        or row.updated_by != user_id
        or row.resource_id != key
        or row.oss_name != key
        or row.oss_bucket != target.bucket
        or row.url != target.url
        or row.is_deleted
        or row.status != 0
        or row.type != 0
        or row.image_origin != image_origin(target, user_id)
        or not row.image_sha256
        or row.image_write_token != token
    ):
        raise_error("server.shifu.noPermission")
    return row


def _needs_restore(
    app: Flask, target: CourseImageTarget, token: str, new_digest: str
) -> bool:
    # After a lost acknowledgement, wait for the finalizing transaction.
    # A snapshot read could still see the old token while COMMIT is in flight.
    with unit_of_work():
        row = (
            Resource.query.filter_by(resource_id=target.object_key)
            .populate_existing()
            .with_for_update(read=True)
            .one()
        )
        if row.image_write_token == token:
            return True
        # Losing the commit reply also drops the original on_commit callback.
        if row.image_write_token is None and row.image_sha256 == new_digest:
            on_commit(lambda: target.refresh(app))
        return False


def _copy_reached_destination(
    target: CourseImageTarget, prior: str, replacement: str
) -> bool:
    # A lost COPY reply is conclusive only if this writer's distinct bytes
    # reached the public key while it held the exclusive claim.
    if prior == replacement:
        return False
    try:
        with tempfile.TemporaryFile() as current:
            target.snapshot(current)
            return image_digest(current) == replacement
    except Exception:
        return False


def _finish_backup(
    app: Flask,
    target: CourseImageTarget,
    discard: Callable[[], object],
    *,
    resolved: bool,
) -> None:
    if not resolved:
        app.logger.error(
            "Course image needs manual recovery, original retained for provider=%s resource=%s",
            target.provider,
            target.object_key,
        )
        return
    try:
        discard()
    except Exception:
        # Cleanup must never trigger a rollback of an already committed image.
        app.logger.warning(
            "Course image backup cleanup failed for provider=%s resource=%s",
            target.provider,
            target.object_key,
        )


def replace_course_image(app: Flask, user_id: str, key: str, file: FileStorage) -> str:
    """Claim, replace and finalize without holding a transaction over provider I/O."""
    require_transaction_owner("replace_course_image")
    try:
        target = resolve_course_image(key)
    except Exception:
        raise_error("server.shifu.noPermission")

    with tempfile.TemporaryFile() as original:
        token = uuid.uuid4().hex
        claimed = 0
        discard_backup = None
        resolved = False
        published = False
        try:
            # Claim before reading the object. A checksum cannot distinguish
            # identical bytes uploaded with a different media type.
            with unit_of_work():
                row = _verified_row(target, user_id)
                expected = row.image_sha256
                claimed = Resource.query.filter_by(
                    id=row.id, image_write_token=None, image_sha256=expected
                ).update({"image_write_token": token}, synchronize_session=False)
                if claimed != 1:
                    raise_error("server.shifu.noPermission")

            content_type = get_image_content_type(file.filename)
            new_digest = image_digest(file.stream)
            try:
                old_type = target.snapshot(original)
            except Exception:
                raise_error("server.shifu.noPermission")
            if image_digest(original) != expected:
                raise_error("server.shifu.noPermission")

            discard_backup = target.back_up_original(token, original, old_type)
            target.write(app, file.stream, content_type)
            published = True
            with unit_of_work():
                row = _verified_row(target, user_id, token=token)
                row.name = file.filename
                row.updated_by = user_id
                row.updated_at = now_utc()
                row.image_sha256 = new_digest
                row.image_write_token = None
                on_commit(lambda: target.refresh(app))
            resolved = True
        except Exception as error:
            if published and not _needs_restore(app, target, token, new_digest):
                # A lost reply can hide a successful metadata commit.
                resolved = True
                raise
            # A failed staging PUT cannot change the public image. Only a
            # completed write or an attempted public copy needs restoration.
            copy_error = isinstance(error, CourseImageCopyError)
            pending = copy_error and not _copy_reached_destination(
                target, expected, new_digest
            )
            if published or copy_error:
                original.seek(0)
                target.write(app, original, old_type)
            if claimed == 1 and not pending:
                # The conditional UPDATE also waits for an in-flight claim commit
                # if its reply was lost. Never release a different writer's token.
                with unit_of_work():
                    Resource.query.filter_by(
                        resource_id=key, image_write_token=token
                    ).update({"image_write_token": None})
                resolved = True
            raise
        finally:
            if discard_backup is not None:
                _finish_backup(app, target, discard_backup, resolved=resolved)
    return target.url
