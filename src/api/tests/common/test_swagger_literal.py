"""Keep OpenAPI Literal fields as typed enums instead of objects."""

from typing import Literal

from flaskr.common.swagger import get_field_schema, swagger_config
from flaskr.service.llm.dtos import AskModelOptionDTO
from flaskr.service.shifu.admin_dtos_users import (
    AdminOperationUserPackageGrantRequestDTO,
    AdminOperationUserPackageGrantResultDTO,
)


def test_literal_string_schema_uses_enum_values() -> None:
    schema = get_field_schema(Literal["after_current", "immediate"])
    assert schema["type"] == "string"
    assert schema["enum"] == ["after_current", "immediate"]


def test_optional_literal_schema_unwraps_to_enum() -> None:
    schema = get_field_schema(Literal["day", "month", "year"] | None)
    assert schema["type"] == "string"
    assert schema["enum"] == ["day", "month", "year", None]
    assert schema["nullable"] is True


def test_list_of_literal_schema_uses_item_enum() -> None:
    schema = get_field_schema(list[Literal["main", "follow_up"]])
    assert schema["type"] == "array"
    assert schema["items"]["type"] == "string"
    assert schema["items"]["enum"] == ["main", "follow_up"]


def test_package_grant_request_effective_mode_is_string_enum() -> None:
    schema = swagger_config["components"]["schemas"][
        AdminOperationUserPackageGrantRequestDTO.__name__
    ]
    effective_mode = schema["properties"]["effective_mode"]
    assert effective_mode["type"] == "string"
    assert effective_mode["enum"] == ["after_current", "immediate"]
    assert schema["properties"]["product_bid"]["type"] == "string"


def test_package_grant_result_effective_mode_is_string_enum() -> None:
    schema = swagger_config["components"]["schemas"][
        AdminOperationUserPackageGrantResultDTO.__name__
    ]
    effective_mode = schema["properties"]["effective_mode"]
    assert effective_mode["type"] == "string"
    assert effective_mode["enum"] == ["after_current", "immediate"]


def test_ask_model_option_literal_fields_are_string_enums() -> None:
    schema = swagger_config["components"]["schemas"][AskModelOptionDTO.__name__]
    interaction_mode = schema["properties"]["interaction_mode"]
    billing_mode = schema["properties"]["billing_mode"]
    allowed_roles = schema["properties"]["allowed_roles"]

    assert interaction_mode["type"] == "string"
    assert interaction_mode["enum"] == ["text", "live_voice"]
    assert billing_mode["type"] == "string"
    assert billing_mode["enum"] == ["billable", "free_preview"]
    assert allowed_roles["type"] == "array"
    assert allowed_roles["items"]["type"] == "string"
    assert allowed_roles["items"]["enum"] == ["main", "follow_up"]
