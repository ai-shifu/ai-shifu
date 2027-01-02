"""Keep generated OpenAPI schemas aligned with serialized API values."""

import pytest
from flaskr.common.swagger import swagger_config
from flaskr.service.learn.learn_dtos import LearnOutlineItemsWithBannerInfoDTO
from flaskr.service.shifu.admin_dtos_courses import (
    AdminOperationCourseDetailBasicInfoDTO,
    AdminOperationCourseDetailDTO,
    AdminOperationCourseDetailMetricsDTO,
)
from flaskr.service.shifu.admin_dtos_users import AdminOperationUserGrantBootstrapDTO
from jsonschema import ValidationError, validate


def _json_schema(schema: object) -> object:
    """Convert OpenAPI 3.0 schemas into JSON Schema using OAS 3.0 rules.

    Sibling keywords beside ``$ref`` are ignored. ``nullable`` is honored only
    when ``type`` is present, and an ``enum`` still has to list ``null``.
    Component ``$ref`` values stay as refs so self-referencing DTOs resolve.
    """
    components = swagger_config["components"]["schemas"]
    defs: dict[str, object] = {}
    prefix = "#/components/schemas/"

    def convert(node: object) -> object:
        if not isinstance(node, dict):
            return node
        ref = node.get("$ref")
        if isinstance(ref, str):
            name = ref.removeprefix(prefix)
            if name not in defs:
                defs[name] = {}
                defs[name] = convert(components[name])
            return {"$ref": f"#/$defs/{name}"}

        converted: dict[str, object] = {}
        for key, value in node.items():
            if key == "nullable":
                continue
            if key == "properties" and isinstance(value, dict):
                converted[key] = {
                    property_name: convert(property_schema)
                    for property_name, property_schema in value.items()
                }
            elif key in {"items", "additionalProperties"}:
                converted[key] = convert(value)
            elif key in {"anyOf", "oneOf", "allOf"} and isinstance(value, list):
                converted[key] = [convert(item) for item in value]
            else:
                converted[key] = value

        if node.get("nullable") is True and "type" in node:
            enum_values = node.get("enum")
            if isinstance(enum_values, list) and None not in enum_values:
                return converted
            return {"anyOf": [converted, {"type": "null"}]}
        return converted

    converted = convert(schema)
    if defs and isinstance(converted, dict):
        converted = {**converted, "$defs": defs}
    return converted


def _validate(instance: object, schema: object) -> None:
    validate(instance, _json_schema(schema))


def test_course_detail_basic_info_schema_accepts_serialized_timestamps() -> None:
    schemas = swagger_config["components"]["schemas"]
    basic_info_schema = schemas[AdminOperationCourseDetailBasicInfoDTO.__name__]
    detail_basic_info = schemas[AdminOperationCourseDetailDTO.__name__]["properties"][
        "basic_info"
    ]
    serialized = {
        "shifu_bid": "course-detail",
        "course_name": "Draft Detail Course",
        "course_status": "published",
        "creator_user_bid": "creator-1",
        "creator_mobile": "13800001234",
        "creator_email": "",
        "creator_nickname": "user-creato",
        "created_at": "2026-04-01T09:00:00Z",
        "updated_at": "2026-04-03T15:30:00Z",
    }
    null_timestamps = {
        **serialized,
        "created_at": None,
        "updated_at": None,
    }

    _validate(serialized, basic_info_schema)
    _validate(serialized, detail_basic_info)
    _validate(null_timestamps, basic_info_schema)
    _validate(null_timestamps, detail_basic_info)


def test_course_detail_metrics_schema_accepts_null_completed_user_avg_credits() -> None:
    schemas = swagger_config["components"]["schemas"]
    metrics_schema = schemas[AdminOperationCourseDetailMetricsDTO.__name__]
    detail_metrics = schemas[AdminOperationCourseDetailDTO.__name__]["properties"][
        "metrics"
    ]
    serialized = {
        "learner_count": 2,
        "order_count": 1,
        "order_amount": "88",
        "follow_up_count": 1,
        "rating_score": "4.0",
        "credit_consumed_total": 0,
        "credit_usage_count": 0,
        "credit_user_count": 0,
        "completed_credit_user_count": 0,
        "completed_user_avg_credits": None,
    }

    _validate(serialized, metrics_schema)
    _validate(serialized, detail_metrics)
    _validate({**serialized, "completed_user_avg_credits": 12}, metrics_schema)
    _validate({**serialized, "completed_user_avg_credits": 5.5}, metrics_schema)
    with pytest.raises(ValidationError):
        _validate({**serialized, "completed_user_avg_credits": "12"}, metrics_schema)


def test_optional_literal_schema_accepts_null_and_rejects_unknown_values() -> None:
    schema = swagger_config["components"]["schemas"][
        AdminOperationUserGrantBootstrapDTO.__name__
    ]["properties"]["package_grant_restriction"]

    _validate(None, schema)
    _validate("renewal_pending", schema)
    with pytest.raises(ValidationError):
        _validate("not-a-restriction", schema)


def test_optional_dto_reference_schema_accepts_null_banner_info() -> None:
    schema = swagger_config["components"]["schemas"][
        LearnOutlineItemsWithBannerInfoDTO.__name__
    ]
    banner = {
        "title": "Welcome",
        "pop_up_title": "Hello",
        "pop_up_content": "Start learning",
        "pop_up_confirm_text": "Continue",
        "pop_up_cancel_text": "Later",
    }

    _validate({"banner_info": None, "outline_items": []}, schema)
    _validate({"banner_info": banner, "outline_items": []}, schema)
    with pytest.raises(ValidationError):
        _validate({"banner_info": "Welcome", "outline_items": []}, schema)
