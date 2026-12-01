"""Stateless JSON-response Streamable HTTP transport for the course tools."""

import json

from flask import Flask, Response, after_this_request, g, jsonify, request
from flask.typing import ResponseReturnValue
from flaskr.common.http import bypass_token_validation, fmt, sensitive_body
from flaskr.service.common.models import AppError
from flaskr.service.user.api import get_user_entity_by_bid
from pydantic import ValidationError
from redis.exceptions import RedisError

from . import import_course  # noqa: F401 - register the two import tools
from .catalog import TOOLS, ToolError, check_permission
from .oauth import DISCOVERY_PATH, GrantError, register_oauth, resolve_access, site

VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26")


def register_mcp(app: Flask) -> None:
    """Register the course resource and its first-party OAuth endpoints."""
    register_oauth(app)

    @app.route(
        "/api/mcp",
        methods=["GET", "POST", "DELETE", "OPTIONS"],
        provide_automatic_options=False,
    )
    @bypass_token_validation
    @sensitive_body(max_bytes=12 * 1024 * 1024)
    def course_mcp() -> ResponseReturnValue:
        origin = request.headers.get("Origin")
        allowed_origins = {
            site(app),
            *(
                v.strip()
                for v in app.config.get("MCP_ALLOWED_ORIGINS", "").split(",")
                if v.strip().startswith("https://")
            ),
        }
        if origin and origin not in allowed_origins:
            return Response(status=403)
        if origin:

            @after_this_request
            def allow_client(response: Response) -> Response:
                response.headers["Access-Control-Allow-Origin"] = origin
                response.headers["Access-Control-Expose-Headers"] = (
                    "WWW-Authenticate, MCP-Protocol-Version"
                )
                response.vary.add("Origin")
                return response

        if request.method == "OPTIONS":
            return Response(
                status=204,
                headers={
                    "Access-Control-Allow-Methods": "POST, OPTIONS",
                    "Access-Control-Allow-Headers": "Authorization, Content-Type, Accept, MCP-Protocol-Version",
                },
            )
        metadata = site(app) + DISCOVERY_PATH
        challenge = 'Bearer resource_metadata="' + metadata + '"'
        scheme, _, token = request.headers.get("Authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not token or len(token) > 256:
            return Response(status=401, headers={"WWW-Authenticate": challenge})
        try:
            grant = resolve_access(app, token)
        except GrantError as exc:
            if exc.status == 503:
                return jsonify(error="temporarily_unavailable"), 503
            challenge += ', error="invalid_token"'
            return Response(status=401, headers={"WWW-Authenticate": challenge})
        except RedisError:
            return jsonify(error="temporarily_unavailable"), 503
        account = get_user_entity_by_bid(grant["user"])
        if not account or not account.is_creator:
            return Response(status=403)
        g.course_mcp_user = grant["user"]
        if request.method != "POST":
            return Response(status=405, headers={"Allow": "POST"})
        if request.headers.get("MCP-Protocol-Version", VERSIONS[0]) not in VERSIONS:
            return Response(status=400)
        if not request.is_json:
            return Response(status=415)
        msg = request.get_json(silent=True)
        rid = msg.get("id") if isinstance(msg, dict) else None

        def error(code: int, message: str, status: int = 200) -> ResponseReturnValue:
            return jsonify(
                jsonrpc="2.0", id=rid, error={"code": code, "message": message}
            ), status

        if (
            not isinstance(msg, dict)
            or msg.get("jsonrpc") != "2.0"
            or not isinstance(msg.get("method"), str)
        ):
            return error(-32600, "Invalid request", 400)
        method = msg["method"]
        if "id" not in msg:
            return (
                Response(status=202)
                if method.startswith("notifications/")
                else error(-32600, "Missing request id", 400)
            )
        if type(rid) not in {str, int}:
            return error(-32600, "Invalid request id", 400)
        args = msg.get("params", {})
        if not isinstance(args, dict):
            return error(-32602, "Invalid params")
        if method == "initialize":
            version = args.get("protocolVersion")
            result = {
                "protocolVersion": version if version in VERSIONS else VERSIONS[0],
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "ai-shifu", "version": "1.0.0"},
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {
                "tools": [
                    {
                        "name": name,
                        "description": t.handler.__doc__,
                        "inputSchema": t.inputs.model_json_schema(),
                        "annotations": {
                            "readOnlyHint": t.scope
                            in {"courses:read", "analytics:read"},
                            "destructiveHint": name
                            in {
                                "import_course_content",
                                "delete_outline",
                                "publish_course",
                                "set_course_archive",
                                "update_lesson",
                                "edit_outline",
                                "update_course",
                                "reorder_outlines",
                                "set_course_avatar",
                                "set_listen_mode",
                            },
                        },
                    }
                    for name, t in TOOLS.items()
                ]
            }
        elif method == "tools/call":
            name = args.get("name")
            t = TOOLS.get(name) if isinstance(name, str) else None
            if not t:
                return error(-32602, "Unknown tool")
            if t.scope not in grant["scope"].split():
                return Response(
                    status=403,
                    headers={
                        "WWW-Authenticate": challenge
                        + ', error="insufficient_scope", scope="'
                        + t.scope
                        + '"'
                    },
                )
            try:
                inputs = t.inputs.model_validate(args.get("arguments", {}))
                kwargs = {k: getattr(inputs, k) for k in type(inputs).model_fields}
                if t.permission:
                    check_permission(kwargs["shifu_bid"], t.permission)
                payload = json.dumps(
                    t.handler(**kwargs),
                    default=fmt,
                    ensure_ascii=False,
                    allow_nan=False,
                )
                result = {
                    "content": [{"type": "text", "text": payload}],
                    "isError": False,
                }
            except ValidationError:
                return error(-32602, "Arguments do not match inputSchema")
            except (AppError, ToolError) as exc:
                result = {
                    "content": [
                        {
                            "type": "text",
                            "text": str(exc.message)
                            if isinstance(exc, AppError)
                            else str(exc),
                        }
                    ],
                    "isError": True,
                }
            except Exception:
                app.logger.exception("Course MCP tool failed: %s", name)
                return error(-32603, "Tool execution failed")
        else:
            return error(-32601, "Method not found")
        return jsonify(jsonrpc="2.0", id=rid, result=result)
