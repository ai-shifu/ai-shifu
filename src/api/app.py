"""Create and run the Flask application."""

import os
import time


def _reload_windows_crt_time_zone() -> None:
    """Make the Windows C runtime re-read ``TZ`` now.

    ``time.localtime()`` only initializes the runtime's zone on the first
    local-time call in the process. Anything that formatted a local time
    earlier (logging, a test runner, a task that imports this module late)
    has already used that one chance, so ask the runtime to reload instead.
    """
    try:
        import ctypes

        ctypes.CDLL("ucrtbase")._tzset()
    except (ImportError, OSError, AttributeError):
        # Not the universal C runtime: the first-call path below still
        # applies when nothing has read the local time yet.
        pass


def _pin_windows_crt_local_time_to_utc() -> None:
    """Make this process's C-runtime local time UTC without touching the OS.

    The old approach ran ``tzutil``, which switched the whole machine's time
    zone. Instead, give the Windows C runtime a POSIX-style ``TZ`` ("UTC0";
    it does not parse IANA names), reload its zone, then restore the original
    ``TZ``. The runtime keeps the zone it loaded, while the application
    config (which also reads ``TZ`` and hands it to IANA consumers such as
    Celery) sees the original value.

    Known limits, accepted because backend code computes times in explicit
    UTC and does not depend on the process-local zone:

    - Only this process is pinned. A child process is pinned when it imports
      this module, as the Celery workers and the scripts do.
    - ``time.timezone``, ``time.altzone`` and ``time.tzname`` keep the values
      Python computed at startup; use ``time.localtime()`` or ``datetime``.
    - A later ``_tzset()`` call by another library would reload the restored
      ``TZ`` and drop the pin.
    """
    original_tz = os.environ.get("TZ")
    os.environ["TZ"] = "UTC0"
    try:
        _reload_windows_crt_time_zone()
        # Also spend the runtime's one-time lazy initialization while ``TZ``
        # is UTC, so the first later local-time call cannot re-read ``TZ``.
        time.localtime()
    finally:
        if original_tz is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = original_tz


# Run before the imports below so they cannot read the local zone first. That
# is why each of them carries an E402 suppression.
if os.name == "nt":
    _pin_windows_crt_local_time_to_utc()

from dataclasses import dataclass  # noqa: E402
from pathlib import Path  # noqa: E402

from dotenv import load_dotenv  # noqa: E402
from flasgger import Swagger  # noqa: E402
from flask import Flask  # noqa: E402
from flask_cors import CORS  # noqa: E402
from flask_migrate import Migrate  # noqa: E402
from flaskr.framework.plugin.plugin_manager import (  # noqa: E402
    enable_plugin_manager,
    get_plugin_manager,
)

# Set the process time zone from config on POSIX platforms (Windows is handled
# at the top of this module).
if os.name != "nt":
    # Load environment variables first so we can use get_config
    if not os.getenv("SKIP_LOAD_DOTENV"):
        load_dotenv()
    from flaskr.common.config import get_config

    timezone = get_config("TZ")
    # This must stay a direct env write: time.tzset() reads the process TZ
    # environment variable, and it has to run at import time, before the
    # Flask app (and the registry-backed config instance) exists.
    os.environ["TZ"] = timezone
    time.tzset()


@dataclass(slots=True)
class _ApplicationState:
    app: Flask | None = None


_application_state = _ApplicationState()
app: Flask | None = None


def load_services_and_plugins(flask_app: Flask, plugin_manager: object) -> None:
    """Load service modules, register their routes, then load flaskr/plugins.

    Service routes are registered before the plugin directory loads so plugin
    callbacks can find their view functions.
    """
    from flaskr.framework.plugin.load_plugin import load_plugins_from_dir
    from flaskr.route import register_service_routes

    load_plugins_from_dir(flask_app, str(Path("flaskr") / "service"))
    register_service_routes(flask_app)
    try:
        load_plugins_from_dir(
            flask_app, str(Path("flaskr") / "plugins"), plugin_manager
        )
    except Exception as e:
        flask_app.logger.warning("load plugins error: %s", e)


def create_app(*, serving_http: bool = True) -> Flask:
    """Create and configure the Flask application."""
    if _application_state.app is not None:
        return _application_state.app
    import pymysql

    pymysql.install_as_MySQLdb()
    flask_app = Flask(__name__, instance_relative_config=True)
    # Record the process role before plugins/routes can schedule HTTP work.
    flask_app.extensions["serving_http"] = serving_http
    CORS(
        flask_app,
        resources={
            r"/api/*": {
                "origins": [
                    "http://localhost:3000",
                    "http://127.0.0.1:3000",
                ],
                "allow_headers": "*",
                "methods": ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            }
        },
        supports_credentials=True,
    )
    from flaskr.common import Config, init_log
    from flaskr.common.http import init_sensitive_body_policy
    from flaskr.common.observability import init_observability

    flask_app.config = Config(flask_app.config, flask_app)

    # init observability before request logging so trace ids are available in logs
    init_observability(flask_app)
    # init log
    init_log(flask_app)
    # Logging skips opted-in bodies; enforce their limits before auth JSON parsing.
    init_sensitive_body_policy(flask_app)
    flask_app = enable_plugin_manager(flask_app)
    flask_app.logger.info("ai-shifu-api mode: %s", flask_app.config.get("MODE", "api"))
    # init database
    from flaskr import dao

    dao.init_db(flask_app)

    # init i18n
    from flaskr.i18n import load_translations

    load_translations(flask_app)

    # init redis
    dao.init_redis(flask_app)

    from flaskr.service.user.auth import register_builtin_providers

    register_builtin_providers()

    from flaskr.service.user.captcha import log_captcha_override_status
    from flaskr.service.user.verification_codes import (
        log_universal_verification_code_status,
    )

    log_universal_verification_code_status(flask_app)
    log_captcha_override_status(flask_app)

    # Init LLM
    with flask_app.app_context():
        from flaskr.api import llm  # noqa: F401
    # init langfuse
    from flaskr import api

    api.init_langfuse(flask_app)
    plugin_manager = get_plugin_manager()
    if plugin_manager is None:
        message = "Plugin manager is not enabled"
        raise RuntimeError(message)
    load_services_and_plugins(flask_app, plugin_manager)

    Migrate(flask_app, dao.db)
    # register route
    from flaskr.route import register_route

    flask_app = register_route(flask_app)
    # init swagger
    if flask_app.config.get("SWAGGER_ENABLED", False):
        from flaskr.common import sanitize_swagger_docstring, swagger_config

        flask_app.logger.info("swagger init ...")
        Swagger(
            flask_app,
            config=swagger_config,
            sanitizer=sanitize_swagger_docstring,
            merge=True,
        )

    # enable hot reload
    if flask_app.config.get("ENV") == "development":
        plugin_manager.enable_hot_reload()

    _application_state.app = flask_app
    return flask_app


def _require_serving_llm_config(flask_app: Flask) -> None:
    """Fail API startup when course model 1 is missing or unroutable."""
    from flaskr.common.config import (
        EnvironmentConfigError,
        validate_serving_llm_config,
    )

    try:
        validate_serving_llm_config()
    except EnvironmentConfigError:
        flask_app.logger.exception("Environment configuration error")
        raise


if __name__ == "__main__":
    app = create_app()
    _require_serving_llm_config(app)
    # Only enable debug mode if explicitly running in development environment
    # Binding to all interfaces is required for the containerized dev server.
    app.run(host="0.0.0.0", port=5800, debug=app.config.get("ENV") == "development")  # noqa: S104
elif not os.getenv("SKIP_APP_AUTOCREATE"):
    app = create_app()
    from flaskr.framework.plugin.enable_plugin import enable_plugins

    enable_plugins(app)
    from flaskr.command import enable_commands

    enable_commands(app)
    from flaskr.common.config import current_process_requires_serving_llm_config

    if current_process_requires_serving_llm_config():
        _require_serving_llm_config(app)
