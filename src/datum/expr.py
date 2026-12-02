"""A tiny, safe arithmetic expression evaluator for requirement expressions.

Allowed: numbers, parameter names, ``+ - * / ** %``, unary minus, parentheses and the
functions ``abs min max sqrt``. Nothing else (no attribute access, no calls to arbitrary names).
"""
from __future__ import annotations

import ast
import math
import operator
from typing import Any, Mapping

from .store import DatumError

_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.Mod: operator.mod}
_UN = {ast.USub: operator.neg, ast.UAdd: operator.pos}
_FUNCS = {"abs": abs, "min": min, "max": max, "sqrt": math.sqrt}


def _parse(expr: str) -> ast.Expression:
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as e:
        raise DatumError(f"bad expression {expr!r}: {e.msg}") from None
    for node in ast.walk(tree):
        ok = isinstance(node, (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Constant, ast.Name, ast.Call, ast.Load,
                               *_BIN, *_UN))
        if isinstance(node, ast.Constant) and not isinstance(node.value, (int, float)):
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
        return float(ev(tree))
    except (TypeError, ValueError, ZeroDivisionError, OverflowError) as e:
        raise DatumError(f"cannot evaluate {expr!r}: {e}") from None
