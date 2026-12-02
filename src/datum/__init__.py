"""Datum: keep a hardware design honest while it changes.

The package import is deliberately light so analysis scripts can ``import datum`` and call
:func:`inputs` and :func:`record`. The service layer lives in :mod:`datum.service`.
"""
from .helper import inputs, record

__version__ = "0.1.0"
__all__ = ["inputs", "record", "__version__"]
