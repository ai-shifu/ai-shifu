"""Keep generated OpenAPI schemas aligned with serialized API values."""

from flaskr.common.swagger import swagger_config
from flaskr.service.shifu.admin_dtos_courses import (
    AdminOperationCourseDetailBasicInfoDTO,
    AdminOperationCourseDetailDTO,
    AdminOperationCourseDetailMetricsDTO,
)
from jsonschema import validate


def _json_schema(schema: object) -> object:
    """Convert OpenAPI 3.0 nullable/$ref schemas into JSON Schema for validation."""
    components = swagger_config["components"]["schemas"]
    if not isinstance(schema, dict):
        return schema
    ref = schema.get("$ref")
    if isinstance(ref, str):
        prefix = "#/components/schemas/"
        return _json_schema(components[ref.removeprefix(prefix)])

    converted: dict[str, object] = {}
    for key, value in schema.items():
        if key == "nullable":
            continue
        if key == "properties" and isinstance(value, dict):
            converted[key] = {
                name: _json_schema(property_schema)
                for name, property_schema in value.items()
            }
        elif key in {"items", "additionalProperties"}:
            converted[key] = _json_schema(value)
        elif key in {"anyOf", "oneOf", "allOf"} and isinstance(value, list):
            converted[key] = [_json_schema(item) for item in value]
        else:
            converted[key] = value

    if schema.get("nullable") is True:
        return {"anyOf": [converted, {"type": "null"}]}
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
