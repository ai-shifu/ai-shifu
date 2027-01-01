"""Keep resolved DTO annotations valid in the generated OpenAPI document."""

from flaskr.common.swagger import swagger_config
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

    assert banner_info["$ref"] == "#/components/schemas/LearnBannerInfoDTO"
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
