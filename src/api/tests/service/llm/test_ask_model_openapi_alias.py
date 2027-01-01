"""Keep the legacy Ask model OpenAPI component for older generated clients."""

from flasgger import Swagger
from flask import Flask
from flaskr.common.swagger import sanitize_swagger_docstring, swagger_config
from flaskr.service.llm.dtos import AskModelOptionDTO
from flaskr.service.llm.route import register_llm_routes


def test_legacy_follow_up_model_openapi_component_remains_published() -> None:
    app = Flask(__name__)
    register_llm_routes(app)
    Swagger(
        app,
        config=swagger_config,
        sanitizer=sanitize_swagger_docstring,
        merge=True,
    )

    spec = app.test_client().get("/apispec_1.json").get_json()
    schemas = spec["components"]["schemas"]
    paths = spec["paths"]

    assert "/api/llm/follow-up-model-list" in paths
    assert "/api/llm/ask-model-list" in paths
    assert "AskModelOptionDTO" in schemas
    assert "FollowUpModelOptionDTO" in schemas
    assert schemas["FollowUpModelOptionDTO"] == schemas["AskModelOptionDTO"]
    assert schemas["AskModelOptionDTO"]["properties"].keys() == (
        AskModelOptionDTO.model_fields.keys()
    )
