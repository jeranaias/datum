"""The optional Python helper for analysis scripts.

::

    import datum
    x = datum.inputs()                    # current values of what this analysis consumes
    ...
    datum.record({"stall_speed_ms": vs})  # writes datum.run.json with the inputs actually used

Under ``datum run`` the runner passes the analysis name, the input snapshot and the run-file path in
environment variables, so scripts need no arguments. Outside the runner the helper finds the nearest
``.datum/`` project and reads the register directly (pass ``analysis=`` to pick the consumed set).
This module only needs the standard library when run under ``datum run``.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any, Iterable, Mapping

RUN_FILE = "datum.run.json"
_ctx: dict[str, Any] = {}


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


def _root() -> Path | None:
    if os.environ.get("DATUM_ROOT"):
        return Path(os.environ["DATUM_ROOT"])
    try:
        from .store import find_root
        return find_root()
    except Exception:
        return None


def inputs(analysis: str | None = None) -> dict[str, Any]:
    """Return ``{parameter_id: value}`` for the analysis's consumed parameters (all if unknown)."""
    _ctx.clear()
    f = os.environ.get("DATUM_INPUTS_FILE")
    if f and Path(f).exists() and (analysis is None or analysis == os.environ.get("DATUM_ANALYSIS")):
        data = json.loads(Path(f).read_text(encoding="utf-8"))
        _ctx.update(analysis=data.get("analysis"), issue=data.get("issue"), inputs=dict(data.get("inputs", {})),
                    files=list(data.get("files", {})), root=data.get("root"))
        try:
            from .store import Store as _S
            _ctx["variant"] = _S(Path(data.get("root") or ".")).load_project().active_variant
        except Exception:
            _ctx["variant"] = None
        return dict(_ctx["inputs"])
    from .store import Store, find_root  # project lookup needs the full package
    root = find_root()
    st = Store(root)
    project = st.load_project()
    params = st.load_parameters()
    analysis = analysis or os.environ.get("DATUM_ANALYSIS")
    a = st.load_analyses().get(analysis) if analysis else None
    ids = a.consumes if a else list(params)
    vals = {pid: params[pid].current(project.active_variant) for pid in ids if pid in params}
    _ctx.update(analysis=analysis, issue=project.working_issue, inputs=dict(vals),
                files=list(a.files) if a else [], root=str(root),
                variant=project.active_variant)
    return dict(vals)


def record(outputs: Mapping[str, Any], inputs: Mapping[str, Any] | None = None, analysis: str | None = None,
           files: Mapping[str, str] | Iterable[str] | None = None, artefacts: Iterable[str] | None = None,
           issue: str | None = None, notes: str = "", path: str | os.PathLike | None = None) -> Path:
    """Write the ``datum.run.json`` stanza and return its path.

    ``inputs`` defaults to the values returned by the last :func:`inputs` call; ``files`` defaults to the
    analysis's declared input files, hashed now. Paths are project-relative.
    """
    analysis = analysis or _ctx.get("analysis") or os.environ.get("DATUM_ANALYSIS")
    if not analysis:
        raise ValueError("datum.record: no analysis name (call datum.inputs() first or pass analysis=)")
    used = dict(_ctx.get("inputs", {}) if inputs is None else inputs)
    root = Path(_ctx.get("root") or _root() or ".")
    if files is None:
        files = _ctx.get("files", [])
    if isinstance(files, Mapping):
        hashes = dict(files)
    else:
        hashes = {}
        for rel in files:
            p = root / rel
            if not p.is_file():
                raise FileNotFoundError(f"datum.record: declared input file not found: {rel}")
            hashes[str(rel).replace("\\", "/")] = _sha(p)
    arts = {}
    for rel in artefacts or []:
        p = root / rel
        if not p.is_file():
            raise FileNotFoundError(f"datum.record: declared artefact file not found: {rel}")
        arts[str(rel).replace("\\", "/")] = _sha(p)
    stanza = {
        "analysis": analysis,
        "issue": issue or _ctx.get("issue") or os.environ.get("DATUM_ISSUE"),
        "variant": _ctx.get("variant"),
        "inputs": {**used, "files": hashes},
        "outputs": dict(outputs),
    }
    if arts:
        stanza["artefacts"] = arts
    if notes:
        stanza["notes"] = notes
    out = Path(path or os.environ.get("DATUM_RUN_FILE") or RUN_FILE)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(stanza, indent=2) + "\n", encoding="utf-8")
    return out
