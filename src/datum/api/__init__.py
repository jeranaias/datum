"""Web API (FastAPI) over the Datum service layer. Needs the `web` extra: pip install "datum[web]"."""
__all__ = ["create_app"]


def __getattr__(name: str):  # import FastAPI only when the app is wanted, so views stay importable without it
    if name == "create_app":
        from .app import create_app
        return create_app
    raise AttributeError(name)
