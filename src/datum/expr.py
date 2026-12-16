"""A tiny, safe arithmetic expression evaluator for requirement expressions.

Allowed: numbers, parameter names, ``+ - * / ** %``, unary minus, parentheses and the
functions ``abs min max sqrt``. Nothing else (no attribute access, no calls to arbitrary names).

``**`` is additionally bounded: an exponent whose magnitude exceeds ``_MAX_EXPONENT`` is refused
before evaluation, so a hostile requirement such as ``9**9**9`` can never ask CPython to build a
giant integer (CPU/memory denial of service against ``datum serve`` and ``datum rerun``).
"""
from __future__ import annotations

import ast
import functools
import math
import operator
from typing import Any, Mapping

from .store import DatumError

# Largest exponent magnitude ``**`` may carry. Python's ``**`` is unbounded and right-associative,
# so ``9**9**9`` means ``9**387420489``: hundreds of megabytes of digits and a pinned CPU core.
# The bound is checked before the power is computed, so the allocation never happens.
_MAX_EXPONENT = 64

# Largest integer result ``**`` may build, in decimal digits. Capping the exponent alone is not
# enough: nesting squares the digit count each level, so ``((((9**64)**64)**64)**64)**64`` keeps every
# exponent at 64 yet asks for ~1e9 digits. Floats overflow near 1e308 anyway, so integers this
# long are meaningless for engineering expressions; the estimate is checked before computing.
_MAX_RESULT_DIGITS = 10_000


def _short(x: Any) -> str:
    """repr() for error messages that never renders a huge integer (str() of one is slow and
    raises ValueError past CPython's int-to-str digit limit)."""
    if isinstance(x, int) and not isinstance(x, bool) and x.bit_length() > 200:
        return f"<{x.bit_length()}-bit integer>"
    return repr(x)


def _pow(base: Any, exp: Any) -> Any:
    """``base ** exp`` with a hard, pre-evaluation bound on the exponent.

    Also refuses an integer power whose result would exceed ``_MAX_RESULT_DIGITS`` digits, which
    catches nested powers that each keep a small exponent. Refuses any exponent whose magnitude
    exceeds ``_MAX_EXPONENT`` (this covers literal exponents,
    parameter-driven exponents and the inner power of a chained ``a**b**c``), and turns the
    arithmetic failures a large-but-legal power can still raise into a clean ``DatumError`` instead
    of leaking ``OverflowError``/``MemoryError`` out of the evaluator.
    """
    try:
        magnitude = abs(exp)
        too_big = magnitude > _MAX_EXPONENT
    except TypeError as e:
        raise DatumError(f"cannot raise {_short(base)} to {_short(exp)}: {e}") from None
    if too_big:
        raise DatumError(f"exponent {exp!r} is too large (|exponent| must be <= {_MAX_EXPONENT})")
    # Only an int ** positive-int power builds an exact (unbounded) integer; float results
    # overflow cleanly, and |base| <= 1 or exp <= 0 cannot grow.
    if isinstance(base, int) and isinstance(exp, int) and exp > 0 and abs(base) > 1:
        digits = exp * math.log10(abs(base))
        if digits > _MAX_RESULT_DIGITS:
            raise DatumError(
                f"result of {_short(base)} ** {exp!r} is too large (~{digits:.0f} digits; limit {_MAX_RESULT_DIGITS})")
    try:
        return operator.pow(base, exp)
    except (OverflowError, MemoryError, ValueError, TypeError) as e:
        raise DatumError(f"cannot evaluate {_short(base)} ** {exp!r}: {e}") from None


def _sqrt(val: Any) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise DatumError(f"sqrt argument must be numeric, got {val!r}")
    x = float(val)
    if not math.isfinite(x) or x < 0:
        raise DatumError(f"sqrt domain error: argument {val!r} must be >= 0 and finite")
    return math.sqrt(x)


def _neg(val: Any) -> Any:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise DatumError(f"unary '-' requires numeric operand, got {val!r}")
    return operator.neg(val)


_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: _pow, ast.Mod: operator.mod}
_UN = {ast.USub: _neg, ast.UAdd: operator.pos}
_FUNCS = {"abs": abs, "min": min, "max": max, "sqrt": _sqrt}


@functools.lru_cache(maxsize=512)
def _parse(expr: str) -> ast.Expression:
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as e:
        raise DatumError(f"bad expression {expr!r}: {e.msg}") from None
    for node in ast.walk(tree):
        ok = isinstance(node, (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Constant, ast.Name, ast.Call, ast.Load,
                               *_BIN, *_UN))
        if isinstance(node, ast.Constant) and (isinstance(node.value, bool) or not isinstance(node.value, (int, float))):
            ok = False
        if isinstance(node, ast.Call) and not (isinstance(node.func, ast.Name) and node.func.id in _FUNCS
                                               and not node.keywords):
            ok = False
        if not ok:
            raise DatumError(f"expression {expr!r} uses something not allowed ({type(node).__name__})")
    return tree


def names(expr: str) -> list[str]:
    """Parameter names an expression refers to, in order of first use."""
    tree = _parse(expr)
    func_nodes = {id(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}
    out: list[str] = []
    nodes = sorted((n for n in ast.walk(tree) if isinstance(n, ast.Name)), key=lambda n: n.col_offset)
    for n in nodes:
        if id(n) not in func_nodes and n.id not in out:
            out.append(n.id)
    return out


def evaluate(expr: str, values: Mapping[str, Any]) -> float:
    tree = _parse(expr)

    def ev(node):
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            if node.id not in values:
                raise DatumError(f"no value for {node.id!r}")
            return values[node.id]
        if isinstance(node, ast.BinOp):
            return _BIN[type(node.op)](ev(node.left), ev(node.right))
        if isinstance(node, ast.UnaryOp):
            return _UN[type(node.op)](ev(node.operand))
        if isinstance(node, ast.Call):
            return _FUNCS[node.func.id](*[ev(a) for a in node.args])
        raise DatumError(f"cannot evaluate {type(node).__name__}")  # pragma: no cover

    try:
        out = float(ev(tree))
    except (TypeError, ValueError, ZeroDivisionError, OverflowError, MemoryError) as e:
        raise DatumError(f"cannot evaluate {expr!r}: {e}") from None
    if not math.isfinite(out):
        raise DatumError(f"cannot evaluate {expr!r}: non-finite result {out!r}")
    return out
