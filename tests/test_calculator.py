"""Safe calculator: arithmetic, unit scales, and everything that must be rejected."""
import pytest

from agent.calculator import CalculationError, calculate, parse_unit


def test_eval_set_calculations():
    q27 = calculate("pct_change(eps_25, eps_24)", {"eps_25": (12.56, "INR"), "eps_24": (10.44, "INR")}, "%")
    assert round(q27["value"], 2) == 20.31
    q51 = calculate("rev / heads", {"rev": (255324, "INR crore"), "heads": (607979, "employees")}, "INR lakh")
    assert round(q51["value"], 1) == 42.0
    q16 = calculate("profit / rev * 100", {"profit": (131354, "INR million"), "rev": (890884, "INR million")}, "%")
    assert round(q16["value"], 2) == 14.74
    q55 = calculate("h25 - h24", {"h25": (233346, "employees"), "h24": (234054, "employees")}, "employees")
    assert q55["value"] == -708


def test_scales_are_converted_between_inputs_and_result():
    mixed = calculate("a + b", {"a": (1, "INR crore"), "b": (50, "INR lakh")}, "INR million")
    assert mixed["value"] == pytest.approx(15.0)  # 1.5 crore = 15 million
    ratio = calculate("a / b", {"a": (100, "INR crore"), "b": (1000, "INR million")})
    assert ratio["value"] == pytest.approx(1.0)


def test_parse_unit():
    assert parse_unit("INR crore") == ("INR", 1e7)
    assert parse_unit("₹ in million") == ("INR", 1e6)
    assert parse_unit("USD billion") == ("USD", 1e9)
    assert parse_unit("%") == (None, 1.0)
    assert parse_unit(None) == (None, 1.0)


def test_functions():
    assert calculate("round(max(a, b) - min(a, b), 1)", {"a": (6.06, "%"), "b": (5.99, "%")})["value"] == 0.1
    assert calculate("abs(-2) ** 3", {})["value"] == 8


@pytest.mark.parametrize("expression", [
    "__import__('os').system('echo hi')",
    "a.__class__",
    "open('x')",
    "[a for a in (1, 2)]",
    "lambda: 1",
    "a[0]",
    "'text'",
    "2 ** 1000",
    "1 / 0",
    "a if a else 0",
    "round(a, ndigits=2)",
    "True + 1",
])
def test_rejected(expression):
    with pytest.raises(CalculationError):
        calculate(expression, {"a": (1.0, None)})


def test_unknown_variable_missing_value_and_mixed_currencies():
    with pytest.raises(CalculationError, match="unknown variable"):
        calculate("a + b", {"a": (1, None)})
    with pytest.raises(CalculationError, match="no numeric value"):
        calculate("a * 2", {"a": (None, None)})
    with pytest.raises(CalculationError, match="mixes currencies"):
        calculate("a + b", {"a": (1, "INR crore"), "b": (1, "USD million")})
