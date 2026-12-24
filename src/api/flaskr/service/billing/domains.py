"""Custom domain binding helpers for creator billing v1.1."""

from __future__ import annotations

import ipaddress
import re
import socket
import ssl
from dataclasses import dataclass
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import dns.resolver
from flaskr.common.shifu_context import get_request_host, without_shifu_context
from flaskr.dao import db
from flaskr.dao.uow import app_context_scope, unit_of_work
from flaskr.service.common.models import raise_error, raise_param_error
from flaskr.service.config import get_config
from flaskr.util.datetime import now_utc
from flaskr.util.uuid import generate_id

from .consts import (
    BILLING_DOMAIN_BINDING_STATUS_DISABLED,
    BILLING_DOMAIN_BINDING_STATUS_FAILED,
    BILLING_DOMAIN_BINDING_STATUS_LABELS,
    BILLING_DOMAIN_BINDING_STATUS_PENDING,
    BILLING_DOMAIN_BINDING_STATUS_VERIFIED,
    BILLING_DOMAIN_SSL_STATUS_ACTIVE,
    BILLING_DOMAIN_SSL_STATUS_LABELS,
    BILLING_DOMAIN_SSL_STATUS_NOT_REQUESTED,
    BILLING_DOMAIN_SSL_STATUS_PROVISIONING,
    BILLING_DOMAIN_VERIFICATION_METHOD_DNS_TXT,
    BILLING_DOMAIN_VERIFICATION_METHOD_LABELS,
)
from .dtos import (
    BillingDomainBindingDTO,
    BillingDomainBindingsDTO,
    BillingDomainBindResultDTO,
    RuntimeBillingDomainDTO,
)
from .entitlements import resolve_creator_entitlement_state
from .models import BillingDomainBinding
from .primitives import is_billing_enabled
from .primitives import normalize_bid as _normalize_bid
from .value_objects import JsonObjectMap

if TYPE_CHECKING:
    from flask import Flask

_DOMAIN_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")

_DOMAIN_BINDING_ACTIONS = {"bind", "verify", "disable"}

_DOMAIN_VERIFICATION_METHOD_CODES = {
    label: code for code, label in BILLING_DOMAIN_VERIFICATION_METHOD_LABELS.items()
}


@dataclass(slots=True, frozen=True)
class DomainVerificationResult:
    """Capture the outcome of domain verification."""

    creator_bid: str
    action: str
    binding: BillingDomainBindingDTO

    def to_task_payload(self) -> dict[str, object]:
        """Serialize this result for task processing."""
        return {
            "creator_bid": self.creator_bid,
            "action": self.action,
            "binding": self.binding.__json__(),
        }

    def __getitem__(self, key: str) -> object:
        """Return a task-payload field by key."""
        return self.to_task_payload()[key]


def build_creator_domain_bindings(
    app: Flask,
    creator_bid: str,
) -> BillingDomainBindingsDTO:
    """Return the creator domain binding list and entitlement gate state."""
    normalized_creator_bid = _normalize_bid(creator_bid)
    with app.app_context():
        entitlement_state = resolve_creator_entitlement_state(normalized_creator_bid)
        custom_domain_enabled = bool(entitlement_state.custom_domain_enabled)
        rows = (
            BillingDomainBinding.query.filter(
                BillingDomainBinding.deleted == 0,
                BillingDomainBinding.creator_bid == normalized_creator_bid,
            )
            .order_by(
                BillingDomainBinding.status.asc(),
                BillingDomainBinding.updated_at.desc(),
                BillingDomainBinding.id.desc(),
            )
            .all()
        )
        return BillingDomainBindingsDTO(
            creator_bid=normalized_creator_bid,
            custom_domain_enabled=custom_domain_enabled,
            items=[
                _serialize_domain_binding(
                    row,
                    custom_domain_enabled=custom_domain_enabled,
                )
                for row in rows
            ],
        )


def manage_creator_domain_binding(
    app: Flask,
    creator_bid: str,
    payload: dict[str, object],
) -> BillingDomainBindResultDTO:
    """Bind, verify, or disable a creator custom domain."""
    normalized_creator_bid = _normalize_bid(creator_bid)
    action = _normalize_action(payload.get("action"))
    normalized_binding_bid = _normalize_bid(payload.get("domain_binding_bid"))
    normalized_host = normalize_domain_host(
        payload.get("host"),
        strict=action == "bind" and not normalized_binding_bid,
    )

    with app_context_scope(app), unit_of_work():
        entitlement_state = resolve_creator_entitlement_state(normalized_creator_bid)
        custom_domain_enabled = bool(entitlement_state.custom_domain_enabled)

        if action in {"bind", "verify"} and not custom_domain_enabled:
            raise_error("server.billing.customDomainDisabled")

        if action == "bind":
            binding = _bind_creator_domain(
                app,
                creator_bid=normalized_creator_bid,
                host=normalized_host,
                domain_binding_bid=normalized_binding_bid,
                verification_method=payload.get("verification_method"),
            )
        elif action == "verify":
            binding = _verify_creator_domain(
                app=app,
                creator_bid=normalized_creator_bid,
                host=normalized_host,
                domain_binding_bid=normalized_binding_bid,
                verification_token=payload.get("verification_token"),
            )
        else:
            binding = _disable_creator_domain(
                creator_bid=normalized_creator_bid,
                host=normalized_host,
                domain_binding_bid=normalized_binding_bid,
            )

        db.session.add(binding)
        return BillingDomainBindResultDTO(
            action=action,
            binding=_serialize_domain_binding(
                binding,
                custom_domain_enabled=custom_domain_enabled,
            ),
        )


def verify_domain_binding(
    app: Flask,
    *,
    creator_bid: str = "",
    domain_binding_bid: str = "",
    host: object = "",
    verification_token: object = "",
) -> DomainVerificationResult:
    """Verify one domain binding by business id or host for background tasks."""
    normalized_creator_bid = _normalize_bid(creator_bid)
    normalized_domain_binding_bid = _normalize_bid(domain_binding_bid)
    normalized_host = normalize_domain_host(host, strict=False)

    with app.app_context():
        binding = _load_domain_binding_for_task(
            creator_bid=normalized_creator_bid,
            domain_binding_bid=normalized_domain_binding_bid,
            host=normalized_host,
        )
        if binding is None:
            raise_error("server.billing.domainBindingNotFound")

        binding_creator_bid = _normalize_bid(binding.creator_bid)
        result = manage_creator_domain_binding(
            app,
            binding_creator_bid,
            {
                "action": "verify",
                "domain_binding_bid": binding.domain_binding_bid,
                "host": binding.host,
                "verification_token": (
                    _normalize_bid(verification_token)
                    or _normalize_bid(binding.verification_token)
                ),
            },
        )
        return DomainVerificationResult(
            creator_bid=binding_creator_bid,
            action=result.action,
            binding=result.binding,
        )


def resolve_creator_bid_by_host(app: Flask, host: object) -> str | None:
    """Resolve a verified creator custom domain back to creator_bid."""
    normalized_host = normalize_domain_host(host, strict=False)
    if not normalized_host or is_official_host(normalized_host):
        return None

    with app.app_context():
        binding = (
            BillingDomainBinding.query.filter(
                BillingDomainBinding.deleted == 0,
                BillingDomainBinding.host == normalized_host,
                BillingDomainBinding.status == BILLING_DOMAIN_BINDING_STATUS_VERIFIED,
                BillingDomainBinding.ssl_status == BILLING_DOMAIN_SSL_STATUS_ACTIVE,
            )
            .order_by(BillingDomainBinding.id.desc())
            .first()
        )
        if binding is None:
            return None

        entitlement_state = resolve_creator_entitlement_state(binding.creator_bid)
        if not bool(entitlement_state.custom_domain_enabled):
            return None

        return _normalize_bid(binding.creator_bid) or None


def resolve_effective_custom_origin(app: Flask, creator_bid: object) -> str | None:
    """Return the creator's effective custom-domain origin for building links.

    A binding is effective only when it is verified and the creator still has
    the ``custom_domain`` entitlement enabled. Returns ``https://<host>`` when a
    usable binding exists, otherwise ``None`` so callers fall back to the
    default public origin.
    """
    normalized_creator_bid = _normalize_bid(creator_bid)
    if not normalized_creator_bid:
        return None

    with app.app_context():
        entitlement_state = resolve_creator_entitlement_state(normalized_creator_bid)
        if not bool(entitlement_state.custom_domain_enabled):
            return None
        binding = (
            BillingDomainBinding.query.filter(
                BillingDomainBinding.deleted == 0,
                BillingDomainBinding.creator_bid == normalized_creator_bid,
                BillingDomainBinding.status == BILLING_DOMAIN_BINDING_STATUS_VERIFIED,
                BillingDomainBinding.ssl_status == BILLING_DOMAIN_SSL_STATUS_ACTIVE,
            )
            .order_by(BillingDomainBinding.id.desc())
            .first()
        )
        if binding is None:
            return None
        normalized_host = normalize_domain_host(binding.host, strict=False)
        if not normalized_host:
            return None
        return f"https://{normalized_host}"


def resolve_runtime_domain_result(
    app: Flask,
    host: object,
    *,
    creator_bid: str = "",
) -> RuntimeBillingDomainDTO:
    """Return runtime-config domain metadata for the current request host."""
    normalized_host = normalize_domain_host(host, strict=False)
    normalized_creator_bid = _normalize_bid(creator_bid)
    if not normalized_host or is_official_host(normalized_host):
        return RuntimeBillingDomainDTO(
            request_host=normalized_host or None,
            matched=False,
            is_custom_domain=False,
            creator_bid=normalized_creator_bid or None,
            domain_binding_bid=None,
            host=None,
            binding_status=None,
        )

    with app.app_context():
        binding = (
            BillingDomainBinding.query.filter(
                BillingDomainBinding.deleted == 0,
                BillingDomainBinding.host == normalized_host,
            )
            .order_by(BillingDomainBinding.id.desc())
            .first()
        )
        if binding is None:
            return RuntimeBillingDomainDTO(
                request_host=normalized_host,
                matched=False,
                is_custom_domain=False,
                creator_bid=normalized_creator_bid or None,
                domain_binding_bid=None,
                host=None,
                binding_status=None,
            )

        binding_creator_bid = _normalize_bid(binding.creator_bid)
        entitlement_state = resolve_creator_entitlement_state(binding_creator_bid)
        custom_domain_enabled = bool(entitlement_state.custom_domain_enabled)
        creator_matches = not normalized_creator_bid or (
            normalized_creator_bid == binding_creator_bid
        )
        is_custom_domain = bool(
            creator_matches
            and custom_domain_enabled
            and binding.status == BILLING_DOMAIN_BINDING_STATUS_VERIFIED
            and binding.ssl_status == BILLING_DOMAIN_SSL_STATUS_ACTIVE
        )
        return RuntimeBillingDomainDTO(
            request_host=normalized_host,
            matched=True,
            is_custom_domain=is_custom_domain,
            creator_bid=binding_creator_bid if is_custom_domain else None,
            domain_binding_bid=binding.domain_binding_bid if is_custom_domain else None,
            host=binding.host if is_custom_domain else None,
            binding_status=BILLING_DOMAIN_BINDING_STATUS_LABELS.get(
                binding.status,
                "pending",
            ),
        )


def resolve_checkout_domain(app: Flask) -> RuntimeBillingDomainDTO | None:
    """Resolve the verified checkout host and its account from one binding."""
    host = get_request_host()
    with without_shifu_context():
        if not host or not is_billing_enabled():
            return None
        domain = resolve_runtime_domain_result(app, host)
    return domain if domain.is_custom_domain else None


def resolve_checkout_creator_bid(app: Flask) -> str:
    """Select the effective domain account, leaving platform checkout unscoped."""
    domain = resolve_checkout_domain(app)
    return str(domain.creator_bid or "") if domain else ""


def is_official_host(host: str) -> bool:
    """Identify the configured platform site independently of course settings."""
    with without_shifu_context():
        official_host = normalize_domain_host(get_config("HOST_URL", ""), strict=False)
    return bool(
        official_host and normalize_domain_host(host, strict=False) == official_host
    )


def normalize_domain_host(value: object, *, strict: bool = True) -> str:
    """Normalize a host string into a lowercase custom-domain host."""
    raw = str(value or "").strip()
    if not raw:
        if strict:
            raise_param_error("host")
        return ""

    candidate = raw
    if "://" not in candidate:
        candidate = f"//{candidate}"
    parsed = urlsplit(candidate)
    host = str(parsed.hostname or "").strip().rstrip(".").lower()
    if not host:
        if strict:
            raise_param_error("host")
        return ""

    try:
        normalized_host = host.encode("idna").decode("ascii")
    except UnicodeError:
        if strict:
            raise_param_error("host")
        return ""

    if _is_invalid_host(normalized_host):
        if strict:
            raise_param_error("host")
        return ""

    return normalized_host


def _bind_creator_domain(
    app: Flask,
    *,
    creator_bid: str,
    host: str,
    domain_binding_bid: str,
    verification_method: object,
) -> BillingDomainBinding:
    if not host:
        raise_param_error("host")

    existing_host_binding = (
        BillingDomainBinding.query.filter(
            BillingDomainBinding.deleted == 0,
            BillingDomainBinding.host == host,
        )
        .order_by(BillingDomainBinding.id.desc())
        .first()
    )
    if (
        existing_host_binding is not None
        and _normalize_bid(existing_host_binding.creator_bid) != creator_bid
    ):
        raise_error("server.billing.domainHostConflict")

    binding = _load_creator_domain_binding(
        creator_bid=creator_bid,
        domain_binding_bid=domain_binding_bid,
        host=host,
    )
    if binding is None:
        binding = BillingDomainBinding(
            domain_binding_bid=generate_id(app),
            creator_bid=creator_bid,
            host=host,
        )
    reuse_verified_binding = (
        binding.status == BILLING_DOMAIN_BINDING_STATUS_VERIFIED
        and _normalize_bid(binding.host) == host
    )

    other_bindings = BillingDomainBinding.query.filter(
        BillingDomainBinding.deleted == 0,
        BillingDomainBinding.creator_bid == creator_bid,
        BillingDomainBinding.domain_binding_bid != binding.domain_binding_bid,
        BillingDomainBinding.status != BILLING_DOMAIN_BINDING_STATUS_DISABLED,
    ).all()
    for other in other_bindings:
        other.status = BILLING_DOMAIN_BINDING_STATUS_DISABLED

    if reuse_verified_binding:
        return binding

    binding.host = host
    binding.status = BILLING_DOMAIN_BINDING_STATUS_PENDING
    binding.verification_method = _normalize_verification_method(verification_method)
    binding.verification_token = generate_id(app)
    binding.last_verified_at = None
    binding.ssl_status = BILLING_DOMAIN_SSL_STATUS_NOT_REQUESTED
    binding.metadata_json = {
        **_as_dict(binding.metadata_json).to_metadata_json(),
        "verification_error": "",
        "verification_record_name": _build_verification_record_name(host),
        "verification_record_value": binding.verification_token,
        "cname_target": str(get_config("CUSTOM_DOMAIN_CNAME_TARGET", "") or ""),
        "updated_by": "creator_bind",
    }
    return binding


def _verify_creator_domain(
    *,
    app: Flask,
    creator_bid: str,
    host: str,
    domain_binding_bid: str,
    verification_token: object,
) -> BillingDomainBinding:
    binding = _load_creator_domain_binding(
        creator_bid=creator_bid,
        domain_binding_bid=domain_binding_bid,
        host=host,
    )
    if binding is None:
        raise_error("server.billing.domainBindingNotFound")

    metadata = _as_dict(binding.metadata_json).to_metadata_json()
    normalized_token = _normalize_bid(verification_token)
    verified = bool(
        app.testing
        and normalized_token
        and normalized_token == _normalize_bid(binding.verification_token)
    ) or _verify_domain_dns(binding, metadata)
    if verified:
        binding.status = BILLING_DOMAIN_BINDING_STATUS_VERIFIED
        binding.last_verified_at = now_utc()
        tls_ready = app.testing or _is_tls_ready(binding.host)
        binding.ssl_status = (
            BILLING_DOMAIN_SSL_STATUS_ACTIVE
            if tls_ready
            else BILLING_DOMAIN_SSL_STATUS_PROVISIONING
        )
        metadata["verification_error"] = ""
        metadata["ssl_error"] = "" if tls_ready else "certificate_not_ready"
        metadata["verified_by"] = "creator_verify"
    else:
        binding.status = BILLING_DOMAIN_BINDING_STATUS_FAILED
        metadata["verification_error"] = "token_mismatch"
    binding.metadata_json = metadata
    return binding


def _verify_domain_dns(
    binding: BillingDomainBinding, metadata: dict[str, object]
) -> bool:
    record_name = str(
        metadata.get("verification_record_name")
        or _build_verification_record_name(binding.host)
    )
    expected_token = str(binding.verification_token or "")
    try:
        txt_values = {
            b"".join(answer.strings).decode("utf-8")
            for answer in dns.resolver.resolve(record_name, "TXT", lifetime=5)
        }
    except Exception as exc:
        metadata["verification_error"] = f"txt_lookup_failed:{type(exc).__name__}"
        return False
    if expected_token not in txt_values:
        metadata["verification_error"] = "txt_token_not_found"
        return False

    cname_target = str(metadata.get("cname_target") or "").strip().rstrip(".").lower()
    if not cname_target:
        return True
    try:
        resolved_targets = {
            str(answer.target).rstrip(".").lower()
            for answer in dns.resolver.resolve(binding.host, "CNAME", lifetime=5)
        }
    except Exception as exc:
        metadata["verification_error"] = f"cname_lookup_failed:{type(exc).__name__}"
        return False
    if cname_target not in resolved_targets:
        metadata["verification_error"] = "cname_target_mismatch"
        return False
    return True


def _is_tls_ready(host: str) -> bool:
    """Return whether the host already presents a trusted matching certificate."""
    try:
        context = ssl.create_default_context()
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        with (
            socket.create_connection((host, 443), timeout=5) as connection,
            context.wrap_socket(connection, server_hostname=host),
        ):
            return True
    except (OSError, ssl.SSLError):
        return False


def _disable_creator_domain(
    *,
    creator_bid: str,
    host: str,
    domain_binding_bid: str,
) -> BillingDomainBinding:
    binding = _load_creator_domain_binding(
        creator_bid=creator_bid,
        domain_binding_bid=domain_binding_bid,
        host=host,
    )
    if binding is None:
        raise_error("server.billing.domainBindingNotFound")

    binding.status = BILLING_DOMAIN_BINDING_STATUS_DISABLED
    binding.metadata_json = {
        **_as_dict(binding.metadata_json).to_metadata_json(),
        "verification_error": "",
        "updated_by": "creator_disable",
    }
    return binding


def _load_creator_domain_binding(
    *,
    creator_bid: str,
    domain_binding_bid: str = "",
    host: str = "",
) -> BillingDomainBinding | None:
    query = BillingDomainBinding.query.filter(
        BillingDomainBinding.deleted == 0,
        BillingDomainBinding.creator_bid == creator_bid,
    )
    if domain_binding_bid:
        query = query.filter(
            BillingDomainBinding.domain_binding_bid == domain_binding_bid
        )
    elif host:
        query = query.filter(BillingDomainBinding.host == host)
    else:
        return None
    return query.order_by(BillingDomainBinding.id.desc()).first()


def _load_domain_binding_for_task(
    *,
    creator_bid: str = "",
    domain_binding_bid: str = "",
    host: str = "",
) -> BillingDomainBinding | None:
    query = BillingDomainBinding.query.filter(BillingDomainBinding.deleted == 0)
    if creator_bid:
        query = query.filter(BillingDomainBinding.creator_bid == creator_bid)
    if domain_binding_bid:
        query = query.filter(
            BillingDomainBinding.domain_binding_bid == domain_binding_bid
        )
    elif host:
        query = query.filter(BillingDomainBinding.host == host)
    else:
        raise_param_error("domain_binding_bid")
    return query.order_by(BillingDomainBinding.id.desc()).first()


def _serialize_domain_binding(
    row: BillingDomainBinding,
    *,
    custom_domain_enabled: bool = False,
) -> BillingDomainBindingDTO:
    metadata = _as_dict(row.metadata_json)
    verification_record_name = str(
        metadata.get("verification_record_name")
        or _build_verification_record_name(row.host)
    )
    verification_record_value = str(
        metadata.get("verification_record_value") or row.verification_token or ""
    )
    return BillingDomainBindingDTO(
        domain_binding_bid=row.domain_binding_bid,
        creator_bid=row.creator_bid,
        host=row.host,
        status=BILLING_DOMAIN_BINDING_STATUS_LABELS.get(row.status, "pending"),
        verification_method=BILLING_DOMAIN_VERIFICATION_METHOD_LABELS.get(
            row.verification_method,
            "dns_txt",
        ),
        verification_token=row.verification_token,
        verification_record_name=verification_record_name,
        verification_record_value=verification_record_value,
        last_verified_at=row.last_verified_at,
        ssl_status=BILLING_DOMAIN_SSL_STATUS_LABELS.get(
            row.ssl_status,
            "not_requested",
        ),
        is_effective=bool(
            custom_domain_enabled
            and row.status == BILLING_DOMAIN_BINDING_STATUS_VERIFIED
            and row.ssl_status == BILLING_DOMAIN_SSL_STATUS_ACTIVE
            and not is_official_host(row.host)
        ),
        metadata=metadata.to_metadata_json(),
    )


def _normalize_action(value: object) -> str:
    normalized = _normalize_bid(value) or "bind"
    if normalized not in _DOMAIN_BINDING_ACTIONS:
        raise_param_error("action")
    return normalized


def _normalize_verification_method(value: object) -> int:
    normalized = _normalize_bid(value)
    if not normalized:
        return BILLING_DOMAIN_VERIFICATION_METHOD_DNS_TXT
    if normalized in _DOMAIN_VERIFICATION_METHOD_CODES:
        return _DOMAIN_VERIFICATION_METHOD_CODES[normalized]
    try:
        method_code = int(normalized)
    except (TypeError, ValueError):
        raise_param_error("verification_method")
    if method_code not in BILLING_DOMAIN_VERIFICATION_METHOD_LABELS:
        raise_param_error("verification_method")
    return method_code


def _build_verification_record_name(host: str) -> str:
    return f"_ai-shifu.{host}"


def _is_invalid_host(host: str) -> bool:
    if len(host) > 255 or "." not in host:
        return True
    if host == "localhost":
        return True
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        return True
    labels = host.split(".")
    if any(not label or len(label) > 63 for label in labels):
        return True
    return any(_DOMAIN_LABEL_RE.fullmatch(label) is None for label in labels)


def _as_dict(value: object) -> JsonObjectMap:
    if isinstance(value, dict):
        return JsonObjectMap(values={str(key): item for key, item in value.items()})
    return JsonObjectMap()
