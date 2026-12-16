"""Regression tests for unbounded ``**`` exponentiation in requirement expressions.

``src/datum/expr.py`` maps ``ast.Pow`` straight onto ``operator.pow`` with no bound on
the exponent, so an expression such as ``9**9**9`` or ``10**10**10`` asks CPython to
materialise an integer with billions of digits.  That pins a CPU core and hundreds of
megabytes inside ``datum serve`` and ``datum rerun`` — a denial of service against the
local web app and the CLI, and the trailing ``float()`` then only reports a confusing
``OverflowError`` once the machine has already paid for it.

Every hostile expression below is evaluated in a short-lived child process carrying
address-space and CPU rlimits, so a missing guard costs a handful of seconds instead of
wedging (or OOM-killing) the whole test session.  Ordinary arithmetic is exercised
in-process and must keep its exact current semantics.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from datum.expr import evaluate, names
from datum.store import DatumError

_REPO_ROOT = Path(__file__).resolve().parents[1]

# Runs in a child interpreter: cap the damage a missing guard can do, then report
# whether ``evaluate`` refused the expression with a DatumError or not.
_CHILD_SOURCE = r"""
import json
import sys

try:
    import resource
    for _res, _limit in ((resource.RLIMIT_AS, 512 * 1024 * 1024),
                         (resource.RLIMIT_CPU, 15)):
        try:
            resource.setrlimit(_res, (_limit, _limit))
        except (ValueError, OSError):
            pass
except ImportError:
    pass

from datum.expr import evaluate
from datum.store import DatumError

expr = json.loads(sys.argv[1])
values = json.loads(sys.argv[2])
try:
    result = evaluate(expr, values)
except DatumError as exc:
    print(json.dumps({"refused": True, "error": str(exc)}))
except BaseException as exc:  # OverflowError, MemoryError, RecursionError, ...
    print(json.dumps({"refused": False, "error": type(exc).__name__}))
else:
    print(json.dumps({"refused": False, "result": result}))
"""


def _evaluate_in_child(expr: str, values: dict | None = None, timeout: float = 8.0) -> dict:
    """Evaluate *expr* out of process; never let a runaway ``**`` reach the session."""
    env = dict(os.environ)
    src = _REPO_ROOT / "src"
    if src.is_dir():
        extra = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = os.pathsep.join(p for p in (str(src), extra) if p)
    try:
        proc = subprocess.run(
            [sys.executable, "-c", _CHILD_SOURCE, json.dumps(expr), json.dumps(values or {})],
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=str(_REPO_ROOT),
            env=env,
        )
    except subprocess.TimeoutExpired:
        return {"refused": False, "error": "TimeoutExpired: expression never terminated"}
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    if not lines:
        return {"refused": False, "error": f"child died without a verdict (rc={proc.returncode})"}
    return json.loads(lines[-1])


def _assert_refused(expr: str, values: dict | None = None, timeout: float = 8.0) -> None:
    """A dangerous expression must be refused with a clean DatumError, never computed."""
    outcome = _evaluate_in_child(expr, values, timeout)
    assert outcome.get("refused") is True, (
        f"expression {expr!r} with values {values or {}} was not refused with a DatumError; "
        f"got {outcome!r}"
    )


# ---------------------------------------------------------------------------
# 1. Chained constant exponentiation must be refused before any allocation
# ---------------------------------------------------------------------------

class TestChainedConstantExponentIsRefused:
    """``**`` is right-associative, so ``9**9**9`` means ``9**387420489`` —
    roughly 150 MB of digits built by dozens of giant multiplications.  The guard
    has to stop this before evaluation, not after the machine is already busy."""

    def test_nine_pow_nine_pow_nine(self):
        _assert_refused("9**9**9", timeout=10.0)

    def test_ten_pow_ten_pow_ten(self):
        _assert_refused("10**10**10")

    def test_huge_constant_exponent(self):
        _assert_refused("2**999999999")


# ---------------------------------------------------------------------------
# 2. Parameter-driven exponents must be bounded too
# ---------------------------------------------------------------------------

class TestParameterDrivenExponentIsBounded:
    """Real requirement expressions read their operands from the parameter
    register, so the bound cannot live only in the literal-folding path."""

    def test_huge_parameter_exponent(self):
        _assert_refused("base**exp", {"base": 2, "exp": 10 ** 12})

    def test_chained_parameter_exponent(self):
        _assert_refused("a**b**c", {"a": 2, "b": 50, "c": 50})

    def test_exponent_beyond_the_allowed_bound(self):
        """|exponent| = 128 is past the small bound; refuse it up front."""
        _assert_refused("3**128")


# ---------------------------------------------------------------------------
# 3. Ordinary arithmetic keeps its exact current behaviour
# ---------------------------------------------------------------------------

class TestOrdinaryArithmeticIsUnaffected:
    """Bounding ``**`` must not disturb the rest of the expression language."""

    def test_small_constant_power(self):
        assert evaluate("2**10", {}) == 1024.0

    def test_parameter_power(self):
        assert evaluate("x**3", {"x": 5}) == 125.0

    def test_power_inside_a_larger_expression(self):
        assert evaluate("2 + x**2", {"x": 4}) == 18.0

    def test_negative_exponent(self):
        assert evaluate("2**-3", {}) == pytest.approx(0.125)

    def test_division_stays_true_division(self):
        assert evaluate("a / b", {"a": 4, "b": 3}) == pytest.approx(4 / 3)

    def test_names_still_reported_for_power_expressions(self):
        assert names("x**2 + y") == ["x", "y"]

    def test_unknown_parameter_still_reported(self):
        with pytest.raises(DatumError):
            evaluate("x**2", {})


# ---------------------------------------------------------------------------
# 4. The RESULT size is bounded, not just the exponent
# ---------------------------------------------------------------------------

_TIMED_CHILD_SOURCE = r"""
import json
import sys
import time

from datum.expr import evaluate
from datum.store import DatumError

t0 = time.perf_counter()
try:
    evaluate(json.loads(sys.argv[1]), {})
except DatumError as exc:
    print(json.dumps({"refused": True, "elapsed": time.perf_counter() - t0, "error": str(exc)}))
except BaseException as exc:
    print(json.dumps({"refused": False, "elapsed": time.perf_counter() - t0, "error": type(exc).__name__}))
else:
    print(json.dumps({"refused": False, "elapsed": time.perf_counter() - t0}))
"""


def test_nested_powers_with_small_exponents_are_refused_fast():
    """Every exponent here is 64 (inside the exponent cap), but nesting squares the digit
    count each level: the last power would build an integer of ~1e9 digits."""
    expr = "((((9**64)**64)**64)**64)**64"
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(p for p in (str(_REPO_ROOT / "src"), env.get("PYTHONPATH", "")) if p)
    try:
        proc = subprocess.run([sys.executable, "-c", _TIMED_CHILD_SOURCE, json.dumps(expr)],
                              capture_output=True, text=True, timeout=30, cwd=str(_REPO_ROOT), env=env)
    except subprocess.TimeoutExpired:
        pytest.fail(f"{expr!r} did not finish within 30 s")
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    assert lines, f"child died without a verdict: rc={proc.returncode} stderr={proc.stderr[-500:]!r}"
    outcome = json.loads(lines[-1])
    assert outcome["refused"] is True, outcome
    assert outcome["elapsed"] < 2.0, outcome


@pytest.mark.parametrize("expr, values", [
    ("((10**64)**64)**64", {}),
    ("(b**e)**e * 0", {"b": 10 ** 64, "e": 64}),
])
def test_result_bound_refuses_large_integer_results(expr, values):
    """Integer powers whose result would exceed the digit cap are refused, even when the
    final value would be finite (``* 0``)."""
    with pytest.raises(DatumError, match="too large"):
        evaluate(expr, values)


@pytest.mark.parametrize("expr, expected", [
    ("0**64", 0.0), ("0**0", 1.0), ("1**64", 1.0),
    ("(-1)**63", -1.0), ("(-2)**3", -8.0), ("2**-64", 2.0 ** -64), ("9**0.5", 3.0),
    ("(9**64)**2", float(9 ** 128)), ("0.5**64", 0.5 ** 64),
])
def test_power_edge_cases_still_evaluate(expr, expected):
    assert evaluate(expr, {}) == pytest.approx(expected)


@pytest.mark.parametrize("expr", ["True**64", "False**3", "2**True"])
def test_boolean_literals_are_refused_in_powers(expr):
    # Wave 2 refuses bool constants in expressions outright.
    with pytest.raises(DatumError, match="not allowed"):
        evaluate(expr, {})
