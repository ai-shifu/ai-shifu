"""DTOs for LLM model catalog routes."""

from copy import deepcopy
from typing import Literal

from flaskr.common.swagger import register_schema_to_swagger, swagger_config
from pydantic import BaseModel, Field


@register_schema_to_swagger
class AskVoiceOptionDTO(BaseModel):
    """Describe one provider-owned Live voice option."""

    voice_id: str = Field(..., description="Gemini prebuilt voiceName identifier")
    style: str = Field(..., description="Stable provider voice style")

    def __json__(self) -> dict[str, str]:
        """Return this voice option as a JSON-ready mapping."""
        return self.model_dump()


@register_schema_to_swagger
class AskModelOptionDTO(BaseModel):
    """Describe one model and its supported application roles."""

    model: str = Field(..., description="Model identifier")
    display_name: str = Field(..., description="Display label")
    interaction_mode: Literal["text", "live_voice"] = Field(
        ..., description="Ask interaction mode"
    )
    # Older course editors use this role value to filter the Ask model picker.
    allowed_roles: list[Literal["main", "follow_up"]] = Field(
        ..., description="Model picker roles where this model is valid"
    )
    billing_mode: Literal["billable", "free_preview"] = Field(
        ..., description="Current product billing contract"
    )
    voices: list[AskVoiceOptionDTO] = Field(
        default_factory=list, description="Available Live voices"
    )
    credit_multiplier: int | None = Field(
        default=None, description="Output-token credit multiplier"
    )
    credit_multiplier_label: str | None = Field(
        default=None, description="Formatted credit multiplier"
    )
    is_default: bool = Field(default=False, description="Default text model")
    available: bool = Field(
        default=True, description="Whether the configured model route is usable"
    )

    def __json__(self) -> dict[str, object]:
        """Return this Ask model option as a JSON-ready mapping."""
        return self.model_dump()


# Generated clients of `/api/llm/follow-up-model-list` still resolve this name.
swagger_config["components"]["schemas"]["FollowUpModelOptionDTO"] = deepcopy(
    swagger_config["components"]["schemas"][AskModelOptionDTO.__name__]
)
