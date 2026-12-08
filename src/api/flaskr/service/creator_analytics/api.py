"""Stable entry points for permission-checked creator analytics queries."""

from flaskr.service.creator_analytics.credit_detail import run as run_credit_detail
from flaskr.service.creator_analytics.funcs import run_dsl

__all__ = ["run_credit_detail", "run_dsl"]
