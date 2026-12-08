"""common shifu funcs.

This module contains functions for shifu.

Author: yfge
Date: 2025-08-07
"""

import json
import re
import uuid
from io import BytesIO
from pathlib import PurePosixPath
from urllib.parse import urlparse

import requests
from flaskr.common.cache_provider import cache as redis
from flaskr.common.config import get_redis_key_prefix
from flaskr.common.safe_outbound import (
    OutboundRedirectError,
    OutboundResponseTooLargeError,
    OutboundUrlPolicy,
    SafeOutboundClient,
    UnsafeOutboundUrlError,
)
from flaskr.dao import db
from flaskr.dao.uow import app_context_scope, unit_of_work
from flaskr.service.common.models import AppError, raise_error
from flaskr.service.common.oss_utils import OSS_PROFILE_COURSES, get_image_content_type
from flaskr.service.common.storage import (
    STORAGE_PROFILE_AUTHORING,
    STORAGE_PROVIDER_LOCAL,
    STORAGE_PROVIDER_OSS,
    StorageLocationMismatchError,
    StorageUploadResult,
    build_local_storage_url,
    upload_to_storage,
)
from flaskr.service.config import get_config
from flaskr.service.resource.models import Resource
from urllib3.exceptions import HTTPError as Urllib3HTTPError

from .models import AiCourseAuth, FavoriteScenario
from .utils import get_shifu_creator_bid

_COURSE_RESOURCE_PREFIX = "course-resources/"
_REMOTE_IMAGE_MAX_BYTES = 10 * 1024 * 1024
_REMOTE_IMAGE_POLICY = OutboundUrlPolicy(
    max_redirects=3,
    max_response_bytes=_REMOTE_IMAGE_MAX_BYTES,
    connect_timeout_seconds=5,
    read_timeout_seconds=10,
)
_REMOTE_IMAGE_HEADERS = {
    "User-Agent": "AI-Shifu remote image importer",
    "Accept": "image/jpeg,image/png,image/gif,image/*;q=0.8",
}


def mark_favorite_shifu(app: object, user_id: str, shifu_id: str) -> bool:
    """Mark a shifu as favorite for a user.

    Args:
        app: Flask application instance
        user_id: User ID
        shifu_id: Shifu ID to mark as favorite

    Returns:
        bool: True if successful

    """
    with app.app_context(), unit_of_work():
        existing_favorite_shifu = FavoriteScenario.query.filter_by(
            scenario_id=shifu_id, user_id=user_id
        ).first()
        if existing_favorite_shifu:
            existing_favorite_shifu.status = 1
            return True
        favorite_shifu = FavoriteScenario(
            scenario_id=shifu_id, user_id=user_id, status=1
        )
        db.session.add(favorite_shifu)
        return True


# unmark favorite shifu
def unmark_favorite_shifu(app: object, user_id: str, shifu_id: str) -> bool:
    """Unmark a shifu as favorite for a user.

    Args:
        app: Flask application instance
        user_id: User ID
        shifu_id: Shifu ID to unmark as favorite

    Returns:
        bool: True if successful

    """
    with app.app_context(), unit_of_work():
        favorite_shifu = FavoriteScenario.query.filter_by(
            scenario_id=shifu_id, user_id=user_id
        ).first()
        if favorite_shifu:
            favorite_shifu.status = 0
            return True
        return False


def mark_or_unmark_favorite_shifu(
    app: object, user_id: str, shifu_id: str, is_favorite: bool
) -> bool:
    """Mark or unmark a shifu as favorite for a user.

    Args:
        app: Flask application instance
        user_id: User ID
        shifu_id: Shifu ID to mark or unmark as favorite
        is_favorite: Whether to mark or unmark as favorite

    Returns:
        bool: True if successful

    """
    if is_favorite:
        return mark_favorite_shifu(app, user_id, shifu_id)
    return unmark_favorite_shifu(app, user_id, shifu_id)


def _has_other_resource_at_location(resource: Resource) -> bool:
    other_keys = db.session.query(Resource.oss_name).filter(
        Resource.id != resource.id, Resource.oss_bucket == resource.oss_bucket
    )
    if resource.oss_bucket:
        return (
            other_keys.filter(Resource.oss_name == resource.oss_name).first()
            is not None
        )
    # Old local uploads could store different spellings of the same filesystem
    # path. Account for dot segments, repeated separators and case-insensitive volumes.
    candidates = other_keys.filter(
        Resource.oss_name.icontains(resource.resource_id, autoescape=True)
    )
    target = resource.oss_name.casefold()
    return any(
        str(PurePosixPath(key)).casefold() == target
        for (key,) in candidates.yield_per(100)
    )


def _owned_course_resource(user_id: str, resource_id: str) -> Resource:
    # Old uploads accepted arbitrary client keys. Only a single live resource
    # with a flat identifier and a canonical course-storage key can be replaced.
    if not user_id or not re.fullmatch(
        r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,35}", resource_id
    ):
        raise_error("server.shifu.noPermission")
    rows = Resource.query.filter_by(resource_id=resource_id).limit(2).all()
    if len(rows) != 1:
        raise_error("server.shifu.noPermission")
    resource = rows[0]
    if (
        resource.created_by != user_id
        or resource.is_deleted
        or resource.resource_id != resource_id
        or resource.oss_name not in (resource_id, _COURSE_RESOURCE_PREFIX + resource_id)
    ):
        raise_error("server.shifu.noPermission")

    # Legacy flat keys for course assets and avatars shared a namespace when
    # both profiles used the same OSS bucket. The row cannot prove ownership.
    if (
        resource.oss_name == resource_id
        and resource.oss_bucket
        and resource.oss_bucket == get_config("ALIBABA_CLOUD_OSS_BUCKET")
    ):
        raise_error("server.shifu.noPermission")
    if _has_other_resource_at_location(resource):
        raise_error("server.shifu.noPermission")
    return resource


def upload_file(app: object, user_id: str, resource_id: str, file: object) -> str:
    """Create a course image or replace a verified, account-owned resource."""
    with app_context_scope(app):
        resource = _owned_course_resource(user_id, resource_id) if resource_id else None
        profile = STORAGE_PROFILE_AUTHORING
        if resource is None:
            file_id = uuid.uuid4().hex
            object_key = _COURSE_RESOURCE_PREFIX + file_id
            expected = None
        else:
            file_id = resource.resource_id
            object_key = resource.oss_name
            if not resource.oss_bucket and resource.url == build_local_storage_url(
                OSS_PROFILE_COURSES, object_key
            ):
                profile = OSS_PROFILE_COURSES
            expected = StorageUploadResult(
                provider=STORAGE_PROVIDER_OSS
                if resource.oss_bucket
                else STORAGE_PROVIDER_LOCAL,
                bucket=resource.oss_bucket,
                url=resource.url,
                object_key=object_key,
            )
        content_type = get_image_content_type(file.filename)
        try:
            result = upload_to_storage(
                app,
                file_content=file,
                object_key=object_key,
                content_type=content_type,
                profile=profile,
                expected=expected,
            )
        except StorageLocationMismatchError:
            raise_error("server.shifu.noPermission")

        with unit_of_work():
            if resource is None:
                resource = Resource(
                    resource_id=file_id,
                    type=0,
                    status=0,
                    is_deleted=0,
                    created_by=user_id,
                )
                db.session.add(resource)
            resource.name = file.filename
            resource.oss_bucket = result.bucket
            resource.oss_name = result.object_key
            resource.url = result.url
            resource.updated_by = user_id
        return result.url


def upload_url(app: object, user_id: str, url: str) -> str:
    """Upload a file from a URL to OSS.

    Args:
        app: Flask application instance
        user_id: User ID
        url: The URL of the file to upload

    Returns:
        str: The URL of the uploaded file

    """
    with app.app_context():
        try:
            if not url or not url.strip():
                raise_error("server.file.videoUrlRequired")
            normalized_url = url.strip()
            with SafeOutboundClient(policy=_REMOTE_IMAGE_POLICY).request(
                "GET",
                normalized_url,
                headers=_REMOTE_IMAGE_HEADERS,
            ) as response:
                if not 200 <= response.status < 300:
                    raise_error("server.file.fileDownloadFailed")
                content_type = (
                    _get_response_header(response.headers, "content-type")
                    .partition(";")[0]
                    .strip()
                    .lower()
                )
                if not content_type.startswith("image/"):
                    raise_error("server.file.fileTypeNotSupport")
                file_content = BytesIO(response.content)
                parsed_url = urlparse(response.url)

            filename = parsed_url.path.rsplit("/", 1)[-1]
            if "." not in filename:
                ext = content_type.split("/")[-1]
                if ext in ["jpeg", "png", "gif"]:
                    filename = f"{filename}.{ext}"
                else:
                    filename = f"{filename}.jpg"

            content_type = get_image_content_type(filename)
            file_id = str(uuid.uuid4()).replace("-", "")
        except AppError:
            raise
        except (
            OutboundRedirectError,
            OutboundResponseTooLargeError,
            UnsafeOutboundUrlError,
            Urllib3HTTPError,
            OSError,
        ):
            app.logger.warning("Remote image download was rejected or failed")
            raise_error("server.file.fileDownloadFailed")

        try:
            result = upload_to_storage(
                app,
                file_content=file_content,
                object_key=_COURSE_RESOURCE_PREFIX + file_id,
                content_type=content_type,
                profile=STORAGE_PROFILE_AUTHORING,
            )

            with unit_of_work():
                resource = Resource(
                    resource_id=file_id,
                    name=filename,
                    type=0,
                    oss_bucket=result.bucket,
                    oss_name=result.object_key,
                    url=result.url,
                    status=0,
                    is_deleted=0,
                    created_by=user_id,
                    updated_by=user_id,
                )
                db.session.add(resource)
        except AppError:
            raise
        except Exception:
            app.logger.exception("Failed to store downloaded remote image")
            raise_error("server.file.fileUploadFailed")
        return result.url


def _get_response_header(headers: object, name: str) -> str:
    if not hasattr(headers, "items"):
        return ""
    expected_name = name.lower()
    return next(
        (
            str(value)
            for key, value in headers.items()
            if str(key).lower() == expected_name
        ),
        "",
    )


def shifu_permission_verification(
    app: object,
    user_id: str,
    shifu_id: str,
    auth_type: str,
) -> bool:
    """Verify the permission of a user to a shifu.

    Args:
        app: Flask application instance
        user_id: User ID
        shifu_id: Shifu ID
        auth_type: The type of permission to verify

    Returns:
        bool: True if the user has the permission

    """
    with app.app_context():
        cache_key = f"{get_redis_key_prefix(app)}shifu_permission:{user_id}:{shifu_id}"
        cache_key_expire = int(get_config("SHIFU_PERMISSION_CACHE_EXPIRE", 300))
        cache_result = redis.get(cache_key)
        if cache_result is not None:
            try:
                cached_auth_types = json.loads(cache_result)
            except (json.JSONDecodeError, TypeError):
                redis.delete(cache_key)
            else:
                return auth_type in cached_auth_types
        # If it is not in the cache, query the database
        creator_bid = get_shifu_creator_bid(app, shifu_id)
        if creator_bid and creator_bid == user_id:
            # The creator has all the permissions
            # Cache all permissions
            all_auth_types = ["view", "edit", "publish"]
            redis.set(cache_key, json.dumps(all_auth_types), cache_key_expire)
            return True
        # Collaborators need to verify specific permissions
        auth = AiCourseAuth.query.filter(
            AiCourseAuth.course_id == shifu_id,
            AiCourseAuth.user_id == user_id,
            AiCourseAuth.status == 1,
        ).first()
        if auth:
            try:
                raw_auth_types = json.loads(auth.auth_type)
                normalized = []
                if isinstance(raw_auth_types, (list, tuple, set)):
                    normalized = [str(item) for item in raw_auth_types]
                elif isinstance(raw_auth_types, str):
                    normalized = [raw_auth_types]
                permissions = set()
                for item in normalized:
                    lowered = item.lower()
                    if lowered in {"view", "read", "readonly"} or lowered == "1":
                        permissions.add("view")
                    if lowered in {"edit", "write"} or lowered == "2":
                        permissions.update({"view", "edit"})
                    if lowered in {"publish", "4"}:
                        permissions.add("publish")
                # Fallback to raw values if mapping failed
                permissions = permissions or set(normalized)
                result = auth_type in permissions
                redis.set(cache_key, json.dumps(list(permissions)), cache_key_expire)
            except (json.JSONDecodeError, TypeError):
                return False
            else:
                return result
        else:
            return False


def get_video_info(app: object, user_id: str, url: str) -> dict:
    """Obtain video information from a URL.

    Args:
        app: Flask application instance
        user_id: User ID
        url: The URL of the video to get information from

    Returns:
        dict: The video information

    """
    _ = user_id
    with app.app_context():
        try:
            parsed_url = urlparse(url)
            domain = parsed_url.hostname

            if domain == "bilibili.com" or (
                domain and domain.endswith(".bilibili.com")
            ):
                bv_pattern = r"/video/(BV\w+)"
                match = re.search(bv_pattern, url)
                if not match:
                    raise_error("server.file.videoInvalidBilibiliLink")

                bv_id = match.group(1)
                api_url = f"https://api.bilibili.com/x/web-interface/view?bvid={bv_id}"

                headers = {
                    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36",
                    "Accept": "application/json, text/plain, */*",
                    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                    "Referer": "https://www.bilibili.com",
                    "Origin": "https://www.bilibili.com",
                    "Connection": "keep-alive",
                }

                response = requests.get(api_url, headers=headers, timeout=10)
                if response.status_code == 200:
                    data = response.json()
                    if data["code"] == 0:
                        video_data = data["data"]
                        return {
                            "success": True,
                            "title": video_data["title"],
                            "cover": video_data["pic"],
                            "bvid": bv_id,
                            "author": video_data["owner"]["name"],
                            "duration": video_data["duration"],
                        }
                    raise_error("server.file.videoBilibiliApiError")
                else:
                    raise_error("server.file.videoBilibiliApiRequestFailed")
            else:
                raise_error("server.file.videoUnsupportedVideoSite")

        except requests.RequestException:
            app.logger.exception("Failed to fetch video info from %s", url)
            raise_error("server.file.videoNetworkError")
        except KeyError:
            app.logger.exception("Missing expected field in API response")
            raise_error("server.file.videoParseError")
        except AppError:
            raise
        except Exception:
            app.logger.exception("Unexpected error getting video info")
            raise_error("server.file.videoGetInfoError")
