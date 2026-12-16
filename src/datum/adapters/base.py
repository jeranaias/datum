"""Shared immutable types for rich verification importers that return outputs, hashed files, and structured failures."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any

MAX_NOTES_LEN = 4096


def _freeze_mapping(raw: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if isinstance(raw, MappingProxyType):
        return raw
    return MappingProxyType(dict(raw or {}))


def _validate_provenance_map(raw: Mapping[str, str] | None, *, field_name: str) -> Mapping[str, str]:
    clean: dict[str, str] = {}
    for k, v in dict(raw or {}).items():
        key = str(k).replace("\\", "/").strip()
        if not key:
            raise ValueError(f"{field_name} contains an empty path key")
        if ".." in Path(key).parts:
            raise ValueError(f"{field_name} path key contains '..' traversal: {key!r}")
        digest = str(v or "").strip()
        if not digest:
            raise ValueError(f"{field_name}[{key!r}] is missing digest")
        clean[key] = digest
    return MappingProxyType(clean)


def _normalize_failures(raw: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for entry in raw or []:
        if not isinstance(entry, Mapping):
            raise TypeError(f"failure entry must be a mapping, got {type(entry).__name__}")
        item = dict(entry)
        item.setdefault("label", str(item.get("reason") or item.get("error") or item.get("code") or "failure"))
        item.setdefault("error", str(item.get("reason") or item.get("label") or ""))
        out.append(item)
    return out


@dataclass(frozen=True)
class ImportedPayload:
    outputs: Mapping[str, Any]
    inputs: Mapping[str, Any] = field(default_factory=dict)
    files: Mapping[str, str] = field(default_factory=dict)  # rel_path -> sha256
    artefacts: Mapping[str, str] = field(default_factory=dict)
    failures: list[dict[str, Any]] = field(default_factory=list)
    notes: str = ""
    units: Mapping[str, str] = field(default_factory=dict)
    frames: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "outputs", _freeze_mapping(self.outputs))
        object.__setattr__(self, "inputs", _freeze_mapping(self.inputs))
        object.__setattr__(self, "files", _validate_provenance_map(self.files, field_name="files"))
        object.__setattr__(self, "artefacts", _validate_provenance_map(self.artefacts, field_name="artefacts"))
        object.__setattr__(self, "failures", _normalize_failures(self.failures))
        object.__setattr__(self, "units", _freeze_mapping(self.units))
        object.__setattr__(self, "frames", _freeze_mapping(self.frames))
        note_str = str(self.notes or "")
        if len(note_str) > MAX_NOTES_LEN:
            note_str = note_str[: MAX_NOTES_LEN - 3] + "..."
        object.__setattr__(self, "notes", note_str)
