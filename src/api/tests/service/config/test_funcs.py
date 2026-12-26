"""Unit tests for config service functions."""

import importlib
import sys
from unittest.mock import MagicMock, patch

import flaskr
import flaskr.plugins as flaskr_plugins
import pytest
from flask import Flask
from flaskr.route import config as config_route
from flaskr.service.billing.dtos import (
    RuntimeBillingBrandingDTO,
    RuntimeBillingContextDTO,
    RuntimeBillingDomainDTO,
    RuntimeBillingEntitlementsDTO,
)
from flaskr.service.config.funcs import (
    ConfigCache,
    _decrypt_config,
    _encrypt_config,
    _get_config_cache_key,
    _get_config_lock_key,
    _get_fernet,
    _get_fernet_key,
    add_config,
    config_overrides,
    get_config,
    has_config_override,
    update_config,
)
from flaskr.util.datetime import now_utc
from sqlalchemy.exc import SQLAlchemyError


@pytest.fixture
def app() -> object:
    """Provide a minimal Flask app without importing the full backend stack."""
    from flaskr.dao import db

    flask_app = Flask(__name__)
    flask_app.config.update(
        TESTING=True,
        SECRET_KEY="test-secret-key",
        REDIS_KEY_PREFIX="test:",
        SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
        SQLALCHEMY_BINDS={
            "ai_shifu_saas": "sqlite:///:memory:",
            "ai_shifu_admin": "sqlite:///:memory:",
        },
    )
    db.init_app(flask_app)
    with flask_app.app_context():
        db.create_all()
    return flask_app


@pytest.fixture(autouse=True)
def disable_explicit_env_override(monkeypatch: object) -> None:
    """Default test posture: config helpers should read/write DB-backed values."""
    monkeypatch.setattr(
        "flaskr.service.config.funcs.has_explicit_env_override",
        lambda _key: False,
    )


def test_service_config_package_exports_override_helpers(app: object) -> None:
    """The package-level config API should expose override helpers for plugins."""
    from flaskr.service.config import (
        config_overrides as package_config_overrides,
    )
    from flaskr.service.config import (
        get_config as package_get_config,
    )
    from flaskr.service.config import (
        has_config_override as package_has_config_override,
    )

    with app.app_context():
        assert package_has_config_override("runtime_key") is False
        with package_config_overrides({"runtime_key": "override-from-package"}):
            assert package_has_config_override("runtime_key") is True
            assert package_get_config("runtime_key", "default-value") == (
                "override-from-package"
            )
        assert package_has_config_override("runtime_key") is False


def test_runtime_config_smoke_keeps_plugin_config_exports_compatible(
    app: object, monkeypatch: object, tmp_path: object, request: object
) -> None:
    """Smoke-test plugin import compatibility through the runtime-config route."""
    plugin_root = (
        tmp_path
        / "flaskr"
        / "plugins"
        / "ai_shifu_saas_plugin"
        / "src"
        / "service"
        / "config"
    )
    plugin_root.mkdir(parents=True)

    package_files = [
        tmp_path / "flaskr" / "__init__.py",
        tmp_path / "flaskr" / "plugins" / "__init__.py",
        tmp_path / "flaskr" / "plugins" / "ai_shifu_saas_plugin" / "__init__.py",
        tmp_path
        / "flaskr"
        / "plugins"
        / "ai_shifu_saas_plugin"
        / "src"
        / "__init__.py",
        tmp_path
        / "flaskr"
        / "plugins"
        / "ai_shifu_saas_plugin"
        / "src"
        / "service"
        / "__init__.py",
        plugin_root / "__init__.py",
    ]
    for package_file in package_files:
        package_file.write_text("", encoding="utf-8")

    (plugin_root / "funcs.py").write_text(
        """
from flaskr.service.config import config_overrides, get_config, has_config_override


def build_runtime_branding():
    assert has_config_override("LOGO_WIDE_URL") is False
    with config_overrides(
        {
            "LOGO_WIDE_URL": "https://plugin.example.com/logo-wide.png",
            "LOGO_SQUARE_URL": "https://plugin.example.com/logo-square.png",
            "FAVICON_URL": "https://plugin.example.com/favicon.ico",
            "HOME_URL": "https://plugin.example.com/home",
            "CONTACT_US_URL": "https://plugin.example.com/contact",
        }
    ):
        return {
            "override_seen": has_config_override("LOGO_WIDE_URL"),
            "logo_wide_url": get_config("LOGO_WIDE_URL", ""),
            "logo_square_url": get_config("LOGO_SQUARE_URL", ""),
            "favicon_url": get_config("FAVICON_URL", ""),
            "home_url": get_config("HOME_URL", ""),
            "contact_us_url": get_config("CONTACT_US_URL", ""),
        }
""".strip(),
        encoding="utf-8",
    )

    plugin_package_root = tmp_path / "flaskr"
    plugin_namespace_root = plugin_package_root / "plugins"
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setattr(
        flaskr,
        "__path__",
        [*flaskr.__path__, str(plugin_package_root)],
    )
    monkeypatch.setattr(
        flaskr_plugins,
        "__path__",
        [*flaskr_plugins.__path__, str(plugin_namespace_root)],
    )
    importlib.invalidate_caches()

    module_name = "flaskr.plugins.ai_shifu_saas_plugin.src.service.config.funcs"

    def cleanup_plugin_modules() -> None:
        for cached_module in list(sys.modules):
            if cached_module.startswith("flaskr.plugins.ai_shifu_saas_plugin"):
                sys.modules.pop(cached_module, None)

    request.addfinalizer(cleanup_plugin_modules)
    cleanup_plugin_modules()

    plugin_module = importlib.import_module(module_name)
    plugin_branding = plugin_module.build_runtime_branding()

    assert plugin_branding["override_seen"] is True
    assert (
        plugin_branding["logo_wide_url"] == "https://plugin.example.com/logo-wide.png"
    )

    monkeypatch.setattr(
        config_route,
        "build_google_oauth_callback_url",
        lambda: "https://app.example.com/login/google-callback",
    )
    monkeypatch.setattr(config_route, "get_config", lambda _key, default="": default)
    monkeypatch.setattr(config_route, "is_billing_enabled", lambda: True)

    runtime_billing_context = RuntimeBillingContextDTO(
        entitlements=RuntimeBillingEntitlementsDTO(
            branding_enabled=True,
            custom_domain_enabled=False,
            priority_class="priority",
            analytics_tier="advanced",
            support_tier="business_hours",
        ),
        branding=RuntimeBillingBrandingDTO(
            logo_wide_url=plugin_branding["logo_wide_url"],
            logo_square_url=plugin_branding["logo_square_url"],
            favicon_url=plugin_branding["favicon_url"],
            home_url=plugin_branding["home_url"],
            contact_us_url=plugin_branding["contact_us_url"],
        ),
        domain=RuntimeBillingDomainDTO(
            request_host="app.example.com",
            matched=False,
            is_custom_domain=False,
            creator_bid="creator-plugin",
        ),
    )

    def build_runtime_context(
        flask_app: object,
        creator_bid: str,
        request_host: str,
        course_creator_bid: str = "",
        shifu_bid: str = "",
    ) -> object:
        del flask_app, creator_bid, request_host, course_creator_bid, shifu_bid
        return runtime_billing_context

    def build_default_runtime_context(creator_bid: str, request_host: str) -> object:
        del creator_bid, request_host
        return runtime_billing_context

    monkeypatch.setattr(
        config_route,
        "build_runtime_billing_context",
        build_runtime_context,
    )
    monkeypatch.setattr(
        config_route,
        "build_default_runtime_billing_context",
        build_default_runtime_context,
    )

    config_route.register_config_handler(app, "/api")
    response = app.test_client().get("/api/runtime-config?creator_bid=creator-plugin")

    assert response.status_code == 200
    payload = response.get_json(force=True)
    assert payload["code"] == 0
    assert payload["data"]["logoWideUrl"] == plugin_branding["logo_wide_url"]
    assert (
        payload["data"]["branding"]["logo_wide_url"] == plugin_branding["logo_wide_url"]
    )
    assert payload["data"]["homeUrl"] == plugin_branding["home_url"]
    assert payload["data"]["contactUsUrl"] == plugin_branding["contact_us_url"]


class TestFernetKeyGeneration:
    """Test Fernet key generation functions."""

    def test_get_fernet_key_with_valid_secret_key(self, app: object) -> None:
        """Test generating Fernet key from valid SECRET_KEY."""
        with app.app_context():
            app.config["SECRET_KEY"] = "test-secret-key-12345"
            key = _get_fernet_key(app)
            assert key is not None
            assert isinstance(key, bytes)
            assert len(key) == 44  # Base64 encoded 32-byte key

    def test_get_fernet_key_with_missing_secret_key(self, app: object) -> None:
        """Test that missing SECRET_KEY raises ValueError."""
        with app.app_context():
            # Save original SECRET_KEY if exists
            original_secret_key = app.config.pop("SECRET_KEY", None)
            try:
                # Ensure SECRET_KEY is not in config or is empty
                app.config["SECRET_KEY"] = ""
                with pytest.raises(ValueError, match="SECRET_KEY is not configured"):
                    _get_fernet_key(app)
            finally:
                # Restore original SECRET_KEY
                if original_secret_key:
                    app.config["SECRET_KEY"] = original_secret_key

    def test_get_fernet_key_with_empty_secret_key(self, app: object) -> None:
        """Test that empty SECRET_KEY raises ValueError."""
        with app.app_context():
            app.config["SECRET_KEY"] = ""
            with pytest.raises(ValueError, match="SECRET_KEY is not configured"):
                _get_fernet_key(app)

    def test_get_fernet_returns_fernet_instance(self, app: object) -> None:
        """Test that _get_fernet returns a Fernet instance."""
        with app.app_context():
            app.config["SECRET_KEY"] = "test-secret-key-12345"
            fernet = _get_fernet(app)
            assert fernet is not None
            # Fernet instance should have encrypt and decrypt methods
            assert hasattr(fernet, "encrypt")
            assert hasattr(fernet, "decrypt")


class TestEncryptionDecryption:
    """Test encryption and decryption functions."""

    def test_encrypt_config_encrypts_value(self, app: object) -> None:
        """Test that _encrypt_config encrypts plain text value."""
        with app.app_context():
            app.config["SECRET_KEY"] = "test-secret-key-12345"
            plain_value = "sensitive-data-123"
            encrypted = _encrypt_config(app, plain_value)
            assert encrypted is not None
            assert isinstance(encrypted, str)
            assert encrypted != plain_value
            assert len(encrypted) > 0

    def test_decrypt_config_decrypts_value(self, app: object) -> None:
        """Test that _decrypt_config decrypts encrypted value."""
        with app.app_context():
            app.config["SECRET_KEY"] = "test-secret-key-12345"
            plain_value = "sensitive-data-123"
            encrypted = _encrypt_config(app, plain_value)
            decrypted = _decrypt_config(app, encrypted)
            assert decrypted == plain_value

    def test_encrypt_decrypt_roundtrip(self, app: object) -> None:
        """Test that encrypt-decrypt roundtrip preserves original value."""
        with app.app_context():
            app.config["SECRET_KEY"] = "test-secret-key-12345"
            test_values = [
                "simple",
                "value with spaces",
                "value-with-special-chars!@#$%",
                "multiline\nvalue\nwith\nnewlines",
                "unicode-测试-中文",
            ]
            for value in test_values:
                encrypted = _encrypt_config(app, value)
                decrypted = _decrypt_config(app, encrypted)
                assert decrypted == value

    def test_decrypt_config_with_invalid_token(self, app: object) -> None:
        """Test that _decrypt_config raises ValueError for invalid token."""
        with app.app_context():
            app.config["SECRET_KEY"] = "test-secret-key-12345"
            with pytest.raises(ValueError, match="Failed to decrypt config value"):
                _decrypt_config(app, "invalid-encrypted-token")

    def test_decrypt_config_with_different_secret_key(self, app: object) -> None:
        """Test that decryption fails with different SECRET_KEY."""
        with app.app_context():
            app.config["SECRET_KEY"] = "test-secret-key-12345"
            plain_value = "sensitive-data-123"
            encrypted = _encrypt_config(app, plain_value)

            # Change SECRET_KEY
            app.config["SECRET_KEY"] = "different-secret-key-67890"
            with pytest.raises(ValueError, match="Failed to decrypt config value"):
                _decrypt_config(app, encrypted)


class TestCacheKeyGeneration:
    """Test cache and lock key generation functions."""

    def test_get_config_cache_key(self, app: object) -> None:
        """Test that cache key is generated correctly."""
        with app.app_context():
            app.config["REDIS_KEY_PREFIX"] = "test:"
            key = _get_config_cache_key(app, "test_key")
            assert key == "test:sys:config:test_key"

    def test_get_config_lock_key(self, app: object) -> None:
        """Test that lock key is generated correctly."""
        with app.app_context():
            app.config["REDIS_KEY_PREFIX"] = "test:"
            key = _get_config_lock_key(app, "test_key")
            assert key == "test:sys:config:lock:test_key"

    @patch("flaskr.service.config.funcs.get_config_from_common")
    def test_get_config_cache_key_falls_back_to_common_prefix(
        self, mock_get_config_from_common: object, app: object
    ) -> None:
        """Fallback to shared config prefix when plain Flask config lacks the key."""
        with app.app_context():
            app.config.pop("REDIS_KEY_PREFIX", None)
            mock_get_config_from_common.return_value = "fallback:"
            key = _get_config_cache_key(app, "test_key")
            assert key == "fallback:sys:config:test_key"
            mock_get_config_from_common.assert_called_once_with("REDIS_KEY_PREFIX", "")


class TestGetConfig:
    """Test get_config function."""

    def test_config_overrides_override_get_config(self, app: object) -> None:
        """Config overrides should win over env and DB-backed lookups."""
        with (
            app.app_context(),
            patch(
                "flaskr.service.config.funcs.get_config_from_common"
            ) as mock_get_config_from_common,
        ):
            with config_overrides({"test_key": "override-value"}):
                assert has_config_override("test_key") is True
                assert get_config("test_key", "default-value") == "override-value"

            assert has_config_override("test_key") is False
            mock_get_config_from_common.assert_not_called()

    def test_config_overrides_restore_previous_values(self, app: object) -> None:
        """Nested overrides restore the outer and original values correctly."""
        with app.app_context():
            with config_overrides(
                {"test_key": "outer-value", "outer_only": "kept-value"}
            ):
                assert get_config("test_key") == "outer-value"
                assert get_config("outer_only") == "kept-value"
                with config_overrides({"test_key": "inner-value"}):
                    assert get_config("test_key") == "inner-value"
                    assert get_config("outer_only") == "kept-value"
                assert get_config("test_key") == "outer-value"
                assert get_config("outer_only") == "kept-value"

            assert has_config_override("test_key") is False
            assert has_config_override("outer_only") is False

    @patch("flaskr.service.config.funcs.get_config_from_common")
    def test_config_overrides_work_without_app_context(
        self, mock_get_config_from_common: object
    ) -> None:
        """Thread-local overrides should work even without a Flask app context."""
        with config_overrides({"test_key": "override-value"}):
            assert get_config("test_key", "default-value") == "override-value"

        mock_get_config_from_common.assert_not_called()

    @patch("flaskr.service.config.funcs.has_explicit_env_override", return_value=True)
    @patch("flaskr.service.config.funcs.get_config_from_common")
    @patch("flaskr.service.config.funcs.redis")
    def test_get_config_from_environment(
        self,
        mock_redis: object,
        mock_get_config_from_common: object,
        mock_has_override: object,
        app: object,
    ) -> None:
        """Test that get_config returns value from environment first."""
        with app.app_context():
            mock_get_config_from_common.return_value = "env-value"
            result = get_config("test_key")
            assert result == "env-value"
            mock_has_override.assert_called_once_with("test_key")
            mock_get_config_from_common.assert_called_once_with("test_key", None)
            mock_redis.get.assert_not_called()

    @patch("flaskr.service.config.funcs.get_config_from_common")
    @patch("flaskr.service.config.funcs.redis")
    @patch("flaskr.service.config.funcs._decrypt_config")
    def test_get_config_from_cache_plain(
        self,
        mock_decrypt: object,
        mock_redis: object,
        mock_get_config_from_common: object,
        app: object,
    ) -> None:
        """Test that get_config returns plain value from cache."""
        with app.app_context():
            app.config["REDIS_KEY_PREFIX"] = "test:"
            mock_get_config_from_common.return_value = None
            cache_data = ConfigCache(
                is_encrypted=False, value="cached-value"
            ).model_dump_json()
            mock_redis.get.return_value = cache_data
            result = get_config("test_key")
            assert result == "cached-value"
            mock_decrypt.assert_not_called()

    @patch("flaskr.service.config.funcs.get_config_from_common")
    @patch("flaskr.service.config.funcs.redis")
    @patch("flaskr.service.config.funcs._decrypt_config")
    def test_get_config_from_cache_encrypted(
        self,
        mock_decrypt: object,
        mock_redis: object,
        mock_get_config_from_common: object,
        app: object,
    ) -> None:
        """Test that get_config decrypts encrypted value from cache."""
        with app.app_context():
            app.config["REDIS_KEY_PREFIX"] = "test:"
            app.config["SECRET_KEY"] = "test-secret-key-12345"
            mock_get_config_from_common.return_value = None
            cache_data = ConfigCache(
                is_encrypted=True, value="encrypted-value"
            ).model_dump_json()
            mock_redis.get.return_value = cache_data
            mock_decrypt.return_value = "decrypted-value"
            result = get_config("test_key")
            assert result == "decrypted-value"
            mock_decrypt.assert_called_once_with(app, "encrypted-value")

    @patch("flaskr.service.config.funcs.get_config_from_common")
    @patch("flaskr.service.config.funcs.redis")
    @patch("flaskr.service.config.funcs.Config")
    @patch("flaskr.service.config.funcs._decrypt_config")
    def test_get_config_from_database_plain(
        self,
        mock_decrypt: object,
        mock_config_class: object,
        mock_redis: object,
        mock_get_config_from_common: object,
        app: object,
    ) -> None:
        """Test that get_config returns plain value from database."""
        with app.app_context():
            app.config["REDIS_KEY_PREFIX"] = "test:"
            mock_get_config_from_common.return_value = None
            mock_redis.get.return_value = None
            mock_lock = MagicMock()
            mock_lock.acquire.return_value = True
            mock_redis.lock.return_value = mock_lock

            # Mock database query
            mock_config_instance = MagicMock()
            mock_config_instance.value = "db-value"
            mock_config_instance.is_encrypted = 0
            mock_config_instance.created_at = now_utc()
            mock_query = MagicMock()
            mock_query.filter.return_value.order_by.return_value.first.return_value = (
                mock_config_instance
            )
            mock_config_class.query = mock_query

            result = get_config("test_key")
            assert result == "db-value"
            mock_decrypt.assert_not_called()
            mock_lock.release.assert_called_once()

    @patch("flaskr.service.config.funcs.get_config_from_common")
    @patch("flaskr.service.config.funcs.redis")
    @patch("flaskr.service.config.funcs.Config")
    def test_get_config_queries_database_when_default_is_explicit_empty_string(
        self,
        mock_config_class: object,
        mock_redis: object,
        mock_get_config_from_common: object,
        app: object,
    ) -> None:
        """Explicit caller defaults should not mask DB-backed config keys."""
        with app.app_context():
            app.config["REDIS_KEY_PREFIX"] = "test:"
            mock_get_config_from_common.return_value = None
            mock_redis.get.return_value = None
            mock_lock = MagicMock()
            mock_lock.acquire.return_value = True
            mock_redis.lock.return_value = mock_lock

            mock_config_instance = MagicMock()
            mock_config_instance.value = '{"enabled":1}'
            mock_config_instance.is_encrypted = 0
            mock_config_instance.created_at = now_utc()
            mock_query = MagicMock()
            mock_query.filter.return_value.order_by.return_value.first.return_value = (
                mock_config_instance
            )
            mock_config_class.query = mock_query

            result = get_config("test_key", "")
            assert result == '{"enabled":1}'
            mock_get_config_from_common.assert_not_called()
            mock_lock.release.assert_called_once()

    @patch("flaskr.service.config.funcs.get_config_from_common")
    @patch("flaskr.service.config.funcs.redis")
    @patch("flaskr.service.config.funcs.Config")
    @patch("flaskr.service.config.funcs._decrypt_config")
    def test_get_config_from_database_encrypted(
        self,
        mock_decrypt: object,
        mock_config_class: object,
        mock_redis: object,
        mock_get_config_from_common: object,
        app: object,
    ) -> None:
        """Test that get_config decrypts encrypted value from database."""
        with app.app_context():
            app.config["REDIS_KEY_PREFIX"] = "test:"
            app.config["SECRET_KEY"] = "test-secret-key-12345"
            mock_get_config_from_common.return_value = None
            mock_redis.get.return_value = None
            mock_lock = MagicMock()
            mock_lock.acquire.return_value = True
            mock_redis.lock.return_value = mock_lock

            # Mock database query
            mock_config_instance = MagicMock()
            mock_config_instance.value = "encrypted-db-value"
            mock_config_instance.is_encrypted = 1
            mock_config_instance.created_at = now_utc()
            mock_query = MagicMock()
            mock_query.filter.return_value.order_by.return_value.first.return_value = (
                mock_config_instance
            )
            mock_config_class.query = mock_query

            mock_decrypt.return_value = "decrypted-db-value"
            result = get_config("test_key")
            assert result == "decrypted-db-value"
            mock_decrypt.assert_called_once_with(app, "encrypted-db-value")
            mock_lock.release.assert_called_once()

    @patch("flaskr.service.config.funcs.get_config_from_common")
    @patch("flaskr.service.config.funcs.redis")
    @patch("flaskr.service.config.funcs.Config")
    def test_get_config_not_found(
        self,
        mock_config_class: object,
        mock_redis: object,
        mock_get_config_from_common: object,
        app: object,
    ) -> None:
        """Test that get_config returns None when config not found."""
        with app.app_context():
            app.config["REDIS_KEY_PREFIX"] = "test:"
            mock_get_config_from_common.return_value = None
            mock_redis.get.return_value = None
            mock_lock = MagicMock()
            mock_lock.acquire.return_value = True
            mock_redis.lock.return_value = mock_lock

            # Mock database query returning None
            mock_query = MagicMock()
            mock_query.filter.return_value.order_by.return_value.first.return_value = (
                None
            )
            mock_config_class.query = mock_query

            result = get_config("non_existent_key")
            assert result is None
            # release may be called multiple times due to finally block
            assert mock_lock.release.call_count >= 1

    @patch("flaskr.service.config.funcs.get_config_from_common")
    @patch("flaskr.service.config.funcs.redis")
    @patch("flaskr.service.config.funcs.Config")
    def test_get_config_uses_common_default_when_database_config_is_missing(
        self,
        mock_config_class: object,
        mock_redis: object,
        mock_get_config_from_common: object,
        app: object,
    ) -> None:
        """Registered config defaults should survive missing DB rows."""
        with app.app_context():
            app.config["REDIS_KEY_PREFIX"] = "test:"
            mock_get_config_from_common.return_value = 0.5
            mock_redis.get.return_value = None
            mock_lock = MagicMock()
            mock_lock.acquire.return_value = True
            mock_redis.lock.return_value = mock_lock

            mock_query = MagicMock()
            mock_query.filter.return_value.order_by.return_value.first.return_value = (
                None
            )
            mock_config_class.query = mock_query

            result = get_config("MIN_SHIFU_PRICE")
            assert result == 0.5
            mock_get_config_from_common.assert_called_once_with("MIN_SHIFU_PRICE", None)
            assert mock_lock.release.call_count >= 1

    @patch("flaskr.service.config.funcs.get_config_from_common")
    @patch("flaskr.service.config.funcs.redis")
    def test_get_config_lock_failed(
        self,
        mock_redis: object,
        mock_get_config_from_common: object,
        app: object,
    ) -> None:
        """Test that get_config returns None when lock acquisition fails."""
        with app.app_context():
            app.config["REDIS_KEY_PREFIX"] = "test:"
            mock_get_config_from_common.return_value = None
            mock_redis.get.return_value = None
            mock_lock = MagicMock()
            mock_lock.acquire.return_value = False
            mock_redis.lock.return_value = mock_lock

            result = get_config("test_key")
            assert result is None

    @patch("flaskr.service.config.funcs.get_config_from_common")
    @patch("flaskr.service.config.funcs.redis")
    @patch("flaskr.service.config.funcs.Config")
    def test_get_config_uses_env_when_db_not_ready(
        self,
        mock_config_class: object,
        mock_redis: object,
        mock_get_config_from_common: object,
        app: object,
    ) -> None:
        """Fallback to environment config when database table is missing."""
        with app.app_context():
            app.config["REDIS_KEY_PREFIX"] = "test:"
            mock_get_config_from_common.return_value = "env-fallback"
            mock_redis.get.return_value = None
            mock_lock = MagicMock()
            mock_lock.acquire.return_value = True
            mock_redis.lock.return_value = mock_lock

            mock_query = MagicMock()
            mock_query.filter.return_value.order_by.return_value.first.side_effect = (
                SQLAlchemyError("sys_configs missing")
            )
            mock_config_class.query = mock_query

            result = get_config("test_key")
            assert result == "env-fallback"
            mock_get_config_from_common.assert_called_once_with("test_key", None)
            mock_lock.release.assert_called_once()


class TestAddConfig:
    """Test add_config function."""

    @patch("flaskr.service.config.funcs.get_config_from_common")
    @patch("flaskr.service.config.funcs.redis")
    @patch("flaskr.service.config.funcs.db")
    @patch("flaskr.service.config.funcs.generate_id")
    @patch("flaskr.service.config.funcs._encrypt_config")
    @patch("flaskr.service.config.funcs.Config")
    def test_add_config_plain_value(
        self,
        mock_config_class: object,
        mock_encrypt: object,
        mock_generate_id: object,
        mock_db: object,
        mock_redis: object,
        mock_get_config_from_common: object,
        app: object,
    ) -> None:
        """Test adding plain text config."""
        with app.app_context():
            app.config["REDIS_KEY_PREFIX"] = "test:"
            mock_get_config_from_common.return_value = None
            mock_redis.get.return_value = None
            mock_generate_id.return_value = "test-config-bid-123"
            mock_encrypt.assert_not_called()
            mock_config_instance = MagicMock()
            mock_config_class.return_value = mock_config_instance
            mock_query = MagicMock()
            mock_query.filter.return_value.order_by.return_value.first.return_value = (
                None
            )
            mock_config_class.query = mock_query
            app.logger.info = MagicMock()

            result = add_config(
                app, "test_key", "test_value", is_secret=False, remark="test remark"
            )
            assert result is True
            assert all(
                "test_value" not in str(call_args)
                for call_args in app.logger.info.call_args_list
            )
            assert all(
                "test remark" not in str(call_args)
                for call_args in app.logger.info.call_args_list
            )
            mock_config_class.assert_called_once()
            mock_db.session.add.assert_called_once()
            # The unit of work commits through flaskr.dao, not this module.
            mock_db.session.commit.assert_not_called()
            mock_redis.set.assert_called_once()

    @patch("flaskr.service.config.funcs.get_config_from_common")
    @patch("flaskr.service.config.funcs.redis")
    @patch("flaskr.service.config.funcs.db")
    @patch("flaskr.service.config.funcs.generate_id")
    @patch("flaskr.service.config.funcs._encrypt_config")
    @patch("flaskr.service.config.funcs.Config")
    def test_add_config_encrypted_value(
        self,
        mock_config_class: object,
        mock_encrypt: object,
        mock_generate_id: object,
        mock_db: object,
        mock_redis: object,
        mock_get_config_from_common: object,
        app: object,
    ) -> None:
        """Test adding encrypted config."""
        with app.app_context():
            app.config["REDIS_KEY_PREFIX"] = "test:"
            app.config["SECRET_KEY"] = "test-secret-key-12345"
            mock_get_config_from_common.return_value = None
            mock_redis.get.return_value = None
            mock_generate_id.return_value = "test-config-bid-123"
            mock_encrypt.return_value = "encrypted-value"
            mock_config_instance = MagicMock()
            mock_config_class.return_value = mock_config_instance
            mock_query = MagicMock()
            mock_query.filter.return_value.order_by.return_value.first.return_value = (
                None
            )
            mock_config_class.query = mock_query
            app.logger.info = MagicMock()

            result = add_config(
                app, "test_key", "plain_value", is_secret=True, remark="secret remark"
            )
            assert result is True
            mock_encrypt.assert_called_once_with(app, "plain_value")
            assert all(
                "plain_value" not in str(call_args)
                for call_args in app.logger.info.call_args_list
            )
            assert all(
                "secret remark" not in str(call_args)
                for call_args in app.logger.info.call_args_list
            )
            mock_config_class.assert_called_once()
            mock_db.session.add.assert_called_once()
            # The unit of work commits through flaskr.dao, not this module.
            mock_db.session.commit.assert_not_called()

    @patch("flaskr.service.config.funcs.get_config_from_common")
    @patch("flaskr.service.config.funcs.redis")
    @patch("flaskr.service.config.funcs.db")
    @patch("flaskr.service.config.funcs.generate_id")
    @patch("flaskr.service.config.funcs._decrypt_config")
    @patch("flaskr.service.config.funcs._encrypt_config")
    @patch("flaskr.service.config.funcs.Config")
    def test_add_config_from_cache_encrypted(
        self,
        mock_config_class: object,
        mock_encrypt: object,
        mock_decrypt: object,
        mock_generate_id: object,
        mock_db: object,
        mock_redis: object,
        mock_get_config_from_common: object,
        app: object,
    ) -> None:
        """Test that add_config ignores cached encrypted values when adding."""
        _ = mock_db
        with app.app_context():
            app.config["REDIS_KEY_PREFIX"] = "test:"
            app.config["SECRET_KEY"] = "test-secret-key-12345"
            mock_get_config_from_common.return_value = None
            cache_data = ConfigCache(
                is_encrypted=True, value="cached-encrypted"
            ).model_dump_json()
            mock_redis.get.return_value = cache_data
            mock_decrypt.return_value = "cached-decrypted"
            mock_generate_id.return_value = "test-config-bid-123"
            mock_encrypt.return_value = "re-encrypted-value"
            mock_config_instance = MagicMock()
            mock_config_class.return_value = mock_config_instance
            mock_query = MagicMock()
            mock_query.filter.return_value.order_by.return_value.first.return_value = (
                None
            )
            mock_config_class.query = mock_query

            result = add_config(app, "test_key", "new_value", is_secret=True)
            mock_decrypt.assert_not_called()
            mock_encrypt.assert_called_once_with(app, "new_value")
            assert result is True

    @patch("flaskr.service.config.funcs.get_config_from_common")
    @patch("flaskr.service.config.funcs.redis")
    @patch("flaskr.service.config.funcs.db")
    @patch("flaskr.service.config.funcs.generate_id")
    @patch("flaskr.service.config.funcs._encrypt_config")
    @patch("flaskr.service.config.funcs.Config")
    def test_add_config_from_cache_plain(
        self,
        mock_config_class: object,
        mock_encrypt: object,
        mock_generate_id: object,
        mock_db: object,
        mock_redis: object,
        mock_get_config_from_common: object,
        app: object,
    ) -> None:
        """Test that add_config uses cached plain value if exists."""
        _ = mock_db
        with app.app_context():
            app.config["REDIS_KEY_PREFIX"] = "test:"
            mock_get_config_from_common.return_value = None
            cache_data = ConfigCache(
                is_encrypted=False, value="cached-plain-value"
            ).model_dump_json()
            mock_redis.get.return_value = cache_data
            mock_generate_id.return_value = "test-config-bid-123"
            mock_config_instance = MagicMock()
            mock_config_class.return_value = mock_config_instance
            mock_query = MagicMock()
            mock_query.filter.return_value.order_by.return_value.first.return_value = (
                None
            )
            mock_config_class.query = mock_query

            result = add_config(app, "test_key", "new_value", is_secret=False)
            # Should use cached value instead of new_value
            mock_encrypt.assert_not_called()
            assert result is True

    @patch("flaskr.service.config.funcs.get_config_from_common")
    def test_add_config_skips_if_env_exists(
        self, mock_get_config_from_common: object, app: object
    ) -> None:
        """Test that add_config skips if environment config exists."""
        with app.app_context():
            with patch(
                "flaskr.service.config.funcs.has_explicit_env_override",
                return_value=True,
            ):
                result = add_config(app, "test_key", "test_value")
            assert result is None
            mock_get_config_from_common.assert_not_called()

    @patch("flaskr.service.config.funcs.get_config_from_common")
    @patch("flaskr.service.config.funcs.redis")
    @patch("flaskr.service.config.funcs.db")
    @patch("flaskr.service.config.funcs.generate_id")
    @patch("flaskr.service.config.funcs.Config")
    def test_add_config_does_not_treat_non_env_defaults_as_override(
        self,
        mock_config_class: object,
        mock_generate_id: object,
        mock_db: object,
        mock_redis: object,
        mock_get_config_from_common: object,
        app: object,
    ) -> None:
        """DB writes should proceed when the key is not explicitly in os.environ."""
        _ = mock_redis
        with app.app_context():
            app.config["REDIS_KEY_PREFIX"] = "test:"
            mock_get_config_from_common.return_value = "parent-default"
            mock_generate_id.return_value = "test-config-bid-123"
            mock_config_instance = MagicMock()
            mock_config_class.return_value = mock_config_instance
            mock_query = MagicMock()
            mock_query.filter.return_value.order_by.return_value.first.return_value = (
                None
            )
            mock_config_class.query = mock_query

            result = add_config(app, "test_key", "test_value")

            assert result is True
            mock_db.session.add.assert_called_once()
            # The unit of work commits through flaskr.dao, not this module.
            mock_db.session.commit.assert_not_called()
            mock_get_config_from_common.assert_not_called()

    @patch("flaskr.service.config.funcs.get_config_from_common")
    @patch("flaskr.service.config.funcs.redis")
    def test_add_config_returns_false_if_no_value(
        self,
        mock_redis: object,
        mock_get_config_from_common: object,
        app: object,
    ) -> None:
        """Test that add_config returns False if value is empty."""
        with app.app_context():
            app.config["REDIS_KEY_PREFIX"] = "test:"
            mock_get_config_from_common.return_value = None
            mock_redis.get.return_value = None
            result = add_config(app, "test_key", "", is_secret=False)
            assert result is False


class TestUpdateConfig:
    """Test update_config function."""

    @patch("flaskr.service.config.funcs.get_config_from_common")
    @patch("flaskr.service.config.funcs.redis")
    @patch("flaskr.service.config.funcs.db")
    @patch("flaskr.service.config.funcs.Config")
    @patch("flaskr.service.config.funcs._encrypt_config")
    def test_update_config_plain_value(
        self,
        mock_encrypt: object,
        mock_config_class: object,
        mock_db: object,
        mock_redis: object,
        mock_get_config_from_common: object,
        app: object,
    ) -> None:
        """Test updating plain text config."""
        with app.app_context():
            app.config["REDIS_KEY_PREFIX"] = "test:"
            mock_get_config_from_common.return_value = None
            mock_redis.get.return_value = None

            # Mock database query
            mock_config_instance = MagicMock()
            mock_config_instance.value = "old-value"
            mock_config_instance.is_secret = False
            mock_config_instance.remark = "old remark"
            mock_config_instance.created_at = now_utc()
            mock_query = MagicMock()
            mock_query.filter.return_value.order_by.return_value.first.return_value = (
                mock_config_instance
            )
            mock_config_class.query = mock_query

            result = update_config(
                app, "test_key", "new_value", is_secret=False, remark="new remark"
            )
            assert result is True
            assert mock_config_instance.value == "new_value"
            assert mock_config_instance.is_encrypted is False
            assert mock_config_instance.remark == "new remark"
            assert mock_config_instance.updated_by == "system"
            # The unit of work commits through flaskr.dao, not this module.
            mock_db.session.commit.assert_not_called()
            mock_encrypt.assert_not_called()

    @patch("flaskr.service.config.funcs.get_config_from_common")
    @patch("flaskr.service.config.funcs.redis")
    @patch("flaskr.service.config.funcs.db")
    @patch("flaskr.service.config.funcs.Config")
    @patch("flaskr.service.config.funcs._encrypt_config")
    def test_update_config_encrypted_value(
        self,
        mock_encrypt: object,
        mock_config_class: object,
        mock_db: object,
        mock_redis: object,
        mock_get_config_from_common: object,
        app: object,
    ) -> None:
        """Test updating encrypted config."""
        _ = mock_db
        with app.app_context():
            app.config["REDIS_KEY_PREFIX"] = "test:"
            app.config["SECRET_KEY"] = "test-secret-key-12345"
            mock_get_config_from_common.return_value = None
            mock_redis.get.return_value = None
            mock_encrypt.return_value = "encrypted-new-value"

            # Mock database query
            mock_config_instance = MagicMock()
            mock_config_instance.value = "old-encrypted-value"
            mock_config_instance.is_secret = False
            mock_config_instance.remark = "old remark"
            mock_config_instance.created_at = now_utc()
            mock_query = MagicMock()
            mock_query.filter.return_value.order_by.return_value.first.return_value = (
                mock_config_instance
            )
            mock_config_class.query = mock_query

            result = update_config(
                app, "test_key", "new_plain_value", is_secret=True, remark="new remark"
            )
            assert result is True
            assert mock_config_instance.value == "encrypted-new-value"
            assert mock_config_instance.is_encrypted is True
            assert mock_config_instance.remark == "new remark"
            mock_encrypt.assert_called_once_with(app, "new_plain_value")

    @patch("flaskr.service.config.funcs.get_config_from_common")
    @patch("flaskr.service.config.funcs.redis")
    @patch("flaskr.service.config.funcs.db")
    @patch("flaskr.service.config.funcs.Config")
    @patch("flaskr.service.config.funcs._decrypt_config")
    @patch("flaskr.service.config.funcs._encrypt_config")
    def test_update_config_ignores_cache_encrypted(
        self,
        mock_encrypt: object,
        mock_decrypt: object,
        mock_config_class: object,
        mock_db: object,
        mock_redis: object,
        mock_get_config_from_common: object,
        app: object,
    ) -> None:
        """update_config must persist the caller's new value, not a stale cached one, even when the cache is warm (regression: a warm cache used to overwrite the new value and re-persist the old one)."""
        _ = mock_db
        with app.app_context():
            app.config["REDIS_KEY_PREFIX"] = "test:"
            app.config["SECRET_KEY"] = "test-secret-key-12345"
            mock_get_config_from_common.return_value = None
            cache_data = ConfigCache(
                is_encrypted=True, value="cached-encrypted"
            ).model_dump_json()
            mock_redis.get.return_value = cache_data
            mock_encrypt.return_value = "re-encrypted-value"

            # Mock database query
            mock_config_record = MagicMock()
            mock_config_record.value = "old-value"
            mock_config_record.is_secret = False
            mock_config_record.remark = ""
            mock_config_record.created_at = now_utc()
            mock_query = MagicMock()
            mock_query.filter.return_value.order_by.return_value.first.return_value = (
                mock_config_record
            )
            mock_config_class.query = mock_query

            result = update_config(app, "test_key", "new_value", is_secret=True)
            # The cached value must be ignored entirely.
            mock_decrypt.assert_not_called()
            # The new value is what gets encrypted and written.
            mock_encrypt.assert_called_once_with(app, "new_value")
            assert mock_config_record.value == "re-encrypted-value"
            assert result is True

    @patch("flaskr.service.config.funcs.get_config_from_common")
    @patch("flaskr.service.config.funcs.redis")
    @patch("flaskr.service.config.funcs.db")
    @patch("flaskr.service.config.funcs.Config")
    @patch("flaskr.service.config.funcs._encrypt_config")
    def test_update_config_ignores_cache_plain(
        self,
        mock_encrypt: object,
        mock_config_class: object,
        mock_db: object,
        mock_redis: object,
        mock_get_config_from_common: object,
        app: object,
    ) -> None:
        """update_config must persist the caller's new plain value, not a stale cached one, even when the cache is warm."""
        _ = mock_db
        with app.app_context():
            app.config["REDIS_KEY_PREFIX"] = "test:"
            mock_get_config_from_common.return_value = None
            cache_data = ConfigCache(
                is_encrypted=False, value="cached-plain-value"
            ).model_dump_json()
            mock_redis.get.return_value = cache_data

            # Mock database query
            mock_config_record = MagicMock()
            mock_config_record.value = "old-value"
            mock_config_record.is_secret = False
            mock_config_record.remark = ""
            mock_config_record.created_at = now_utc()
            mock_query = MagicMock()
            mock_query.filter.return_value.order_by.return_value.first.return_value = (
                mock_config_record
            )
            mock_config_class.query = mock_query

            result = update_config(app, "test_key", "new_value", is_secret=False)
            # The new value is written verbatim; the cached value is ignored.
            mock_encrypt.assert_not_called()
            assert mock_config_record.value == "new_value"
            assert result is True

    @patch("flaskr.service.config.funcs.get_config_from_common")
    def test_update_config_skips_if_env_exists(
        self, mock_get_config_from_common: object, app: object
    ) -> None:
        """Test that update_config returns False if environment config exists."""
        with app.app_context():
            with patch(
                "flaskr.service.config.funcs.has_explicit_env_override",
                return_value=True,
            ):
                result = update_config(app, "test_key", "new_value")
            assert result is False
            mock_get_config_from_common.assert_not_called()

    @patch("flaskr.service.config.funcs.get_config_from_common")
    def test_update_config_skips_if_empty_env_exists(
        self, mock_get_config_from_common: object, app: object
    ) -> None:
        """Test that update_config respects empty string environment overrides."""
        with app.app_context():
            with patch(
                "flaskr.service.config.funcs.has_explicit_env_override",
                return_value=True,
            ):
                result = update_config(app, "test_key", "new_value")
            assert result is False
            mock_get_config_from_common.assert_not_called()

    @patch("flaskr.service.config.funcs.get_config_from_common")
    @patch("flaskr.service.config.funcs.redis")
    @patch("flaskr.service.config.funcs.db")
    @patch("flaskr.service.config.funcs.Config")
    def test_update_config_not_found(
        self,
        mock_config_class: object,
        mock_db: object,
        mock_redis: object,
        mock_get_config_from_common: object,
        app: object,
    ) -> None:
        """Test that update_config inserts when config not found."""
        with app.app_context():
            app.config["REDIS_KEY_PREFIX"] = "test:"
            mock_get_config_from_common.return_value = None
            mock_redis.get.return_value = None

            # Mock database query returning None
            mock_query = MagicMock()
            mock_query.filter.return_value.order_by.return_value.first.return_value = (
                None
            )
            mock_config_class.query = mock_query

            result = update_config(app, "non_existent_key", "new_value")
            assert result is True
            mock_db.session.add.assert_called_once()
            # The unit of work commits through flaskr.dao, not this module.
            mock_db.session.commit.assert_not_called()

    @patch("flaskr.service.config.funcs.get_config_from_common")
    @patch("flaskr.service.config.funcs.redis")
    def test_update_config_returns_false_if_no_value(
        self,
        mock_redis: object,
        mock_get_config_from_common: object,
        app: object,
    ) -> None:
        """Test that update_config returns False if value is empty."""
        with app.app_context():
            app.config["REDIS_KEY_PREFIX"] = "test:"
            mock_get_config_from_common.return_value = None
            mock_redis.get.return_value = None
            result = update_config(app, "test_key", "", is_secret=False)
            assert result is False


class TestConfigCache:
    """Test ConfigCache model."""

    def test_config_cache_defaults(self) -> None:
        """Test ConfigCache default values."""
        cache = ConfigCache()
        assert cache.is_encrypted is False
        assert cache.value == ""

    def test_config_cache_with_values(self) -> None:
        """Test ConfigCache with explicit values."""
        cache = ConfigCache(is_encrypted=True, value="test-value")
        assert cache.is_encrypted is True
        assert cache.value == "test-value"

    def test_config_cache_serialization(self) -> None:
        """Test ConfigCache JSON serialization."""
        cache = ConfigCache(is_encrypted=True, value="test-value")
        json_str = cache.model_dump_json()
        assert isinstance(json_str, str)
        assert "test-value" in json_str

    def test_config_cache_deserialization(self) -> None:
        """Test ConfigCache JSON deserialization."""
        json_str = '{"is_encrypted": true, "value": "test-value"}'
        cache = ConfigCache.model_validate_json(json_str)
        assert cache.is_encrypted is True
        assert cache.value == "test-value"
