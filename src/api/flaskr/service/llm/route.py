"""Expose HTTP routes for LLM routing."""

from flask import Flask, Response, request
from flaskr.api.dictation import get_dictation_catalog, register_dictation_catalog
from flaskr.api.llm import (
    get_ask_models,
    get_course_model_options,
    get_legacy_course_model_options,
)
from flaskr.route.common import make_common_response
from flaskr.service.common.models import raise_error
from flaskr.service.llm.dtos import AskModelOptionDTO


def register_llm_routes(app: Flask, path_prefix: str = "/api/llm") -> Flask:
    """Register LLM routes."""
    app.logger.info("register llm routes %s", path_prefix)
    register_dictation_catalog(app)

    @app.route(path_prefix + "/model-list", methods=["GET"])
    def model_list_api() -> Response:
        """Get model list.

        ---
        tags:
            - llm
        responses:
            200:
                description: model list
                content:
                    application/json:
                        schema:
                            type: array
                            items:
                                type: object
                                properties:
                                    model:
                                        type: string
                                        description: configured course model index
                                    display_name:
                                        type: string
                                        description: display label for UI
        """
        return make_common_response(get_legacy_course_model_options(app))

    @app.route(path_prefix + "/follow-up-model-list", methods=["GET"])
    @app.route(path_prefix + "/ask-model-list", methods=["GET"])
    def ask_model_list_api() -> Response:
        """Get Ask model options with interaction capabilities.

        ---
        tags:
            - llm
            - web
        responses:
            200:
                description: Ask model list
                content:
                    application/json:
                        schema:
                            type: array
                            items:
                                $ref: "#/components/schemas/AskModelOptionDTO"
        """
        return make_common_response(
            [AskModelOptionDTO(**option) for option in get_ask_models(app)]
        )

    @app.route(path_prefix + "/course-model-options", methods=["GET"])
    def course_model_options_api() -> Response:
        """Return configured course model choices with current availability and credit multipliers."""
        return make_common_response(get_course_model_options(app))

    @app.route(path_prefix + "/dictation-model-options", methods=["GET"])
    def dictation_model_options_api() -> Response:
        """Return the ordered dictation options to a signed-in teacher."""
        if not getattr(getattr(request, "user", None), "is_creator", False):
            raise_error("server.shifu.noPermission")
        catalog = get_dictation_catalog(app)
        return make_common_response(
            {
                "enabled": catalog.enabled,
                "ready": catalog.ready,
                "options": catalog.options(),
            }
        )

    return app
