"""Celery application entrypoint for worker and beat processes."""

from __future__ import annotations

from flaskr.common.celery_app import get_celery_app
from flaskr.common.config import validate_serving_llm_config

celery_app = get_celery_app()
validate_serving_llm_config()
