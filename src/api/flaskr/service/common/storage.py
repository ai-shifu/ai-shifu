"""Read and write files through configured storage providers."""

from __future__ import annotations

import io
import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from flaskr.service.common.oss_utils import (
    OSS_PROFILE_COURSES,
    OSS_PROFILE_DEFAULT,
    build_oss_url,
    get_oss_config,
    is_oss_profile_configured,
    upload_to_oss,
)
from flaskr.service.config import get_config

if TYPE_CHECKING:
    from flask import Flask

STORAGE_PROVIDER_AUTO = "auto"
STORAGE_PROVIDER_OSS = "oss"
STORAGE_PROVIDER_LOCAL = "local"

STORAGE_PROFILE_AUTHORING = "authoring"
_ALLOWED_PROFILES = {
    OSS_PROFILE_DEFAULT,
    OSS_PROFILE_COURSES,
    STORAGE_PROFILE_AUTHORING,
}


class StorageLocationMismatchError(ValueError):
    """The current storage destination differs from a recorded object's location."""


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
    expected: StorageUploadResult | None,
) -> StorageUploadResult:
    resolved_profile = _normalize_profile(profile)
    resolved_key = _normalize_object_key(object_key)

    config = get_oss_config(resolved_profile)
    if expected is not None and expected != StorageUploadResult(
        STORAGE_PROVIDER_OSS,
        build_oss_url(config, resolved_key),
        config.bucket,
        resolved_key,
    ):
        raise StorageLocationMismatchError

    url, bucket_name = upload_to_oss(
        app,
        file_content=file_content,
        file_id=resolved_key,
        content_type=content_type,
        profile=resolved_profile,
        warm_up=warm_up,
        config=config,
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
    expected: StorageUploadResult | None = None,
) -> StorageUploadResult:
    """Upload an object, optionally requiring its prior location to match before writing."""
    resolved_profile = _normalize_profile(profile)
    # Authoring has its own local directory and uses the courses configuration on OSS.
    oss_profile = (
        OSS_PROFILE_COURSES
        if resolved_profile == STORAGE_PROFILE_AUTHORING
        else resolved_profile
    )
    resolved_provider = _resolve_provider(oss_profile)

    if resolved_provider == STORAGE_PROVIDER_OSS:
        return _upload_to_oss(
            app,
            file_content=file_content,
            object_key=object_key,
            content_type=content_type,
            profile=oss_profile,
            warm_up=warm_up,
            expected=expected,
        )

    if expected is not None and expected != StorageUploadResult(
        STORAGE_PROVIDER_LOCAL,
        build_local_storage_url(resolved_profile, object_key),
        "",
        object_key,
    ):
        raise StorageLocationMismatchError

    return _upload_to_local(
        file_content=file_content,
        object_key=object_key,
        profile=resolved_profile,
    )
