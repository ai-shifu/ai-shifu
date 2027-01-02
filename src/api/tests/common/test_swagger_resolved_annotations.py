"""Keep resolved DTO annotations valid in the generated OpenAPI document."""

from collections.abc import Iterator
from typing import Any

import pytest
from flaskr.common.swagger import get_field_schema, swagger_config
from flaskr.service.billing.dtos import (
    AdminBillingCampaignDTO,
    AdminBillingFocusTeacherDTO,
    BillingAlertDTO,
)
from flaskr.service.learn.learn_dtos import (
    ElementPayloadDTO,
    LearnBannerInfoDTO,
    LearnOutlineItemInfoDTO,
    LearnOutlineItemsWithBannerInfoDTO,
)
from flaskr.service.shifu.admin_dtos_users import (
    AdminOperationUserListDTO,
    AdminOperationUserSummaryDTO,
)
from flaskr.service.shifu.dtos import ShifuDetailDto
from jsonschema import ValidationError, validate


def _iter_refs(node: object) -> Iterator[str]:
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str):
            yield ref
        for value in node.values():
            yield from _iter_refs(value)
    elif isinstance(node, list):
        for value in node:
            yield from _iter_refs(value)


def test_self_referential_outline_item_follow_up_mode_is_string_enum() -> None:
    schema = swagger_config["components"]["schemas"][LearnOutlineItemInfoDTO.__name__]
    follow_up_mode = schema["properties"]["follow_up_mode"]

    assert follow_up_mode["type"] == "string"
    assert follow_up_mode["enum"] == ["text", "live_voice", "disabled"]
    assert schema["properties"]["children"]["type"] == "array"
    assert schema["properties"]["children"]["items"]["$ref"] == (
        "#/components/schemas/LearnOutlineItemInfoDTO"
    )


def test_postponed_bool_fields_use_openapi_boolean() -> None:
    summary = swagger_config["components"]["schemas"][
        AdminOperationUserSummaryDTO.__name__
    ]
    user_list = swagger_config["components"]["schemas"][
        AdminOperationUserListDTO.__name__
    ]
    outline_item = swagger_config["components"]["schemas"][
        LearnOutlineItemInfoDTO.__name__
    ]
    payload = swagger_config["components"]["schemas"][ElementPayloadDTO.__name__]

    assert summary["properties"]["has_active_subscription"]["type"] == "boolean"
    assert user_list["properties"]["data"]["items"]["$ref"] == (
        "#/components/schemas/AdminOperationUserSummaryDTO"
    )
    assert outline_item["properties"]["is_paid"]["type"] == "boolean"
    assert payload["properties"]["interrupted"]["type"] == "boolean"


def test_outline_banner_info_references_a_registered_schema() -> None:
    schemas = swagger_config["components"]["schemas"]
    outline = schemas[LearnOutlineItemsWithBannerInfoDTO.__name__]
    banner_info = outline["properties"]["banner_info"]

    assert "#/components/schemas/LearnBannerInfoDTO" in set(_iter_refs(banner_info))
    assert LearnBannerInfoDTO.__name__ in schemas
    banner = schemas[LearnBannerInfoDTO.__name__]
    assert banner["type"] == "object"
    assert set(banner["properties"]) == {
        "title",
        "pop_up_title",
        "pop_up_content",
        "pop_up_confirm_text",
        "pop_up_cancel_text",
    }


def test_free_form_values_use_an_unconstrained_schema() -> None:
    schemas = swagger_config["components"]["schemas"]
    asks = schemas[ElementPayloadDTO.__name__]["properties"]["asks"]
    message_params = schemas[BillingAlertDTO.__name__]["properties"]["message_params"]
    provider_config = schemas[ShifuDetailDto.__name__]["properties"][
        "ask_provider_config"
    ]
    discount_summary = schemas[AdminBillingCampaignDTO.__name__]["properties"][
        "provider_discount_summary"
    ]

    assert get_field_schema(Any) == {}
    assert get_field_schema(object) == {}
    assert asks["items"] == {"type": "object", "additionalProperties": {}}
    assert message_params["type"] == "object"
    assert message_params["additionalProperties"] == {}
    assert provider_config["additionalProperties"] == {}
    # The summary mixes integer counts with string failure details.
    assert discount_summary["type"] == "object"
    assert discount_summary["additionalProperties"] == {}


def test_numeric_unions_accept_integer_and_decimal_values() -> None:
    schemas = swagger_config["components"]["schemas"]
    scene_credits = schemas[AdminBillingFocusTeacherDTO.__name__]["properties"][
        "scene_credits_30d"
    ]

    validate({"production": 5, "preview": 1.5}, scene_credits)
    with pytest.raises(ValidationError):
        validate({"production": "5"}, scene_credits)


def test_every_component_reference_points_to_a_registered_schema() -> None:
    schemas = swagger_config["components"]["schemas"]
    registered = {f"#/components/schemas/{name}" for name in schemas}

    assert set(_iter_refs(schemas)) - registered == set()
