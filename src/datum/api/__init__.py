"""Web API (FastAPI) over the Datum service layer. Needs the `web` extra: pip install "datum[web]"."""
from __future__ import annotations

import importlib
from typing import Any

__all__ = ["create_app", "views", "work"]

_SUBMODULES = frozenset({"views", "work", "app"})


def __getattr__(name: str) -> Any:  # import FastAPI only when the app is wanted, so views stay importable without it
    if name == "create_app":
        try:
            from .app import create_app
        except ImportError as err:
            raise ImportError(
                'datum[web] is required for create_app; install with `pip install "datum[web]"`'
            ) from err
        return create_app
    if name in _SUBMODULES:
        return importlib.import_module(f".{name}", __name__)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
