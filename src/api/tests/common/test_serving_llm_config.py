"""Verify which process entry points require a serving model ID."""

from __future__ import annotations

import pytest
from flaskr.common.config import current_process_requires_serving_llm_config


@pytest.mark.parametrize(
    ("argv", "main_module", "expected"),
    [
        (["gunicorn", "-b", "0.0.0.0:5800", "app:app"], False, True),
        (["/usr/local/bin/gunicorn", "app:app"], False, True),
        (["python", "-m", "gunicorn", "app:app"], False, True),
        (["flask", "run"], False, True),
        (["/usr/bin/flask", "--app", "app.py", "run"], False, True),
        (["python", "-m", "flask", "run"], False, True),
        (["app.py"], True, True),
        (["flask", "db", "upgrade"], False, False),
        (["flask", "--app", "app.py", "db", "upgrade"], False, False),
        (["flask", "console", "update_demo_shifu"], False, False),
        (["python", "scripts/repair_dev_migration_state.py"], False, False),
        (
            ["python", "-m", "celery", "-A", "celery_app:celery_app", "worker"],
            False,
            False,
        ),
        (["pytest", "-q"], False, False),
    ],
)
def test_serving_process_detection(
    argv: list[str], main_module: bool, expected: bool
) -> None:
    """API serving commands require a model ID; bootstrap commands do not."""
    assert (
        current_process_requires_serving_llm_config(argv, main_module=main_module)
        is expected
    )
