"""First-party public-client OAuth grants for the course MCP resource."""

import hashlib
import json
import re
import secrets
from base64 import urlsafe_b64encode
from collections.abc import Callable
from functools import wraps
from urllib.parse import parse_qsl, urlencode, urlsplit

from flask import Flask, Response, jsonify, redirect, request
from flask.typing import ResponseReturnValue
from flaskr.common.http import bypass_token_validation, sensitive_body
from flaskr.dao import get_redis_client
from redis import Redis
from redis.exceptions import RedisError

PUBLIC_CLIENT_AUTH = "none"
WORKBUDDY_CLIENT_NAMES = {"WorkBuddy Connector", "CodeBuddy"}
DISCOVERY_PATH = "/api/mcp/oauth/protected-resource"
BEARER_TYPE = "Bearer"
SCOPES = ("courses:read", "courses:write", "courses:publish", "analytics:read")
CODE_TTL = 300
ACCESS_TTL = 3600
REFRESH_TTL = 30 * 86400


INVALID_GRANT = "invalid_grant"
INVALID_REQUEST = "invalid_request"
TEMPORARILY_UNAVAILABLE = "temporarily_unavailable"


class GrantError(ValueError):
    """Represent a protocol error without including credentials."""

    def __init__(self, error: str, status: int = 400) -> None:
        """Keep only the protocol code and the matching HTTP status."""
        super().__init__(error)
        self.status = status


def site(app: Flask) -> str:
    """Use only the operator-configured origin for issuer and resource URLs."""
    value = str(
        app.config.get("MCP_PUBLIC_ORIGIN") or app.config.get("HOST_URL") or ""
    ).rstrip("/")
    parts = urlsplit(value)
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username
        or parts.password
        or parts.path
        or parts.query
        or parts.fragment
    ):
        raise GrantError(TEMPORARILY_UNAVAILABLE, 503)
    return value


def resource(app: Flask) -> str:
    """Return the canonical MCP resource under the public API ingress."""
    return site(app) + "/api/mcp"


def _key(app: Flask, kind: str, token: str) -> str:
    digest = hashlib.sha256(token.encode()).hexdigest()
    return f"{resource(app)}:{kind}:{digest}"


def _db() -> Redis:
    db = get_redis_client()
    if db is None:
        raise GrantError(TEMPORARILY_UNAVAILABLE, 503)
    return db


def _read(app: Flask, kind: str, token: str) -> dict:
    raw = _db().get(_key(app, kind, token))
    if not raw:
        raise GrantError(INVALID_GRANT)
    return json.loads(raw)


def _issue(app: Flask, kind: str, data: dict, ttl: int) -> str:
    token = secrets.token_urlsafe(32)
    _db().setex(_key(app, kind, token), ttl, json.dumps(data))
    return token


def _consume(app: Flask, kind: str, token: str, data: dict) -> None:
    # Immutable grants carry a single-use marker shared by all workers. Keeping
    # consumed refresh handles until expiry lets replay revoke the whole family.
    ttl = REFRESH_TTL if kind == "refresh" else CODE_TTL
    if not _db().set(_key(app, kind + "-used", token), "1", nx=True, ex=ttl):
        if kind == "refresh":
            _db().delete(_key(app, "family", data["family"]))
        raise GrantError(INVALID_GRANT)


def resolve_access(app: Flask, token: str) -> dict:
    """Require a live grant family and an access token for exactly this site."""
    data = _read(app, "access", token)
    _read(app, "family", data["family"])
    if data["resource"] != resource(app) or not _allowed_callback(
        app, data["redirect"], data.get("client_name", "")
    ):
        raise GrantError(INVALID_GRANT)
    return data


def _config_list(app: Flask, key: str) -> set[str]:
    return {
        value.strip()
        for value in str(app.config.get(key) or "").split(",")
        if value.strip()
    }


def _allowed_callback(app: Flask, uri: str, client_name: str = "") -> bool:
    if any(char.isspace() or ord(char) < 32 or char == "\\" for char in uri):
        return False
    try:
        parsed = urlsplit(uri)
        if not parsed.hostname or parsed.username or parsed.password or "#" in uri:
            return False
        if any(key in {"code", "state", "error"} for key, _ in parse_qsl(parsed.query)):
            return False
        port = parsed.port
    except ValueError:
        return False
    if uri in _config_list(app, "MCP_OAUTH_REDIRECT_URIS"):
        if parsed.scheme == "workbuddy":
            return (
                client_name in WORKBUDDY_CLIENT_NAMES
                and parsed.netloc == "workbuddy"
                and parsed.path.startswith("/mcp/")
                and parsed.path.endswith("/oauth/callback")
                and not parsed.query
            )
        return parsed.scheme == "https" or (
            parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "::1"}
        )
    if (
        client_name not in WORKBUDDY_CLIENT_NAMES
        or parsed.scheme != "https"
        or port not in (None, 443)
    ):
        return False
    host = parsed.hostname
    return any(
        host.endswith(pattern[1:]) if pattern.startswith("*.") else host == pattern
        for pattern in _config_list(app, "MCP_OAUTH_WORKBUDDY_REDIRECT_HOSTS")
    )


def _redirect_uri(uri: str, **params: str) -> str:
    parsed = urlsplit(uri)
    query = parse_qsl(parsed.query, keep_blank_values=True)
    return parsed._replace(query=urlencode([*query, *params.items()])).geturl()


def _cookie_name(ticket: str) -> str:
    return "__Host-shifu-mcp-" + ticket[:16]


def handle_cache_outage(
    view: Callable[[], ResponseReturnValue],
) -> Callable[[], ResponseReturnValue]:
    """Keep OAuth errors in protocol format while the grant store is offline."""

    @wraps(view)
    def wrapper() -> ResponseReturnValue:
        try:
            return view()
        except RedisError:
            return jsonify(error="temporarily_unavailable"), 503, {"Retry-After": "5"}

    return wrapper


def register_oauth(app: Flask) -> None:
    """Register discovery, public-client registration, consent and token endpoints."""

    @app.errorhandler(GrantError)
    def grant_error(error: GrantError) -> ResponseReturnValue:
        return jsonify(error=str(error)), error.status

    @app.get("/.well-known/oauth-authorization-server/api/mcp/oauth")
    @app.get("/api/mcp/oauth/.well-known/openid-configuration")
    @bypass_token_validation
    def course_mcp_issuer() -> ResponseReturnValue:
        api = resource(app) + "/oauth"
        return jsonify(
            issuer=api,
            authorization_endpoint=api + "/authorize",
            token_endpoint=api + "/token",
            registration_endpoint=api + "/register",
            revocation_endpoint=api + "/revoke",
            scopes_supported=SCOPES,
            response_types_supported=["code"],
            grant_types_supported=["authorization_code", "refresh_token"],
            token_endpoint_auth_methods_supported=["none"],
            code_challenge_methods_supported=["S256"],
        )

    @app.get("/.well-known/oauth-protected-resource/api/mcp")
    @app.get(DISCOVERY_PATH)
    @bypass_token_validation
    def course_mcp_resource() -> ResponseReturnValue:
        return jsonify(
            resource=resource(app),
            authorization_servers=[resource(app) + "/oauth"],
            scopes_supported=SCOPES,
            bearer_methods_supported=["header"],
        )

    @app.post("/api/mcp/oauth/register")
    @bypass_token_validation
    @sensitive_body(max_bytes=8192)
    @handle_cache_outage
    def course_mcp_register() -> ResponseReturnValue:
        data = request.get_json(silent=True)
        uris = data.get("redirect_uris") if isinstance(data, dict) else None
        client_name = data.get("client_name", "") if isinstance(data, dict) else ""
        if not isinstance(client_name, str):
            msg = "invalid_client_metadata"
            raise GrantError(msg)
        if (
            not isinstance(uris, list)
            or not 1 <= len(uris) <= 8
            or not all(
                isinstance(uri, str) and _allowed_callback(app, uri, client_name)
                for uri in uris
            )
        ):
            msg = "invalid_redirect_uri"
            raise GrantError(msg)
        if data.get("token_endpoint_auth_method", "none") != "none":
            msg = "invalid_client_metadata"
            raise GrantError(msg)
        # Public clients have no secret; identical approved callbacks share a stable id.
        client = hashlib.sha256(
            json.dumps([client_name, sorted(set(uris))]).encode()
        ).hexdigest()
        _db().set(
            _key(app, "client", client),
            json.dumps({"uris": uris, "name": client_name}),
        )
        return jsonify(
            client_id=client,
            redirect_uris=uris,
            token_endpoint_auth_method=PUBLIC_CLIENT_AUTH,
            grant_types=["authorization_code", "refresh_token"],
            response_types=["code"],
        ), 201

    @app.get("/api/mcp/oauth/authorize")
    @bypass_token_validation
    @sensitive_body()
    @handle_cache_outage
    def course_mcp_authorize() -> ResponseReturnValue:
        args = request.args
        client, uri = args.get("client_id", ""), args.get("redirect_uri", "")
        registered = _read(app, "client", client)
        client_name = registered.get("name", "")
        if uri not in registered["uris"] or not _allowed_callback(
            app, uri, client_name
        ):
            msg = "invalid_client"
            raise GrantError(msg)
        scopes = args.get("scope", " ".join(SCOPES)).split()
        challenge = args.get("code_challenge", "")
        if (
            args.get("response_type") != "code"
            or args.get("code_challenge_method") != "S256"
            or not re.fullmatch(r"[A-Za-z0-9_-]{43}", challenge)
            or not scopes
            or not set(scopes) <= set(SCOPES)
            or args.get("resource") != resource(app)
        ):
            raise GrantError(INVALID_REQUEST)
        browser = secrets.token_urlsafe(32)
        ticket = _issue(
            app,
            "pending",
            {
                "client": client,
                "client_name": client_name,
                "redirect": uri,
                "scope": " ".join(scopes),
                "challenge": challenge,
                "state": args.get("state", ""),
                "resource": resource(app),
                "browser": hashlib.sha256(browser.encode()).hexdigest(),
            },
            CODE_TTL,
        )
        response = redirect(site(app) + "/login/mcp?request=" + ticket, code=302)
        response.set_cookie(
            _cookie_name(ticket),
            browser,
            secure=True,
            httponly=True,
            samesite="Lax",
            max_age=CODE_TTL,
            path="/",
        )
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.route("/api/mcp/oauth/consent", methods=["GET", "POST"])
    @sensitive_body(max_bytes=8192)
    @handle_cache_outage
    def course_mcp_consent() -> ResponseReturnValue:
        ticket = request.args.get("request", "")
        pending = _read(app, "pending", ticket)
        cookie = request.cookies.get(_cookie_name(ticket), "")
        if not secrets.compare_digest(
            hashlib.sha256(cookie.encode()).hexdigest(), pending["browser"]
        ):
            raise GrantError(INVALID_REQUEST)
        if request.method == "GET":
            callback = urlsplit(pending["redirect"])
            return jsonify(
                client="WorkBuddy"
                if callback.scheme == "workbuddy"
                else callback.netloc,
                scope=pending["scope"],
            )
        body = request.get_json(silent=True)
        if (
            request.headers.get("Origin") != site(app)
            or not isinstance(body, dict)
            or type(body.get("approve")) is not bool
        ):
            raise GrantError(INVALID_REQUEST)
        _consume(app, "pending", ticket, pending)
        params = {"state": pending["state"]} if pending["state"] else {}
        if body["approve"] and request.user.is_creator:
            data = {
                k: pending[k]
                for k in (
                    "client",
                    "client_name",
                    "redirect",
                    "resource",
                    "scope",
                    "challenge",
                )
            }
            data["user"] = request.user.user_id
            params["code"] = _issue(app, "code", data, CODE_TTL)
        else:
            params["error"] = "access_denied"
        response = jsonify(redirect_uri=_redirect_uri(pending["redirect"], **params))
        response.delete_cookie(
            _cookie_name(ticket), path="/", secure=True, httponly=True, samesite="Lax"
        )
        return response

    @app.post("/api/mcp/oauth/token")
    @bypass_token_validation
    @sensitive_body(max_bytes=8192)
    @handle_cache_outage
    def course_mcp_token() -> ResponseReturnValue:
        args = request.form
        kind = {"authorization_code": "code", "refresh_token": "refresh"}.get(
            args.get("grant_type")
        )
        if not kind:
            msg = "unsupported_grant_type"
            raise GrantError(msg)
        token = args.get("code" if kind == "code" else "refresh_token", "")
        data = _read(app, kind, token)
        if (
            data["client"] != args.get("client_id")
            or data["resource"] != args.get("resource")
            or data["resource"] != resource(app)
            or not _allowed_callback(app, data["redirect"], data.get("client_name", ""))
        ):
            raise GrantError(INVALID_GRANT)
        if kind == "code":
            verifier = args.get("code_verifier", "")
            if not re.fullmatch(r"[A-Za-z0-9._~-]{43,128}", verifier):
                raise GrantError(INVALID_GRANT)
            expected = (
                urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
                .decode()
                .rstrip("=")
            )
            if (
                not secrets.compare_digest(data["challenge"], expected)
                or args.get("redirect_uri") != data["redirect"]
            ):
                raise GrantError(INVALID_GRANT)
        else:
            _read(app, "family", data["family"])
        scopes = args.get("scope", data["scope"]).split()
        if not scopes or not set(scopes) <= set(data["scope"].split()):
            msg = "invalid_scope"
            raise GrantError(msg)
        _consume(app, kind, token, data)
        if kind == "code":
            data.pop("challenge")
            data["family"] = _issue(app, "family", {}, REFRESH_TTL)
        data["scope"] = " ".join(scopes)
        return jsonify(
            access_token=_issue(app, "access", data, ACCESS_TTL),
            token_type=BEARER_TYPE,
            refresh_token=_issue(app, "refresh", data, REFRESH_TTL),
            expires_in=ACCESS_TTL,
            scope=data["scope"],
        )

    @app.post("/api/mcp/oauth/revoke")
    @bypass_token_validation
    @sensitive_body(max_bytes=8192)
    @handle_cache_outage
    def course_mcp_revoke() -> ResponseReturnValue:
        token = request.form.get("token", "")
        for kind in ("refresh", "access"):
            raw = _db().get(_key(app, kind, token))
            if raw:
                data = json.loads(raw)
                if data["client"] == request.form.get("client_id"):
                    _db().delete(_key(app, "family", data["family"]))
                break
        return Response(status=200)

    @app.before_request
    def course_mcp_availability() -> ResponseReturnValue | None:
        if request.path.startswith("/api/mcp") or request.endpoint in {
            "course_mcp_issuer",
            "course_mcp_resource",
        }:
            if not (
                _config_list(app, "MCP_OAUTH_REDIRECT_URIS")
                or _config_list(app, "MCP_OAUTH_WORKBUDDY_REDIRECT_HOSTS")
            ):
                return jsonify(error="temporarily_unavailable"), 503
            try:
                site(app)
                _db()
            except (GrantError, RedisError):
                return jsonify(error="temporarily_unavailable"), 503
        return None
