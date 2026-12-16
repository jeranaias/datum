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
import tempfile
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
    env_root = os.environ.get("DATUM_ROOT")
    if env_root:
        p = Path(env_root)
        if not p.is_dir():
            raise ValueError(f"datum: DATUM_ROOT does not exist or is not a directory: {p}")
        return p.resolve()
    from .store import DatumError, find_root
    try:
        return find_root().resolve()
    except DatumError:
        return None


def _resolve_in_root(root: Path, rel: str | os.PathLike, *, kind: str) -> tuple[str, Path]:
    rel_path = Path(rel)
    if rel_path.is_absolute():
        raise ValueError(f"datum.record: {kind} path must be relative to project root: {rel}")
    resolved = (root / rel_path).resolve()
    try:
        norm_rel = resolved.relative_to(root.resolve()).as_posix()
    except ValueError:
        raise ValueError(f"datum.record: {kind} path escapes project root: {rel}") from None
    return norm_rel, resolved


def inputs(analysis: str | None = None) -> dict[str, Any]:
    """Return ``{parameter_id: value}`` for the analysis's consumed parameters (all if explicit None)."""
    _ctx.clear()
    f = os.environ.get("DATUM_INPUTS_FILE")
    if f and Path(f).exists() and (analysis is None or analysis == os.environ.get("DATUM_ANALYSIS")):
        data = json.loads(Path(f).read_text(encoding="utf-8"))
        file_hashes = dict(data.get("files", {}))
        variant = data.get("variant")
        if variant is None:
            from .store import DatumError, Store as _S
            try:
                variant = _S(Path(data.get("root") or ".")).load_project().active_variant
            except (DatumError, OSError):
                variant = None
        _ctx.update(analysis=data.get("analysis"), issue=data.get("issue"), inputs=dict(data.get("inputs", {})),
                    files=list(file_hashes), file_hashes=file_hashes, root=data.get("root"), variant=variant)
        return dict(_ctx["inputs"])
    from .store import Store, find_root  # project lookup needs the full package
    root = _root() or find_root()
    st = Store(root)
    project = st.load_project()
    params = st.load_parameters()
    analyses = st.load_analyses()
    analysis = analysis or os.environ.get("DATUM_ANALYSIS")
    a = None
    if analysis is not None:
        a = analyses.get(analysis)
        if a is None:
            raise ValueError(f"datum.inputs: unknown analysis {analysis!r}")
        missing = [pid for pid in a.consumes if pid not in params]
        if missing:
            raise ValueError(
                f"datum.inputs: parameter(s) consumed by {analysis!r} not in register: {', '.join(missing)}"
            )
    ids = a.consumes if a is not None else list(params)
    vals = {pid: params[pid].current(project.active_variant) for pid in ids}
    _ctx.update(analysis=analysis, issue=project.working_issue, inputs=dict(vals),
                files=list(a.files) if a is not None else [], root=str(root),
                variant=project.active_variant)
    return dict(vals)


def record(outputs: Mapping[str, Any], inputs: Mapping[str, Any] | None = None, analysis: str | None = None,
           files: Mapping[str, str] | Iterable[str] | None = None, artefacts: Iterable[str] | None = None,
           issue: str | None = None, notes: str = "", path: str | os.PathLike | None = None) -> Path:
    """Write the ``datum.run.json`` stanza and return its path.

    ``inputs`` defaults to the values returned by the last :func:`inputs` call; ``files`` defaults to the
    exact hashes from the runner snapshot when present, or the analysis's declared input files hashed now.
    """
    analysis = analysis or _ctx.get("analysis") or os.environ.get("DATUM_ANALYSIS")
    if not analysis:
        raise ValueError("datum.record: no analysis name (call datum.inputs() first or pass analysis=)")
    used = dict(_ctx.get("inputs", {}) if inputs is None else inputs)
    if "files" in used:
        raise ValueError("datum.record: parameter id 'files' collides with legacy inputs.files namespace")
    raw_root = _ctx.get("root")
    root = (Path(raw_root).resolve() if raw_root else (_root() or Path(".")).resolve())
    if files is None and _ctx.get("file_hashes") is not None and analysis == _ctx.get("analysis"):
        hashes = dict(_ctx["file_hashes"])
    else:
        if files is None:
            files = _ctx.get("files", [])
        if isinstance(files, Mapping):
            hashes = {str(k).replace("\\", "/"): str(v) for k, v in files.items()}
        else:
            hashes = {}
            for rel in files:
                norm_rel, p = _resolve_in_root(root, rel, kind="input file")
                if not p.is_file():
                    raise FileNotFoundError(f"datum.record: declared input file not found: {rel}")
                hashes[norm_rel] = _sha(p)
    arts = {}
    for rel in artefacts or []:
        norm_rel, p = _resolve_in_root(root, rel, kind="artefact file")
        if not p.is_file():
            raise FileNotFoundError(f"datum.record: declared artefact file not found: {rel}")
        arts[norm_rel] = _sha(p)
    stanza = {
        "analysis": analysis,
        "issue": issue or _ctx.get("issue") or os.environ.get("DATUM_ISSUE"),
        "variant": _ctx.get("variant"),
        "inputs": {**used, "files": hashes},
        "files": dict(hashes),
        "outputs": dict(outputs),
    }
    if arts:
        stanza["artefacts"] = arts
    if notes:
        stanza["notes"] = notes
    env_run = os.environ.get("DATUM_RUN_FILE")
    if path is not None:
        out = Path(path)
    elif env_run:
        out = Path(env_run).resolve()
        try:
            out.relative_to(root)
        except ValueError:
            raise ValueError(f"datum.record: DATUM_RUN_FILE escapes project root: {env_run}") from None
    else:
        out = Path(RUN_FILE)
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(stanza, indent=2) + "\n"
    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=out.parent, prefix=f".{out.name}.", suffix=".tmp", delete=False
        ) as tf:
            tmp_path = tf.name
            tf.write(payload)
        os.replace(tmp_path, out)
        tmp_path = None
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.unlink(tmp_path)
    return out
