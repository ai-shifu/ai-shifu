"""First-party public-client OAuth grants for the course MCP resource."""

import hashlib
import json
import re
import secrets
import time
from base64 import urlsafe_b64encode
from collections.abc import Callable
from functools import wraps
from urllib.parse import parse_qsl, urlencode, urlsplit

from flask import Flask, Response, jsonify, redirect, request
from flask.typing import ResponseReturnValue
from flaskr.common.http import bypass_token_validation, sensitive_body
from flaskr.dao import get_redis_client
from itsdangerous import BadData, URLSafeSerializer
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
MAX_REDIRECTS = 8
CLIENT_PREFIX = "mcp1."
# Only the compatibility cache ages out. Authorization verifies signed IDs directly.
REGISTRATION_CACHE_TTL = 30 * 86400
REGISTRATION_WINDOW = 3600
NEW_CLIENTS_PER_WINDOW = 120
PUBLIC_OAUTH_BROWSER_ENDPOINTS = frozenset(
    {
        "course_mcp_issuer",
        "course_mcp_resource",
        "course_mcp_register",
        "course_mcp_token",
        "course_mcp_revoke",
    }
)


INVALID_CLIENT = "invalid_client"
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
        raise GrantError(INVALID_CLIENT if kind == "client" else INVALID_GRANT)
    return json.loads(raw)


def _issue(app: Flask, kind: str, data: dict, ttl: int) -> str:
    token = secrets.token_urlsafe(32)
    _db().setex(_key(app, kind, token), ttl, json.dumps(data))
    return token


def _consume(
    app: Flask, kind: str, token: str, data: dict, *, marker: str = "1"
) -> None:
    # Immutable grants carry a single-use marker shared by all workers. Keeping
    # consumed refresh handles until expiry lets replay revoke the whole family.
    ttl = REFRESH_TTL if kind == "refresh" else CODE_TTL
    cache = _db()
    used_key = _key(app, kind + "-used", token)
    if not cache.set(used_key, marker, nx=True, ex=ttl):
        if kind == "refresh":
            cache.delete(_key(app, "family", data["family"]))
        elif kind == "code":
            previous_family = cache.get(used_key)
            if isinstance(previous_family, bytes):
                previous_family = previous_family.decode("ascii")
            if isinstance(previous_family, str) and previous_family != "1":
                cache.delete(_key(app, "family", previous_family))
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


def is_allowed_browser_origin(app: Flask, origin: str) -> bool:
    """Allow the site and exact configured HTTPS browser origins."""
    return origin == site(app) or (
        origin.startswith("https://")
        and origin in _config_list(app, "MCP_ALLOWED_ORIGINS")
    )


def _matches_callback_host(host: str, patterns: set[str]) -> bool:
    """Accept a DNS name or a complete subdomain of a trusted suffix."""
    # Validate a fully qualified name without its root dot. Keep the dot
    # for policy comparison so operators must explicitly allow that spelling.
    dns_name = host.removesuffix(".")
    if len(dns_name) > 253 or not all(
        re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
        for label in dns_name.split(".")
    ):
        return False
    return any(
        host.endswith(pattern[1:]) if pattern.startswith("*.") else host == pattern
        for pattern in (item.lower() for item in patterns)
    )


def _allowed_callback(app: Flask, uri: str, client_name: str = "") -> bool:
    if any(char.isspace() or ord(char) < 32 or char == "\\" for char in uri):
        return False
    try:
        parsed = urlsplit(uri)
        if (
            not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or "#" in uri
        ):
            return False
        if any(
            key in {"code", "state", "error"}
            for key, _ in parse_qsl(parsed.query, keep_blank_values=True)
        ):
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
    if parsed.scheme == "http":
        return (
            app.config.get("MCP_OAUTH_ALLOW_LOOPBACK") is True
            and port is not None
            and port > 0
            and parsed.netloc in {f"127.0.0.1:{port}", f"[::1]:{port}"}
        )
    host = parsed.hostname
    if (
        parsed.scheme != "https"
        or not parsed.netloc.isascii()
        or parsed.netloc.lower() not in {host, f"{host}:443"}
    ):
        return False
    hosts = _config_list(app, "MCP_OAUTH_REDIRECT_HOSTS")
    if client_name in WORKBUDDY_CLIENT_NAMES:
        hosts.update(_config_list(app, "MCP_OAUTH_WORKBUDDY_REDIRECT_HOSTS"))
    return _matches_callback_host(host, hosts)


def _legacy_client_id(name: str, uris: list[str]) -> str:
    """Preserve the original identifier for clients registered before the upgrade."""
    return hashlib.sha256(json.dumps([name, sorted(set(uris))]).encode()).hexdigest()


def _client_serializer(app: Flask) -> URLSafeSerializer:
    # The signature binds the registration to one resource, with no timestamp.
    return URLSafeSerializer(
        app.config["SECRET_KEY"],
        salt=f"course-mcp-client-v1:{resource(app)}",
        signer_kwargs={"digest_method": hashlib.sha256},
    )


def _callback_digest(uri: str) -> str:
    return urlsafe_b64encode(hashlib.sha256(uri.encode()).digest()).decode().rstrip("=")


def _signed_client_id(app: Flask, name: str, uris: list[str]) -> str:
    # Keep arbitrary names and callback URLs out of public IDs. Only the two
    # host labels used by the callback policy need to be recovered verbatim.
    registration = {
        "name": name if name in WORKBUDDY_CLIENT_NAMES else "",
        "identity": _legacy_client_id(name, uris),
        "callbacks": sorted({_callback_digest(uri) for uri in uris}),
    }
    return CLIENT_PREFIX + _client_serializer(app).dumps(registration)


def _registered_client_name(app: Flask, client: str, uri: str) -> str:
    """Verify exact membership before applying the current callback policy."""
    if client.startswith(CLIENT_PREFIX) and len(client) <= 1024 and client.isascii():
        try:
            registration = _client_serializer(app).loads(client[len(CLIENT_PREFIX) :])
        except BadData as exc:
            raise GrantError(INVALID_CLIENT) from exc
        if _callback_digest(uri) in registration["callbacks"]:
            return registration["name"]
    elif re.fullmatch(r"[a-f0-9]{64}", client):
        registered = _read(app, "client", client)
        if uri in registered["uris"]:
            return registered.get("name", "")
    raise GrantError(INVALID_CLIENT)


def _registration_response(client: str, uris: list[str]) -> ResponseReturnValue:
    return jsonify(
        client_id=client,
        redirect_uris=uris,
        token_endpoint_auth_method=PUBLIC_CLIENT_AUTH,
        grant_types=["authorization_code", "refresh_token"],
        response_types=["code"],
    ), 201


def _redirect_uri(uri: str, **params: str) -> str:
    parsed = urlsplit(uri)
    query = parse_qsl(parsed.query, keep_blank_values=True)
    return parsed._replace(query=urlencode([*query, *params.items()])).geturl()


def _cookie_name(browser_digest: str) -> str:
    return "__Host-shifu-mcp-" + browser_digest[:16]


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

    @app.after_request
    def allow_public_oauth_browser(response: Response) -> Response:
        if request.endpoint in PUBLIC_OAUTH_BROWSER_ENDPOINTS:
            response.vary.add("Origin")
            origin = request.headers.get("Origin")
            try:
                allowed = origin and is_allowed_browser_origin(app, origin)
            except GrantError:
                return response
            if allowed:
                response.headers["Access-Control-Allow-Origin"] = origin
                if request.method == "OPTIONS":
                    response.headers["Access-Control-Allow-Methods"] = (
                        response.headers.get("Allow", "GET, POST, OPTIONS")
                    )
                    response.headers["Access-Control-Allow-Headers"] = (
                        "Accept, Content-Type, Authorization"
                    )
        return response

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
        if not isinstance(client_name, str) or len(client_name) > 128:
            msg = "invalid_client_metadata"
            raise GrantError(msg)
        if (
            not isinstance(uris, list)
            or not 1 <= len(uris) <= MAX_REDIRECTS
            or not all(
                isinstance(uri, str)
                and len(uri) <= 512
                and _allowed_callback(app, uri, client_name)
                for uri in uris
            )
        ):
            msg = "invalid_redirect_uri"
            raise GrantError(msg)
        if data.get("token_endpoint_auth_method", "none") != "none":
            msg = "invalid_client_metadata"
            raise GrantError(msg)
        cache = _db()
        record = json.dumps({"uris": uris, "name": client_name})
        legacy = _legacy_client_id(client_name, uris)
        # Preserve existing legacy IDs without creating permanent keys.
        has_legacy = cache.set(_key(app, "client", legacy), record, xx=True)
        client = _signed_client_id(app, client_name, uris)
        client_key = _key(app, "client", client)
        # An older replica may have registered the same callbacks after us.
        # A recent grant can outlive the signed ID's compatibility copy.
        if not (
            cache.exists(client_key) or cache.exists(_key(app, "signed-grant", client))
        ):
            if has_legacy:
                return _registration_response(legacy, uris)
            window = int(time.time()) // REGISTRATION_WINDOW
            budget_key = _key(app, "registration-window", str(window))
            cache.set(budget_key, 0, nx=True, ex=2 * REGISTRATION_WINDOW)
            if cache.incr(budget_key) > NEW_CLIENTS_PER_WINDOW:
                return (
                    jsonify(error="temporarily_unavailable"),
                    429,
                    {"Retry-After": str(REGISTRATION_WINDOW)},
                )
        # Older replicas can still authorize a newly issued ID during rollout.
        cache.setex(client_key, REGISTRATION_CACHE_TTL, record)
        return _registration_response(client, uris)

    @app.get("/api/mcp/oauth/authorize")
    @bypass_token_validation
    @sensitive_body()
    @handle_cache_outage
    def course_mcp_authorize() -> ResponseReturnValue:
        args = request.args
        client, uri = args.get("client_id", ""), args.get("redirect_uri", "")
        client_name = _registered_client_name(app, client, uri)
        if not _allowed_callback(app, uri, client_name):
            raise GrantError(INVALID_CLIENT)
        scopes = args.get("scope", " ".join(SCOPES)).split()
        challenge = args.get("code_challenge", "")
        state = args.get("state")
        error = None
        if args.get("response_type") != "code":
            error = "unsupported_response_type"
        elif not scopes or not set(scopes) <= set(SCOPES):
            error = "invalid_scope"
        elif (
            args.get("code_challenge_method") != "S256"
            or not re.fullmatch(r"[A-Za-z0-9_-]{43}", challenge)
            or args.get("resource") != resource(app)
        ):
            error = INVALID_REQUEST
        if error:
            parameters = {"error": error}
            if state is not None:
                parameters["state"] = state
            return redirect(_redirect_uri(uri, **parameters), code=302)
        if not client.startswith(CLIENT_PREFIX):
            _db().persist(_key(app, "client", client))
        browser = secrets.token_urlsafe(32)
        browser_digest = hashlib.sha256(browser.encode()).hexdigest()
        ticket = _issue(
            app,
            "pending",
            {
                "client": client,
                "client_name": client_name,
                "redirect": uri,
                "scope": " ".join(scopes),
                "challenge": challenge,
                "state": state or "",
                "resource": resource(app),
                "browser": browser_digest,
            },
            CODE_TTL,
        )
        response = redirect(site(app) + "/login/mcp?request=" + ticket, code=302)
        response.set_cookie(
            _cookie_name(browser_digest),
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
        cookie_name = _cookie_name(pending["browser"])
        cookie = request.cookies.get(cookie_name, "")
        if not secrets.compare_digest(
            hashlib.sha256(cookie.encode()).hexdigest(), pending["browser"]
        ):
            raise GrantError(INVALID_REQUEST)
        # Configuration may have changed while the consent page was open.
        if not _allowed_callback(
            app, pending["redirect"], pending.get("client_name", "")
        ):
            raise GrantError(INVALID_CLIENT)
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
            cookie_name, path="/", secure=True, httponly=True, samesite="Lax"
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
        remaining = REFRESH_TTL
        if kind == "refresh":
            remaining = _db().ttl(_key(app, "family", data["family"]))
            if remaining <= 0:
                raise GrantError(INVALID_GRANT)
        scopes = args.get("scope", data["scope"]).split()
        if not scopes or not set(scopes) <= set(data["scope"].split()):
            msg = "invalid_scope"
            raise GrantError(msg)
        if kind == "code":
            # Publish the family before claiming the code. A concurrent replay
            # may delete it, but a conditional extension can never recreate it.
            family = _issue(app, "family", {}, CODE_TTL)
            family_key = _key(app, "family", family)
            try:
                _consume(app, kind, token, data, marker=family)
            except GrantError:
                _db().delete(family_key)
                raise
            if not _db().set(family_key, "{}", xx=True, ex=REFRESH_TTL):
                raise GrantError(INVALID_GRANT)
            if data["client"].startswith(CLIENT_PREFIX):
                # Prefer this ID on repeat registration for the lifetime of
                # the newest grant. Older grants must not shorten this window.
                _db().setex(_key(app, "signed-grant", data["client"]), REFRESH_TTL, "1")
            data.pop("challenge")
            data["family"] = family
        else:
            _consume(app, kind, token, data)
        data["scope"] = " ".join(scopes)
        access_ttl = min(ACCESS_TTL, remaining)
        response = jsonify(
            access_token=_issue(app, "access", data, access_ttl),
            token_type=BEARER_TYPE,
            refresh_token=_issue(app, "refresh", data, remaining),
            expires_in=access_ttl,
            scope=data["scope"],
        )
        response.headers["Pragma"] = "no-cache"
        return response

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
                or _config_list(app, "MCP_OAUTH_REDIRECT_HOSTS")
                or app.config.get("MCP_OAUTH_ALLOW_LOOPBACK") is True
                or _config_list(app, "MCP_OAUTH_WORKBUDDY_REDIRECT_HOSTS")
            ):
                return jsonify(error="temporarily_unavailable"), 503
            try:
                site(app)
                _db()
            except (GrantError, RedisError):
                return jsonify(error="temporarily_unavailable"), 503
        if request.endpoint in PUBLIC_OAUTH_BROWSER_ENDPOINTS:
            origin = request.headers.get("Origin")
            if origin and not is_allowed_browser_origin(app, origin):
                return Response(status=403)
        return None
