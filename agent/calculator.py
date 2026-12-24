"""Safe arithmetic with unit scales: the only place the agent does maths.

    calculate("pct_change(eps_25, eps_24)", {"eps_25": (12.56, "INR"), "eps_24": (10.44, "INR")}, "%")
    -> {"value": 20.31..., "unit": "%", ...}
    calculate("rev / heads", {"rev": (255324, "INR crore"), "heads": (607979, "employees")}, "INR lakh")
    -> {"value": 41.99..., "unit": "INR lakh", ...}

Safety: the expression is parsed with `ast` and only these nodes are evaluated: numbers,
variable names, + - * / ** (exponent at most 10), unary minus/plus, parentheses, and calls
to abs, round, min, max, pct_change. Anything else (attributes, subscripts, strings,
lambdas, comprehensions, other names) is rejected before evaluation. Nothing is passed to
eval() or exec().

Units: a currency amount ("INR crore", "INR million", "USD billion", ...) is converted to
the base unit (1 rupee or 1 dollar) before evaluation. If `result_unit` names a currency
scale, the result is converted back from the base unit to it. One expression may not mix
currencies. Units without a currency scale (%, employees, plain INR per share) are used as
given.
"""
import ast
import math
import operator
import re

SCALES = {"crore": 1e7, "crores": 1e7, "cr": 1e7, "lakh": 1e5, "lakhs": 1e5, "lac": 1e5,
          "million": 1e6, "millions": 1e6, "mn": 1e6, "billion": 1e9, "billions": 1e9,
          "bn": 1e9, "thousand": 1e3, "thousands": 1e3}
CURRENCIES = {"inr": "INR", "rs": "INR", "rupees": "INR", "₹": "INR", "usd": "USD", "$": "USD",
              "us$": "USD", "dollars": "USD"}

BINARY = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
          ast.Div: operator.truediv, ast.Pow: operator.pow}
UNARY = {ast.USub: operator.neg, ast.UAdd: operator.pos}
MAX_EXPONENT = 10
MAX_LENGTH = 500


def pct_change(new: float, old: float) -> float:
    """(new - old) / |old| x 100."""
    if old == 0:
        raise CalculationError("pct_change: old value is 0")
    return (new - old) / abs(old) * 100


FUNCTIONS = {"abs": abs, "round": round, "min": min, "max": max, "pct_change": pct_change}


class CalculationError(ValueError):
    pass


def parse_unit(unit: str | None) -> tuple[str | None, float]:
    """'INR crore' -> ('INR', 1e7); 'USD million' -> ('USD', 1e6); '%' -> (None, 1.0);
    'INR' (per share) -> ('INR', 1.0)."""
    text = (unit or "").lower().replace("₹", " ₹ ").replace("$", " $ ")
    words = re.findall(r"us\$|[a-z]+|₹|\$", text)
    currency = next((CURRENCIES[w] for w in words if w in CURRENCIES), None)
    scale = next((SCALES[w] for w in words if w in SCALES), 1.0)
    return currency, scale


def _evaluate(node: ast.AST, names: dict[str, float]) -> float:
    if isinstance(node, ast.Expression):
        return _evaluate(node.body, names)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return float(node.value)
    if isinstance(node, ast.Name):
        if node.id not in names:
            raise CalculationError(f"unknown variable {node.id!r}")
        return names[node.id]
    if isinstance(node, ast.BinOp) and type(node.op) in BINARY:
        left, right = _evaluate(node.left, names), _evaluate(node.right, names)
        if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
            raise CalculationError(f"exponent {right:g} is larger than {MAX_EXPONENT}")
        if isinstance(node.op, ast.Div) and right == 0:
            raise CalculationError("division by zero")
        return BINARY[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in UNARY:
        return UNARY[type(node.op)](_evaluate(node.operand, names))
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in FUNCTIONS
            and not node.keywords):
        args = [_evaluate(a, names) for a in node.args]
        if node.func.id == "round" and len(args) == 2:
            args[1] = int(args[1])
        return float(FUNCTIONS[node.func.id](*args))
    raise CalculationError(f"not allowed in an expression: {ast.dump(node)[:80]}")


def calculate(expression: str, variables: dict[str, tuple[float, str | None]],
              result_unit: str | None = None) -> dict:
    """Evaluate `expression` over `variables` ({name: (value, unit)}).
    Returns {"expression", "inputs", "value", "unit"}; raises CalculationError."""
    if len(expression) > MAX_LENGTH:
        raise CalculationError("expression too long")
    try:
        tree = ast.parse(expression.strip(), mode="eval")
    except SyntaxError as error:
        raise CalculationError(f"syntax error: {error.msg}") from None

    used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} - set(FUNCTIONS)
    currencies, names, inputs = set(), {}, {}
    for name in used:
        if name not in variables:
            raise CalculationError(f"unknown variable {name!r}")
        value, unit = variables[name]
        if value is None or isinstance(value, str):
            raise CalculationError(f"variable {name!r} has no numeric value")
        currency, scale = parse_unit(unit)
        if currency and scale != 1.0:
            currencies.add(currency)
            names[name] = float(value) * scale  # to rupees / dollars
        else:
            if currency:
                currencies.add(currency)
            names[name] = float(value)
        inputs[name] = {"value": value, "unit": unit}
    if len(currencies) > 1:
        raise CalculationError(f"expression mixes currencies: {sorted(currencies)}")

    value = _evaluate(tree, names)
    if not math.isfinite(value):
        raise CalculationError("result is not a finite number")
    out_currency, out_scale = parse_unit(result_unit)
    if out_currency and out_scale != 1.0:
        value /= out_scale
    return {"expression": expression, "inputs": inputs, "value": value, "unit": result_unit}
