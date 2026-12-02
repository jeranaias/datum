"""Web API (FastAPI) over the Datum service layer. Needs the `web` extra: pip install "datum[web]"."""
from .app import create_app

__all__ = ["create_app"]
