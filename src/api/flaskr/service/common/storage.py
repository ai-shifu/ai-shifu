"""Read and write files through configured storage providers."""

from __future__ import annotations

import io
import logging
import os
import re
import shutil
import stat
import tempfile
import uuid
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO

from flaskr.service.common import oss_utils
from flaskr.service.common.models import raise_error
from flaskr.service.common.oss_utils import (
    OSS_PROFILE_COURSES,
    OSS_PROFILE_DEFAULT,
    is_oss_profile_configured,
    upload_to_oss,
)
from flaskr.service.config import get_config

if TYPE_CHECKING:
    from collections.abc import Callable

    from flask import Flask

STORAGE_PROVIDER_AUTO = "auto"
STORAGE_PROVIDER_OSS = "oss"
STORAGE_PROVIDER_LOCAL = "local"

_ALLOWED_PROFILES = {OSS_PROFILE_DEFAULT, OSS_PROFILE_COURSES}
_RECOVERY_DIR = ".course-image-recovery"
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class StorageUploadResult:
    """Capture the location and metadata of an uploaded object."""

    provider: str
    url: str
    bucket: str
    object_key: str


def _normalize_profile(profile: str) -> str:
    resolved = (profile or "").strip().lower() or OSS_PROFILE_DEFAULT
    if resolved not in _ALLOWED_PROFILES:
        message = f"Unknown storage profile: {profile}"
        raise ValueError(message)
    return resolved


def _resolve_provider(profile: str) -> str:
    configured = (
        (get_config("STORAGE_PROVIDER") or STORAGE_PROVIDER_AUTO).strip().lower()
    )
    if configured not in {
        STORAGE_PROVIDER_AUTO,
        STORAGE_PROVIDER_OSS,
        STORAGE_PROVIDER_LOCAL,
    }:
        return STORAGE_PROVIDER_AUTO

    if configured == STORAGE_PROVIDER_AUTO:
        return (
            STORAGE_PROVIDER_OSS
            if is_oss_profile_configured(profile)
            else STORAGE_PROVIDER_LOCAL
        )

    return configured


def _normalize_object_key(object_key: str) -> str:
    key = (object_key or "").replace("\\", "/").strip()
    if not key:
        message = "object_key is required"
        raise ValueError(message)
    if key.startswith("/"):
        message = "object_key must be a relative path"
        raise ValueError(message)
    if ".." in key.split("/"):
        message = "object_key must not contain '..'"
        raise ValueError(message)
    return key


def get_local_storage_root() -> Path:
    """Return local storage root."""
    root = (get_config("LOCAL_STORAGE_ROOT") or "storage").strip()
    return Path(root)


def get_local_storage_path(profile: str, object_key: str) -> Path:
    """Return local storage path."""
    resolved_profile = _normalize_profile(profile)
    resolved_key = _normalize_object_key(object_key)

    root = get_local_storage_root()
    target = root / resolved_profile / resolved_key

    root_abs = root.resolve()
    target_abs = target.resolve()
    if os.path.commonpath([str(root_abs), str(target_abs)]) != str(root_abs):
        message = "Resolved path escapes LOCAL_STORAGE_ROOT"
        raise ValueError(message)
    return target


def build_local_storage_url(profile: str, object_key: str) -> str:
    """Build local storage URL."""
    resolved_profile = _normalize_profile(profile)
    resolved_key = _normalize_object_key(object_key)

    path_prefix = (get_config("PATH_PREFIX") or "/api").rstrip("/")
    return f"{path_prefix}/storage/{resolved_profile}/{resolved_key}"


def _coerce_to_binary_stream(file_content: object) -> io.BufferedReader:
    if file_content is None:
        message = "file_content is required"
        raise ValueError(message)

    if isinstance(file_content, (bytes, bytearray)):
        return io.BufferedReader(io.BytesIO(file_content))

    if hasattr(file_content, "read"):
        # Werkzeug FileStorage / BytesIO / file object.
        return file_content  # type: ignore[return-value]

    message = "file_content must be bytes or a file-like object"
    raise TypeError(message)


def _upload_to_local(
    *,
    file_content: object,
    object_key: str,
    profile: str,
) -> StorageUploadResult:
    resolved_profile = _normalize_profile(profile)
    resolved_key = _normalize_object_key(object_key)

    target_path = get_local_storage_path(resolved_profile, resolved_key)
    target_path.parent.mkdir(parents=True, exist_ok=True)

    stream = _coerce_to_binary_stream(file_content)
    # Builtin open() avoids CodeQL's Path.open path-injection sink after
    # get_local_storage_path() already confined this path.
    with open(target_path, "wb") as f:  # noqa: PTH123
        shutil.copyfileobj(stream, f)

    return StorageUploadResult(
        provider=STORAGE_PROVIDER_LOCAL,
        url=build_local_storage_url(resolved_profile, resolved_key),
        bucket="",
        object_key=resolved_key,
    )


def _upload_to_oss(
    app: Flask,
    *,
    file_content: object,
    object_key: str,
    content_type: str,
    profile: str,
    warm_up: bool,
) -> StorageUploadResult:
    resolved_profile = _normalize_profile(profile)
    resolved_key = _normalize_object_key(object_key)

    url, bucket_name = upload_to_oss(
        app,
        file_content=file_content,
        file_id=resolved_key,
        content_type=content_type,
        profile=resolved_profile,
        warm_up=warm_up,
    )
    return StorageUploadResult(
        provider=STORAGE_PROVIDER_OSS,
        url=url,
        bucket=bucket_name,
        object_key=resolved_key,
    )


def upload_to_storage(
    app: Flask,
    *,
    file_content: object,
    object_key: str,
    content_type: str,
    profile: str = OSS_PROFILE_DEFAULT,
    warm_up: bool = True,
) -> StorageUploadResult:
    """Upload to storage."""
    resolved_profile = _normalize_profile(profile)
    resolved_provider = _resolve_provider(resolved_profile)

    if resolved_provider == STORAGE_PROVIDER_OSS:
        return _upload_to_oss(
            app,
            file_content=file_content,
            object_key=object_key,
            content_type=content_type,
            profile=resolved_profile,
            warm_up=warm_up,
        )

    return _upload_to_local(
        file_content=file_content,
        object_key=object_key,
        profile=resolved_profile,
    )


class CourseImageCopyError(Exception):
    """The public copy may have succeeded despite a failed response."""


class CourseImageWriteUnresolvedError(CourseImageCopyError):
    """A public write was sent and can still replace the restored object."""


def _delete_stored_object(bucket: object, key: str) -> bool:
    """Remove a staging object and report whether that removal finished."""
    delete = getattr(bucket, "delete_object", None)
    if delete is None:
        return False
    try:
        delete(key)
    except Exception:
        return False
    return True


@dataclass(frozen=True)
class CourseImageTarget(StorageUploadResult):
    """Pin one resolved destination across verification, write and compensation."""

    location: str
    config: oss_utils.OSSConfig | None = field(default=None, repr=False)

    def snapshot(self, output: BinaryIO) -> str:
        """Copy current bytes to request-scoped storage and return their media type."""
        if self.config is not None:
            bucket = oss_utils.create_oss_bucket(self.config)
            obj = bucket.get_object(self.object_key)
            shutil.copyfileobj(obj, output)
            return obj.headers["Content-Type"]
        path = Path(self.location)
        if not path.is_file() or path.is_symlink() or path.stat().st_nlink != 1:
            raise_error("server.shifu.noPermission")
        with path.open("rb") as source:
            shutil.copyfileobj(source, output)
        return ""

    def back_up_original(
        self, token: str, stream: BinaryIO, content_type: str
    ) -> Callable[[], object]:
        """Persist the verified original and return cleanup for this claim only."""
        name = f"{self.object_key}.{token}"
        if self.config is not None:
            bucket = oss_utils.create_oss_bucket(self.config)
            key = f"{_RECOVERY_DIR}/{name}"
            try:
                saved = bucket.put_object(
                    key,
                    stream,
                    headers={
                        "Content-Type": content_type,
                        "Cache-Control": "no-store",
                        "x-oss-object-acl": "private",
                        "x-oss-forbid-overwrite": "true",
                    },
                )
            except Exception:
                # A late PUT can outlive this claim. Without its version ID a
                # blind DELETE can neither cancel it nor remove a saved version.
                logger.warning(
                    "Course image backup PUT unconfirmed for OSS key=%s", key
                )
                raise
            # A plain delete in a versioned bucket would leave the bytes behind.
            if saved.versionid:
                return partial(
                    bucket.delete_object, key, params={"versionId": saved.versionid}
                )
            return partial(bucket.delete_object, key)

        # Keep the recovery directory outside both publicly served profiles.
        directory = Path(self.location).parent.parent / _RECOVERY_DIR
        directory.mkdir(mode=0o700, exist_ok=True)
        if directory.is_symlink():
            message = "Course image recovery directory cannot be a symlink"
            raise OSError(message)
        backup = directory / name
        fd = os.open(backup, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        try:
            with os.fdopen(fd, "wb") as output:
                shutil.copyfileobj(stream, output)
                output.flush()
                os.fsync(output.fileno())
        except Exception:
            backup.unlink(missing_ok=True)
            raise
        return backup.unlink

    def write(
        self, app: Flask, stream: BinaryIO, content_type: str, *, create: bool = False
    ) -> None:
        """Publish only complete files, keeping fresh keys exclusive."""
        if self.config is not None:
            if create:
                upload_to_oss(
                    app,
                    file_content=stream,
                    file_id=self.object_key,
                    content_type=content_type,
                    config=self.config,
                    warm_up=False,
                    create_only=True,
                )
                return
            # A timed-out PUT can still land. Stage it away from the public key,
            # and copy only while the staging object matches this attempt.
            bucket = oss_utils.create_oss_bucket(self.config)
            staging = f"{self.object_key}.{uuid.uuid4().hex}"
            try:
                uploaded = bucket.put_object(
                    staging, stream, headers={"Content-Type": content_type}
                )
            except Exception:
                _delete_stored_object(bucket, staging)
                raise
            try:
                bucket.copy_object(
                    self.bucket,
                    staging,
                    self.object_key,
                    headers={"x-oss-copy-source-if-match": uploaded.etag},
                )
            except Exception as error:
                if not _delete_stored_object(bucket, staging):
                    raise CourseImageWriteUnresolvedError from error
                raise CourseImageCopyError from error
            _delete_stored_object(bucket, staging)
            return

        path = Path(self.location)
        if create:
            path.parent.mkdir(parents=True, exist_ok=True)
            # Use the same umask as ordinary local uploads. Never truncate
            # a pre-existing object, even in a server-generated key collision.
            with path.open("xb") as output:
                try:
                    shutil.copyfileobj(stream, output)
                    output.flush()
                except Exception:
                    path.unlink(missing_ok=True)
                    raise
            return

        # Stage on the same filesystem so readers see one complete image.
        # Cleanup after the rename must not turn a published file into a failure.
        with tempfile.TemporaryDirectory(
            dir=path.parent, ignore_cleanup_errors=True
        ) as staging:
            temp = Path(staging) / "image"
            with temp.open("wb") as output:
                shutil.copyfileobj(stream, output)
            temp.chmod(stat.S_IMODE(path.stat().st_mode))
            temp.replace(path)

    def refresh(self, app: Flask) -> None:
        """Warm the public URL only after the metadata commit."""
        if self.config is not None:
            oss_utils.warm_up_cdn(app, self.url, self.config)


def resolve_course_image(key: str) -> CourseImageTarget:
    """Resolve one flat server-issued course image key without writing anything."""
    if not re.fullmatch("[0-9a-f]{32}", key):
        raise_error("server.shifu.noPermission")
    if _resolve_provider(OSS_PROFILE_COURSES) == STORAGE_PROVIDER_OSS:
        config = oss_utils.get_oss_config(OSS_PROFILE_COURSES)
        if not config.bucket or not config.endpoint or not config.base_url:
            raise_error("server.shifu.noPermission")
        return CourseImageTarget(
            STORAGE_PROVIDER_OSS,
            oss_utils.build_oss_url(config, key),
            config.bucket,
            key,
            config.endpoint,
            config,
        )
    path = get_local_storage_path(OSS_PROFILE_COURSES, key)
    if path.parent.is_symlink() or path.is_symlink():
        raise_error("server.shifu.noPermission")
    return CourseImageTarget(
        STORAGE_PROVIDER_LOCAL,
        build_local_storage_url(OSS_PROFILE_COURSES, key),
        "",
        key,
        str(path.resolve()),
    )
