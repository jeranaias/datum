"""Shared types for rich verification importers that return outputs, hashed files, and structured failures."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ImportedPayload:
    outputs: dict[str, Any]
    inputs: dict[str, Any] = field(default_factory=dict)
    files: dict[str, str] = field(default_factory=dict)  # rel_path -> sha256
    artefacts: dict[str, str] = field(default_factory=dict)
    failures: list[dict[str, Any]] = field(default_factory=list)
    notes: str = ""
