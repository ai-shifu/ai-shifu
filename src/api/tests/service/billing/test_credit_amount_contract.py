"""Pin the fixed credit ledger unit and the shared credit amount check."""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import TYPE_CHECKING

import pytest
from flaskr.dao import db
from flaskr.service.billing import api as billing_api
from flaskr.service.billing import primitives
from flaskr.service.billing.primitives import (
    CREDIT_AMOUNT_LIMIT,
    CREDIT_LEDGER_SCALE,
    CREDIT_LEDGER_UNIT,
    credit_decimal_to_number,
    parse_credit_amount,
    quantize_credit_amount,
)
from flaskr.service.common.models import AppError
from flaskr.service.config import config_overrides
from flaskr.service.config.models import Config as SysConfig

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from flask import Flask

_LEGACY_KEY = "BILL_CREDIT_PRECISION"
_PARAM_ERROR_CODE = 2001

_ACCEPTED_POSITIVE = [
    ("5", Decimal("5.00")),
    (5, Decimal("5.00")),
    ("5.0000000000", Decimal("5.00")),
    ("0.01", Decimal("0.01")),
    ("1.25", Decimal("1.25")),
    (" 12.50 ", Decimal("12.50")),
    (12.5, Decimal("12.50")),
    (Decimal("3.10"), Decimal("3.10")),
    ("1e2", Decimal("100.00")),
    ("9999999999.99", Decimal("9999999999.99")),
]

_ACCEPTED_NEGATIVE = [
    ("-12.5", Decimal("-12.50")),
    ("-9999999999.99", Decimal("-9999999999.99")),
    ("-1", Decimal("-1.00")),
    ("-0.01", Decimal("-0.01")),
    (-12.5, Decimal("-12.50")),
    (Decimal("-3.10"), Decimal("-3.10")),
]

_REJECTED_NOT_A_NUMBER = [None, "", "   ", "abc", True, False]
_REJECTED_NOT_FINITE = [
    "NaN",
    "sNaN",
    "Infinity",
    "-Infinity",
    float("nan"),
    float("inf"),
    float("-inf"),
    Decimal("NaN"),
    Decimal("Infinity"),
    Decimal("-Infinity"),
]
_REJECTED_ZERO = ["0", "0.00", "-0", 0, Decimal(0)]
_REJECTED_NEGATIVE = ["-1", "-0.01", "-12.5", "-9999999999.99", -1]
_REJECTED_TOO_MANY_DECIMALS = ["0.001", "1.005", "1E-400", Decimal("12.345")]
_REJECTED_TOO_LARGE = [
    "10000000000",
    "10000000000.00",
    "1E+30",
    "1E+1000000",
    10_000_000_000,
]
_REJECTED_SIGNED_MAGNITUDE = [
    "-10000000000",
    "-0.001",
    "-1.005",
    "-1E+30",
    "-1E-400",
]

_REJECTED_IN_EVERY_MODE = [
    *_REJECTED_NOT_A_NUMBER,
    *_REJECTED_NOT_FINITE,
    *_REJECTED_ZERO,
    *_REJECTED_TOO_MANY_DECIMALS,
    *_REJECTED_TOO_LARGE,
]


def _assert_two_decimal_amount(result: object, expected: Decimal) -> None:
    assert isinstance(result, Decimal)
    assert result == expected
    assert result.as_tuple().exponent == -2


def _assert_rejected(
    app: Flask, value: object, *, field: str, signed: bool
) -> AppError:
    with app.app_context(), pytest.raises(AppError) as caught:
        parse_credit_amount(value, field=field, signed=signed)
    assert caught.value.code == _PARAM_ERROR_CODE
    assert field in str(caught.value.message)
    return caught.value


@pytest.fixture
def stored_precision_of_four(app: Flask) -> Iterator[None]:
    """Store a live ``sys_configs`` row that asks for four decimals."""
    config_bid = uuid.uuid4().hex
    with app.app_context():
        db.session.add(
            SysConfig(
                config_bid=config_bid,
                key=_LEGACY_KEY,
                value="4",
                is_encrypted=0,
                remark="",
                updated_by="",
            )
        )
        db.session.commit()
        try:
            yield
        finally:
            db.session.rollback()
            SysConfig.query.filter_by(config_bid=config_bid).delete()
            db.session.commit()


def test_ledger_unit_constants_are_fixed_at_two_decimals() -> None:
    scale, unit, limit = CREDIT_LEDGER_SCALE, CREDIT_LEDGER_UNIT, CREDIT_AMOUNT_LIMIT

    assert type(scale) is int
    assert scale == 2
    assert isinstance(unit, Decimal)
    assert unit == Decimal("0.01")
    assert unit.as_tuple().exponent == -2
    assert isinstance(limit, Decimal)
    assert limit == Decimal(10) ** 10
    assert limit == Decimal(10_000_000_000)


def test_precision_helpers_are_removed_from_primitives() -> None:
    for name in (
        "get_billing_credit_precision",
        "clamp_billing_credit_precision",
        "build_credit_quantizer",
    ):
        assert not hasattr(primitives, name)


def test_billing_api_exports_the_shared_helpers(app: Flask) -> None:
    _assert_two_decimal_amount(
        billing_api.parse_credit_amount(" 12.50 ", field="amount"), Decimal("12.50")
    )
    _assert_two_decimal_amount(
        billing_api.parse_credit_amount("-12.5", field="amount", signed=True),
        Decimal("-12.50"),
    )
    _assert_two_decimal_amount(
        billing_api.quantize_credit_amount("1.005"), Decimal("1.01")
    )
    assert billing_api.credit_decimal_to_number("1.005") == 1.01
    with app.app_context(), pytest.raises(AppError) as caught:
        billing_api.parse_credit_amount("1.005", field="exported_amount")
    assert caught.value.code == _PARAM_ERROR_CODE
    assert "exported_amount" in str(caught.value.message)
    with pytest.raises(TypeError):
        billing_api.quantize_credit_amount("1.005", precision=2)
    with pytest.raises(TypeError):
        billing_api.credit_decimal_to_number("1.005", precision=2)


@pytest.mark.parametrize(("value", "expected"), _ACCEPTED_POSITIVE)
def test_parse_credit_amount_accepts_positive_amount(
    value: object, expected: Decimal
) -> None:
    _assert_two_decimal_amount(parse_credit_amount(value, field="amount"), expected)


@pytest.mark.parametrize(("value", "expected"), _ACCEPTED_POSITIVE)
def test_parse_credit_amount_signed_accepts_positive_amount(
    value: object, expected: Decimal
) -> None:
    _assert_two_decimal_amount(
        parse_credit_amount(value, field="amount", signed=True), expected
    )


@pytest.mark.parametrize(("value", "expected"), _ACCEPTED_NEGATIVE)
def test_parse_credit_amount_signed_accepts_negative_amount(
    value: object, expected: Decimal
) -> None:
    _assert_two_decimal_amount(
        parse_credit_amount(value, field="amount", signed=True), expected
    )


def test_parse_credit_amount_accepts_up_to_one_unit_below_the_limit() -> None:
    largest = CREDIT_AMOUNT_LIMIT - CREDIT_LEDGER_UNIT

    _assert_two_decimal_amount(
        parse_credit_amount(str(largest), field="amount"), Decimal("9999999999.99")
    )
    _assert_two_decimal_amount(
        parse_credit_amount(str(-largest), field="amount", signed=True),
        Decimal("-9999999999.99"),
    )


@pytest.mark.parametrize("value", _REJECTED_NOT_A_NUMBER)
def test_parse_credit_amount_rejects_value_that_is_not_a_number(
    app: Flask, value: object
) -> None:
    _assert_rejected(app, value, field="amount", signed=False)


@pytest.mark.parametrize("value", _REJECTED_NOT_FINITE)
def test_parse_credit_amount_rejects_non_finite_amount(
    app: Flask, value: object
) -> None:
    _assert_rejected(app, value, field="amount", signed=False)


@pytest.mark.parametrize("value", _REJECTED_ZERO)
def test_parse_credit_amount_rejects_zero(app: Flask, value: object) -> None:
    _assert_rejected(app, value, field="amount", signed=False)


@pytest.mark.parametrize("value", _REJECTED_NEGATIVE)
def test_parse_credit_amount_rejects_negative_amount_by_default(
    app: Flask, value: object
) -> None:
    _assert_rejected(app, value, field="amount", signed=False)


@pytest.mark.parametrize("value", _REJECTED_TOO_MANY_DECIMALS)
def test_parse_credit_amount_rejects_more_than_two_decimals(
    app: Flask, value: object
) -> None:
    _assert_rejected(app, value, field="amount", signed=False)


@pytest.mark.parametrize("value", _REJECTED_TOO_LARGE)
def test_parse_credit_amount_rejects_amount_that_does_not_fit(
    app: Flask, value: object
) -> None:
    _assert_rejected(app, value, field="amount", signed=False)


def test_parse_credit_amount_rejects_the_exclusive_limit(app: Flask) -> None:
    _assert_rejected(app, str(CREDIT_AMOUNT_LIMIT), field="amount", signed=False)
    _assert_rejected(app, str(-CREDIT_AMOUNT_LIMIT), field="amount", signed=True)


@pytest.mark.parametrize("value", _REJECTED_IN_EVERY_MODE)
def test_parse_credit_amount_signed_applies_the_same_rules(
    app: Flask, value: object
) -> None:
    _assert_rejected(app, value, field="amount", signed=True)


@pytest.mark.parametrize("value", _REJECTED_SIGNED_MAGNITUDE)
def test_parse_credit_amount_signed_checks_the_magnitude(
    app: Flask, value: object
) -> None:
    _assert_rejected(app, value, field="amount", signed=True)


@pytest.mark.parametrize("value", ["1.005", "0.001", "12.345", "10.555", "1.255"])
def test_parse_credit_amount_does_not_round_extra_decimals(
    app: Flask, value: str
) -> None:
    _assert_rejected(app, value, field="amount", signed=False)
    _assert_rejected(app, f"-{value}", field="amount", signed=True)


@pytest.mark.parametrize("field", ["deduct_credit_amount", "bonus_credits_under_test"])
def test_parse_credit_amount_error_names_the_field_passed_in(
    app: Flask, field: str
) -> None:
    error = _assert_rejected(app, "abc", field=field, signed=False)

    for other in {"deduct_credit_amount", "bonus_credits_under_test"} - {field}:
        assert other not in str(error.message)


def test_parse_credit_amount_requires_field_as_keyword() -> None:
    with pytest.raises(TypeError):
        parse_credit_amount("5")
    with pytest.raises(TypeError):
        parse_credit_amount("5", "amount")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("1.005", Decimal("1.01")),
        ("1.004", Decimal("1.00")),
        ("2.675", Decimal("2.68")),
        ("-1.005", Decimal("-1.01")),
        ("-1.004", Decimal("-1.00")),
        ("0.005", Decimal("0.01")),
        ("0.004", Decimal("0.00")),
        (Decimal("1.005"), Decimal("1.01")),
        (Decimal("1.2345678901"), Decimal("1.23")),
        ("5", Decimal("5.00")),
        (5, Decimal("5.00")),
    ],
)
def test_quantize_credit_amount_rounds_half_up_to_two_decimals(
    value: object, expected: Decimal
) -> None:
    _assert_two_decimal_amount(quantize_credit_amount(value), expected)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("1.005", Decimal("1.01")),
        ("1.004", Decimal("1.00")),
        ("2.675", Decimal("2.68")),
        ("-1.005", Decimal("-1.01")),
    ],
)
def test_quantize_credit_amount_rounds_the_same_inside_an_app_context(
    app: Flask, value: str, expected: Decimal
) -> None:
    with app.app_context():
        result = quantize_credit_amount(value)

    _assert_two_decimal_amount(result, expected)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("1.005", 1.01),
        ("1.004", 1),
        ("2.675", 2.68),
        ("-1.005", -1.01),
        ("5.0000000000", 5),
        (Decimal("12.50"), 12.5),
    ],
)
def test_credit_decimal_to_number_rounds_half_up_to_two_decimals(
    value: object, expected: float
) -> None:
    result = credit_decimal_to_number(value)

    assert type(result) in {int, float}
    assert result == expected


@pytest.mark.parametrize("helper", [quantize_credit_amount, credit_decimal_to_number])
def test_rounding_helpers_take_no_precision_argument(
    helper: Callable[..., object],
) -> None:
    with pytest.raises(TypeError):
        helper("1.005", precision=2)
    with pytest.raises(TypeError):
        helper("1.005", precision=4)
    with pytest.raises(TypeError):
        helper("1.005", 4)


@pytest.mark.parametrize("legacy_value", ["4", "0", "10", "abc"])
def test_rounding_ignores_legacy_precision_in_the_environment(
    monkeypatch: pytest.MonkeyPatch, legacy_value: str
) -> None:
    monkeypatch.setenv(_LEGACY_KEY, legacy_value)

    _assert_two_decimal_amount(quantize_credit_amount("1.005"), Decimal("1.01"))
    _assert_two_decimal_amount(quantize_credit_amount("1.004"), Decimal("1.00"))
    _assert_two_decimal_amount(quantize_credit_amount("1.23456"), Decimal("1.23"))
    assert credit_decimal_to_number("1.005") == 1.01
    assert credit_decimal_to_number("1.23456") == 1.23


def test_rounding_ignores_legacy_precision_in_the_environment_inside_an_app_context(
    app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(_LEGACY_KEY, "4")

    with app.app_context():
        _assert_two_decimal_amount(quantize_credit_amount("1.005"), Decimal("1.01"))
        _assert_two_decimal_amount(quantize_credit_amount("1.23456"), Decimal("1.23"))
        assert credit_decimal_to_number("1.23456") == 1.23


@pytest.mark.parametrize("legacy_value", [4, "4", 0])
def test_rounding_ignores_legacy_precision_in_thread_local_overrides(
    legacy_value: object,
) -> None:
    with config_overrides({_LEGACY_KEY: legacy_value}):
        _assert_two_decimal_amount(quantize_credit_amount("1.005"), Decimal("1.01"))
        _assert_two_decimal_amount(quantize_credit_amount("1.004"), Decimal("1.00"))
        _assert_two_decimal_amount(quantize_credit_amount("1.23456"), Decimal("1.23"))
        assert credit_decimal_to_number("1.005") == 1.01
        assert credit_decimal_to_number("1.23456") == 1.23


def test_rounding_ignores_legacy_precision_in_thread_local_overrides_inside_an_app_context(
    app: Flask,
) -> None:
    with app.app_context(), config_overrides({_LEGACY_KEY: 4}):
        _assert_two_decimal_amount(quantize_credit_amount("1.005"), Decimal("1.01"))
        _assert_two_decimal_amount(quantize_credit_amount("1.23456"), Decimal("1.23"))
        assert credit_decimal_to_number("1.23456") == 1.23


@pytest.mark.usefixtures("stored_precision_of_four")
def test_rounding_ignores_legacy_precision_stored_in_sys_configs(app: Flask) -> None:
    with app.app_context():
        _assert_two_decimal_amount(quantize_credit_amount("1.005"), Decimal("1.01"))
        _assert_two_decimal_amount(quantize_credit_amount("1.004"), Decimal("1.00"))
        _assert_two_decimal_amount(quantize_credit_amount("1.23456"), Decimal("1.23"))
        assert credit_decimal_to_number("1.23456") == 1.23


@pytest.mark.parametrize("legacy_value", ["4", "0"])
def test_parse_credit_amount_ignores_legacy_precision(
    app: Flask, monkeypatch: pytest.MonkeyPatch, legacy_value: str
) -> None:
    monkeypatch.setenv(_LEGACY_KEY, legacy_value)

    with app.app_context(), config_overrides({_LEGACY_KEY: int(legacy_value)}):
        _assert_two_decimal_amount(
            parse_credit_amount("1.25", field="amount"), Decimal("1.25")
        )
        _assert_two_decimal_amount(
            parse_credit_amount("0.25", field="amount"), Decimal("0.25")
        )
    with config_overrides({_LEGACY_KEY: int(legacy_value)}):
        _assert_rejected(app, "0.001", field="amount", signed=False)
        _assert_rejected(app, "1.005", field="amount", signed=False)
