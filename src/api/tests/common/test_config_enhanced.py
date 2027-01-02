"""Unit tests for EnhancedConfig class."""

from unittest.mock import patch

import pytest
from flaskr.common.config import (
    ENV_VARS,
    EnhancedConfig,
    EnvironmentConfigError,
    EnvVar,
)

from tests.common.fixtures.config_data import (
    DOCKER_ENV_CONFIG,
    FULL_TEST_ENV_VARS,
    INVALID_VALUES_ENV,
    MINIMAL_ENV_VARS,
    MISSING_REQUIRED_ENV,
    NO_LLM_ENV,
)


class TestEnhancedConfigInitialization:
    """Test EnhancedConfig initialization."""

    def test_init_with_valid_env_vars(self) -> None:
        """Test initialization with valid environment variables."""
        config = EnhancedConfig(MINIMAL_ENV_VARS)

        assert config.env_vars == MINIMAL_ENV_VARS
        assert config._cache == {}
        assert config._validated is False

    def test_init_with_empty_env_vars(self) -> None:
        """Test initialization with empty environment variables."""
        config = EnhancedConfig({})

        assert config.env_vars == {}
        assert config._cache == {}
        assert config._validated is False


class TestEnhancedConfigValidation:
    """Test environment validation functionality."""

    def test_validate_environment_success(self, monkeypatch: object) -> None:
        """Test successful environment validation."""
        # Set up environment
        for key, value in DOCKER_ENV_CONFIG.items():
            monkeypatch.setenv(key, value)

        config = EnhancedConfig(FULL_TEST_ENV_VARS)
        config.validate_environment()

        assert config._validated is True

    @pytest.mark.parametrize(
        "variable_name", ["MIN_SHIFU_PRICE", "DEFAULT_SHIFU_PRICE"]
    )
    def test_course_price_validation_preserves_environment_precision(
        self, monkeypatch: object, variable_name: str
    ) -> None:
        """Reject extra decimals that binary float conversion would discard."""
        monkeypatch.setenv("OPENAI_API_KEY", "test-key")
        monkeypatch.setenv(variable_name, "0.50000000000000001")
        config = EnhancedConfig({variable_name: ENV_VARS[variable_name]})

        with pytest.raises(EnvironmentConfigError, match=variable_name):
            config.validate_environment()

    @pytest.mark.parametrize("value", [None, "", "   "])
    def test_bootstrap_allows_missing_default_model_id(
        self, monkeypatch: pytest.MonkeyPatch, value: str | None
    ) -> None:
        """Allow migrations and other bootstrap commands without a model ID."""
        required_name = "LLM_MODEL_1_ID"
        monkeypatch.setenv("OPENAI_API_KEY", "test-key")
        monkeypatch.setenv("LLM_MODEL_1_NAME", "Default")
        monkeypatch.setenv("LLM_MODEL_1_ID", "gpt-test")
        if value is None:
            monkeypatch.delenv(required_name, raising=False)
        else:
            monkeypatch.setenv(required_name, value)
        config = EnhancedConfig(
            {
                name: ENV_VARS[name]
                for name in ("OPENAI_API_KEY", "LLM_MODEL_1_NAME", "LLM_MODEL_1_ID")
            }
        )
        config.validate_environment()
        assert config._validated is True

    @pytest.mark.parametrize("value", [None, "", "   "])
    def test_serving_requires_default_model_id(
        self, monkeypatch: pytest.MonkeyPatch, value: str | None
    ) -> None:
        """Reject API and Celery serving when the default model ID is missing."""
        from flaskr.common.config import validate_serving_llm_config

        required_name = "LLM_MODEL_1_ID"
        monkeypatch.setenv("OPENAI_API_KEY", "test-key")
        monkeypatch.setenv("LLM_MODEL_1_NAME", "Default")
        monkeypatch.setenv("LLM_MODEL_1_ID", "gpt-test")
        if value is None:
            monkeypatch.delenv(required_name, raising=False)
        else:
            monkeypatch.setenv(required_name, value)
        with pytest.raises(EnvironmentConfigError, match=required_name):
            validate_serving_llm_config()

    def test_serving_accepts_routable_default_model_id(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Allow serving once model 1 is present and LiteLLM can route it."""
        from flaskr.common.config import validate_serving_llm_config

        monkeypatch.setenv("OPENAI_API_KEY", "test-key")
        monkeypatch.setenv("LLM_MODEL_1_ID", "gpt-test")
        validate_serving_llm_config()

    def test_bootstrap_still_rejects_unroutable_default_model_id(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Keep rejecting a present model ID that LiteLLM cannot route."""
        monkeypatch.setenv("OPENAI_API_KEY", "test-key")
        monkeypatch.setenv("LLM_MODEL_1_ID", "vanchin/model")
        config = EnhancedConfig(
            {name: ENV_VARS[name] for name in ("OPENAI_API_KEY", "LLM_MODEL_1_ID")}
        )
        with pytest.raises(
            EnvironmentConfigError, match="not a model id LiteLLM recognizes"
        ):
            config.validate_environment()

    @pytest.mark.parametrize("display_name", [None, "", "   "])
    def test_only_default_model_id_is_required(
        self, monkeypatch: pytest.MonkeyPatch, display_name: str | None
    ) -> None:
        """Allow startup with only slot one's ID and absent or blank names."""
        names = tuple(
            f"LLM_MODEL_{index}_{suffix}"
            for index in range(1, 10)
            for suffix in ("NAME", "ID")
        )
        monkeypatch.setenv("OPENAI_API_KEY", "test-key")
        for name in names:
            monkeypatch.delenv(name, raising=False)
            if name.endswith("_NAME") and display_name is not None:
                monkeypatch.setenv(name, display_name)
        monkeypatch.setenv("LLM_MODEL_1_ID", "gpt-test")
        config = EnhancedConfig(
            {name: ENV_VARS[name] for name in ("OPENAI_API_KEY", *names)}
        )
        config.validate_environment()
        assert config.get("LLM_MODEL_1_ID") == "gpt-test"
        assert all(
            config.get(name) is None for name in names[2:] if name.endswith("_ID")
        )
        assert all(
            not ENV_VARS[name].required for name in names if name != "LLM_MODEL_1_ID"
        )
        required_example = config.export_env_example_filtered(filter_type="required")
        assert 'LLM_MODEL_1_ID=""' in required_example
        assert all(
            f"{name}=" not in required_example
            for name in names
            if name != "LLM_MODEL_1_ID"
        )
        full_example = config.export_env_example()
        assert full_example.index("LLM_MODEL_1_NAME=") < full_example.index(
            "LLM_MODEL_1_ID="
        )
        assert "Optional - no default" in full_example
        assert all(
            f"Optional - defaults to LLM_MODEL_{index}_ID" in full_example
            for index in range(1, 10)
        )
        assert "LLM_ALLOWED_MODELS" not in ENV_VARS
        assert "LLM_ALLOWED_MODEL_DISPLAY_NAMES" not in ENV_VARS
        assert {name for name in ENV_VARS if name.startswith("LLM_")} == {
            *names,
            "LLM_CREDIT_1X_PER_1000_OUTPUT_TOKENS",
            "LLM_MODEL_MAX_INPUT_TOKENS",
            "LLM_MODEL_MAX_OUTPUT_TOKENS",
        }

    def test_validate_missing_required(self, monkeypatch: object) -> None:
        """Test validation fails when required variables are missing."""
        # Set up environment without required variables
        for key, value in MISSING_REQUIRED_ENV.items():
            monkeypatch.setenv(key, value)

        config = EnhancedConfig(MINIMAL_ENV_VARS)

        with pytest.raises(EnvironmentConfigError) as exc_info:
            config.validate_environment()

        error_msg = str(exc_info.value)
        # Check for either missing required variables OR missing LLM key
        # (MISSING_REQUIRED_ENV doesn't have LLM keys either)
        assert (
            "Missing required environment variables" in error_msg
            or "LLM_MODEL_1_ID" in error_msg
        )
        # If it's about missing required, check for specific variables
        if "Missing required environment variables" in error_msg:
            assert (
                "SQLALCHEMY_DATABASE_URI" in error_msg
                or "SECRET_KEY" in error_msg
                or "UNIVERSAL_VERIFICATION_CODE" in error_msg
            )

    def test_validate_missing_llm_key(self, monkeypatch: object) -> None:
        """Test validation fails when no LLM API key is configured."""
        # Set up environment without LLM keys
        for key, value in NO_LLM_ENV.items():
            monkeypatch.setenv(key, value)
        monkeypatch.setenv("LLM_MODEL_1_ID", "gpt-test")

        config = EnhancedConfig(FULL_TEST_ENV_VARS)

        with pytest.raises(EnvironmentConfigError) as exc_info:
            config.validate_environment()

        error_msg = str(exc_info.value)
        assert "set OPENAI_API_KEY" in error_msg

    def test_validate_creator_customization_requires_encryption_key(
        self, monkeypatch: object
    ) -> None:
        """Test creator customization fails closed without its encryption key."""
        monkeypatch.setenv("SQLALCHEMY_DATABASE_URI", "test-db")
        monkeypatch.setenv("SECRET_KEY", "test-key")
        monkeypatch.setenv("UNIVERSAL_VERIFICATION_CODE", "9999")
        monkeypatch.setenv("OPENAI_API_KEY", "test-key")
        monkeypatch.setenv("CREATOR_CUSTOMIZATION_ENABLED", "true")

        config = EnhancedConfig(
            {
                **FULL_TEST_ENV_VARS,
                "CREATOR_CUSTOMIZATION_ENABLED": EnvVar(
                    name="CREATOR_CUSTOMIZATION_ENABLED",
                    default=False,
                    type=bool,
                    description="Enable creator customization",
                ),
                "CREATOR_INTEGRATION_ENCRYPTION_KEY": EnvVar(
                    name="CREATOR_INTEGRATION_ENCRYPTION_KEY",
                    default="",
                    description="Creator integration encryption key",
                ),
            }
        )

        with pytest.raises(EnvironmentConfigError) as exc_info:
            config.validate_environment()

        assert "CREATOR_INTEGRATION_ENCRYPTION_KEY" in str(exc_info.value)

    def test_validate_invalid_values(self, monkeypatch: object) -> None:
        """Test validation fails for invalid values."""
        # Set up environment with invalid values
        for key, value in INVALID_VALUES_ENV.items():
            monkeypatch.setenv(key, value)
        monkeypatch.setenv("OPENAI_API_KEY", "test-key")  # Add LLM key

        config = EnhancedConfig(FULL_TEST_ENV_VARS)

        with pytest.raises(EnvironmentConfigError) as exc_info:
            config.validate_environment()

        error_msg = str(exc_info.value)
        assert "Invalid environment variable values" in error_msg
        assert "REDIS_PORT" in error_msg  # Invalid port number
        assert "DEFAULT_LLM_TEMPERATURE" in error_msg  # Out of range

    def test_validate_with_validator_exception(self, monkeypatch: object) -> None:
        """Test validation handles validator exceptions."""
        monkeypatch.setenv("SQLALCHEMY_DATABASE_URI", "test-db")
        monkeypatch.setenv("SECRET_KEY", "test-key")
        monkeypatch.setenv("OPENAI_API_KEY", "test-key")
        monkeypatch.setenv("BAD_INT", "not_a_number")

        env_vars = {
            **MINIMAL_ENV_VARS,
            "BAD_INT": EnvVar(
                name="BAD_INT",
                type=int,
                description="Bad integer for testing",
            ),
        }

        config = EnhancedConfig(env_vars)

        with pytest.raises(EnvironmentConfigError) as exc_info:
            config.validate_environment()

        error_msg = str(exc_info.value)
        assert "BAD_INT" in error_msg


class TestEnhancedConfigGet:
    """Test get method functionality."""

    def test_get_existing_variable(self, monkeypatch: object) -> None:
        """Test getting an existing environment variable."""
        monkeypatch.setenv("REDIS_HOST", "test-redis")
        monkeypatch.setenv("SQLALCHEMY_DATABASE_URI", "test-db")
        monkeypatch.setenv("SECRET_KEY", "test-key")
        monkeypatch.setenv("OPENAI_API_KEY", "test-key")

        config = EnhancedConfig(FULL_TEST_ENV_VARS)

        assert config.get("REDIS_HOST") == "test-redis"

    def test_get_with_default(self, monkeypatch: object) -> None:
        """Test getting variable with default value."""
        # Don't set REDIS_HOST in environment
        monkeypatch.setenv("SQLALCHEMY_DATABASE_URI", "test-db")
        monkeypatch.setenv("SECRET_KEY", "test-key")
        monkeypatch.setenv("OPENAI_API_KEY", "test-key")

        config = EnhancedConfig(FULL_TEST_ENV_VARS)

        # Should return default value
        assert config.get("REDIS_HOST") == ""

    def test_get_with_type_conversion(self, monkeypatch: object) -> None:
        """Test getting variable with type conversion."""
        monkeypatch.setenv("REDIS_PORT", "7000")
        monkeypatch.setenv("DEFAULT_LLM_TEMPERATURE", "0.8")
        monkeypatch.setenv("SWAGGER_ENABLED", "true")

        config = EnhancedConfig(FULL_TEST_ENV_VARS)

        assert config.get("REDIS_PORT") == 7000
        assert isinstance(config.get("REDIS_PORT"), int)

        assert config.get("DEFAULT_LLM_TEMPERATURE") == 0.8
        assert isinstance(config.get("DEFAULT_LLM_TEMPERATURE"), float)

        assert config.get("SWAGGER_ENABLED") is True
        assert isinstance(config.get("SWAGGER_ENABLED"), bool)

    def test_get_cached_value(self, monkeypatch: object) -> None:
        """Test that values are cached after first retrieval."""
        monkeypatch.setenv("REDIS_HOST", "test-redis")

        config = EnhancedConfig(FULL_TEST_ENV_VARS)

        # First get - should cache
        value1 = config.get("REDIS_HOST")
        assert value1 == "test-redis"
        assert "REDIS_HOST" in config._cache

        # Change environment (shouldn't affect cached value)
        monkeypatch.setenv("REDIS_HOST", "changed-redis")

        # Second get - should return cached value
        value2 = config.get("REDIS_HOST")
        assert value2 == "test-redis"  # Still the cached value

    def test_get_unknown_key(self) -> None:
        """Test getting unknown configuration key returns None."""
        config = EnhancedConfig(MINIMAL_ENV_VARS)

        # Unknown keys should return None to allow fallback in Config class
        assert config.get("UNKNOWN_KEY") is None

    def test_get_empty_value_returns_default(self, monkeypatch: object) -> None:
        """Test that empty string returns default value."""
        monkeypatch.setenv("REDIS_HOST", "")

        config = EnhancedConfig(FULL_TEST_ENV_VARS)

        assert config.get("REDIS_HOST") == ""  # Should return default


class TestEnhancedConfigDebugPrint:
    """Test debug_print method functionality."""

    def test_debug_print_all_configuration(self, monkeypatch: object) -> None:
        """Test printing all configuration values."""
        for key, value in DOCKER_ENV_CONFIG.items():
            monkeypatch.setenv(key, value)
        monkeypatch.setenv("UNIVERSAL_VERIFICATION_CODE", "123456")

        config = EnhancedConfig(FULL_TEST_ENV_VARS)

        # Mock print to capture output
        with patch("builtins.print") as mock_print:
            config.debug_print()

            # Check that print was called
            assert mock_print.called

            # Check that groups are printed
            call_args = [str(call) for call in mock_print.call_args_list]
            combined = " ".join(call_args)
            assert "DATABASE" in combined.upper()
            assert "REDIS" in combined.upper()
            assert "LLM" in combined.upper()

    def test_debug_print_masks_secrets(self, monkeypatch: object) -> None:
        """Test that secrets are masked in debug output."""
        monkeypatch.setenv("SECRET_KEY", "super-secret-key-12345")
        monkeypatch.setenv("OPENAI_API_KEY", "sk-real-api-key")
        monkeypatch.setenv("REDIS_HOST", "localhost")
        monkeypatch.setenv(
            "SQLALCHEMY_DATABASE_URI", "mysql://test:test@localhost/test"
        )
        monkeypatch.setenv("UNIVERSAL_VERIFICATION_CODE", "123456")

        config = EnhancedConfig(FULL_TEST_ENV_VARS)

        with patch("builtins.print") as mock_print:
            config.debug_print()

            call_args = [str(call) for call in mock_print.call_args_list]
            combined = " ".join(call_args)

            # Secrets should be masked
            assert "[REDACTED]" in combined
            assert "super-secret-key-12345" not in combined
            assert "sk-real-api-key" not in combined
            # Non-secrets should be visible
            assert "localhost" in combined


class TestEnhancedConfigExport:
    """Test export_env_example functionality."""

    def test_export_basic_structure(self) -> None:
        """Test basic structure of exported .env.example."""
        config = EnhancedConfig(MINIMAL_ENV_VARS)

        output = config.export_env_example()

        assert "# AI-Shifu Environment Configuration" in output
        assert "# Database" in output
        assert "# Auth" in output
        assert "SQLALCHEMY_DATABASE_URI=" in output
        assert "SECRET_KEY=" in output

    def test_export_required_variables(self) -> None:
        """Test that required variables are marked."""
        config = EnhancedConfig(MINIMAL_ENV_VARS)

        output = config.export_env_example()

        assert "# (REQUIRED - must be set)" in output
        lines = output.split("\n")

        # Find required variable markers
        for i, line in enumerate(lines):
            if "SQLALCHEMY_DATABASE_URI=" in line:
                # Check previous line for REQUIRED marker
                assert "REQUIRED" in lines[i - 1] or "REQUIRED" in lines[i - 2]

    def test_export_optional_without_default(self) -> None:
        """Test optional variables without default are marked."""
        env_vars = {
            "OPTIONAL_VAR": EnvVar(
                name="OPTIONAL_VAR",
                required=False,
                description="Optional variable",
                group="test",
            ),
        }

        config = EnhancedConfig(env_vars)
        output = config.export_env_example()

        assert "# (Optional - handled by libraries)" in output

    def test_export_multiline_description(self) -> None:
        """Test export handles multi-line descriptions."""
        env_vars = {
            "MULTI_DESC": EnvVar(
                name="MULTI_DESC",
                description="""Line 1 of description
Line 2 of description
Line 3 of description""",
                default="test",
                group="test",
            ),
        }

        config = EnhancedConfig(env_vars)
        output = config.export_env_example()

        lines = output.split("\n")
        desc_lines = [line for line in lines if line.startswith("# Line")]
        assert len(desc_lines) == 3

    def test_export_with_types(self) -> None:
        """Test export shows type information."""
        config = EnhancedConfig(FULL_TEST_ENV_VARS)
        output = config.export_env_example()

        assert "# Type: int" in output
        assert "# Type: float" in output
        assert "# Type: bool" in output

    def test_export_with_validators(self) -> None:
        """Test export shows validator information."""
        config = EnhancedConfig(FULL_TEST_ENV_VARS)
        output = config.export_env_example()

        assert "# (Has validation)" in output

    def test_export_secret_values_masked(self) -> None:
        """Test that secret default values are masked."""
        env_vars = {
            "SECRET_WITH_DEFAULT": EnvVar(
                name="SECRET_WITH_DEFAULT",
                default="secret-value",
                secret=True,
                description="Secret with default",
                group="test",
            ),
        }

        config = EnhancedConfig(env_vars)
        output = config.export_env_example()

        assert 'SECRET_WITH_DEFAULT=""' in output
        assert "secret-value" not in output

    def test_export_lists_render_without_brackets(self) -> None:
        """Lists should render as comma-separated strings without brackets."""
        env_vars = {
            "EMPTY_LIST": EnvVar(
                name="EMPTY_LIST",
                default=[],
                type=list,
                description="Empty list example",
                group="test",
            ),
            "PRESET_LIST": EnvVar(
                name="PRESET_LIST",
                default=["alpha", "beta"],
                type=list,
                description="Preset list example",
                group="test",
            ),
        }

        config = EnhancedConfig(env_vars)
        output = config.export_env_example()

        assert 'EMPTY_LIST=""' in output
        assert 'PRESET_LIST="alpha,beta"' in output
        assert "Optional - default: alpha,beta" in output
        assert "[]" not in output

    def test_export_groups_sorted(self) -> None:
        """Test that groups are sorted in output."""
        config = EnhancedConfig(FULL_TEST_ENV_VARS)
        output = config.export_env_example()

        # Find group headers
        lines = output.split("\n")
        group_lines = [line for line in lines if line.startswith("#=")]

        # Should have multiple groups
        assert len(group_lines) > 0


class TestEnhancedConfigCache:
    """Test caching mechanism."""

    def test_cache_stores_values(self, monkeypatch: object) -> None:
        """Test that cache stores retrieved values."""
        monkeypatch.setenv("REDIS_HOST", "cached-host")

        config = EnhancedConfig(FULL_TEST_ENV_VARS)

        assert len(config._cache) == 0

        value = config.get("REDIS_HOST")
        assert value == "cached-host"
        assert len(config._cache) == 1
        assert config._cache["REDIS_HOST"] == "cached-host"

    def test_cache_prevents_recomputation(self, monkeypatch: object) -> None:
        """Test that cached values are not recomputed."""
        monkeypatch.setenv("REDIS_PORT", "6379")

        config = EnhancedConfig(FULL_TEST_ENV_VARS)

        # Mock convert_type to track calls
        original_env_var = config.env_vars["REDIS_PORT"]
        with patch.object(
            original_env_var, "convert_type", return_value=6379
        ) as mock_convert:
            # First call - should convert
            value1 = config.get("REDIS_PORT")
            assert mock_convert.call_count == 1

            # Second call - should use cache
            value2 = config.get("REDIS_PORT")
            assert mock_convert.call_count == 1  # Not called again

            assert value1 == value2 == 6379

    def test_clear_cache(self, monkeypatch: object) -> None:
        """Test clearing the cache."""
        monkeypatch.setenv("REDIS_HOST", "test-host")

        config = EnhancedConfig(FULL_TEST_ENV_VARS)

        # Populate cache
        config.get("REDIS_HOST")
        assert len(config._cache) == 1

        # Clear cache
        config._cache.clear()
        assert len(config._cache) == 0

        # Should recompute on next get
        monkeypatch.setenv("REDIS_HOST", "new-host")
        # Note: In real implementation, cache prevents seeing new value
        # This is just to show cache was cleared
