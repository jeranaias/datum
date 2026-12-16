"""Verification importer for drawing QA JSON reports and independent Markdown drawing reviews.

Supports:
* Automated drawing QA JSON (``records[]`` with ``pn``, ``family``, ``state``, ``r3_c``, ``r3_m``, ``r3_mn``, ``r3_notes``
  plus top-level issue lists).
* Independent Markdown checker tables (8-column sheet table with verdict ``ACCEPT`` / ``ACCEPT WITH COMMENTS`` / ``REJECT``
  and ``C / M / m`` counts).
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ..store import DatumError, sha256_file
from .base import ImportedPayload

_MD_ROW_RE = re.compile(
    r"^\|\s*\d+\s*\|"
    r"\s*`?([^|`]+)`?[^|]*\|"
    r"\s*`?([^|`]+)`?\s*\|"
    r"\s*`?([^|`]+)`?\s*\|"
    r"\s*([^|]+)\|"
    r"\s*\*{0,2}(ACCEPT WITH COMMENTS|ACCEPT|REJECT)\*{0,2}\s*\|"
    r"\s*(\d+)\s*/\s*(\d+)\s*/\s*(\d+)\s*\|"
    r"\s*(.+?)\s*\|$"
)

_TOP_ISSUE_KEYS = (
    "balloon_issues",
    "boilerplate_issues",
    "collision_issues",
    "overflow_flags",
    "readability_flags",
    "banned_hits",
    "font_floor_issues",
    "gdt_issues",
    "watermark_issues",
    "revblock_issues",
    "signoff_issues",
    "meta_issues",
)


def _as_bool(v: Any, default: bool = True) -> bool:
    if v is None:
        return default
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() not in ("false", "0", "no", "off", "")


def _as_set(v: Any, default: list[str]) -> set[str]:
    if v is None:
        return {x.lower() for x in default}
    if isinstance(v, str):
        return {x.strip().lower() for x in v.split(",") if x.strip()}
    return {str(x).strip().lower() for x in v if str(x).strip()}


def _int(v: Any, default: int = 0, *, field: str = "value", path: str | Path = "") -> int:
    if v is None or v == "":
        return default
    if isinstance(v, bool):
        raise DatumError(f"{path}: {field} invalid int: {v!r}")
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        if not v.is_integer():
            raise DatumError(f"{path}: {field} invalid non-integer value: {v!r}")
        return int(v)
    try:
        return int(str(v).strip())
    except (TypeError, ValueError) as exc:
        raise DatumError(f"{path}: {field} invalid int: {v!r}") from exc


def _read_text_safe(path: Path) -> str:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise DatumError(f"drawing_review: unreadable {path}: {exc}") from exc
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("utf-8", errors="replace")


def _build_issue_index(data: dict[str, Any]) -> list[tuple[str, Any]]:
    indexed: list[tuple[str, Any]] = []
    for key in _TOP_ISSUE_KEYS:
        val = data.get(key)
        if not val:
            continue
        if isinstance(val, list):
            serialized = [json.dumps(entry) if isinstance(entry, dict) else str(entry) for entry in val]
            indexed.append((key, serialized))
        elif isinstance(val, dict):
            indexed.append((key, {str(k): str(v) for k, v in val.items()}))
    return indexed


def _find_top_level_reason_indexed(indexed: list[tuple[str, Any]], pn: str) -> str:
    hits: list[str] = []
    for key, entries in indexed:
        if isinstance(entries, list):
            for txt in entries:
                if pn in txt:
                    hits.append(f"{key}: {txt[:90]}")
                    break
        elif isinstance(entries, dict) and pn in entries:
            hits.append(f"{key}: {entries[pn][:90]}")
    return "; ".join(hits)


def _find_top_level_reason(data: dict[str, Any], pn: str) -> str:
    return _find_top_level_reason_indexed(_build_issue_index(data), pn)


def _parse_json_qa(path: Path, options: dict[str, Any], *, text: str | None = None) -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    raw_txt = text if text is not None else _read_text_safe(path)
    try:
        data = json.loads(raw_txt)
    except ValueError as e:
        raise DatumError(f"{path}: invalid JSON ({e})") from None
    if not isinstance(data, dict) or not isinstance(data.get("records"), list):
        raise DatumError(f"{path}: expected JSON object with a 'records' list")
    records = data["records"]

    exclude_states = {s.upper() for s in _as_set(options.get("exclude_states"), ["HELD", "VOID", "DELETED"])}
    max_failures = max(0, _int(options.get("max_failures", 25), 25, field="max_failures", path=path))
    issued = []
    held = []
    for rec in records:
        if not isinstance(rec, dict):
            continue
        state = str(rec.get("state") or "ISSUED").strip().upper()
        if state in exclude_states:
            held.append(rec)
        else:
            issued.append(rec)

    crit_sum = sum(_int(r.get("r3_c"), 0, field="r3_c", path=path) for r in issued)
    maj_sum = sum(_int(r.get("r3_m"), 0, field="r3_m", path=path) for r in issued)
    min_sum = sum(_int(r.get("r3_mn"), 0, field="r3_mn", path=path) for r in issued)
    total_pages = _int(
        data.get("total_pdf_pages") if data.get("total_pdf_pages") is not None else sum(_int(r.get("pages"), 1, field="pages", path=path) for r in records),
        0,
        field="total_pdf_pages",
        path=path,
    )

    crit_rows = [r for r in issued if _int(r.get("r3_c"), 0, field="r3_c", path=path) > 0]
    maj_rows = [r for r in issued if _int(r.get("r3_m"), 0, field="r3_m", path=path) > 0]
    crit_rows.sort(key=lambda r: (-_int(r.get("r3_c"), 0, field="r3_c", path=path), -_int(r.get("r3_m"), 0, field="r3_m", path=path), str(r.get("pn") or "")))
    maj_rows.sort(key=lambda r: (-_int(r.get("r3_m"), 0, field="r3_m", path=path), str(r.get("pn") or "")))

    issue_index = _build_issue_index(data)
    failures: list[dict[str, Any]] = []
    for r in (crit_rows[:max_failures] if max_failures > 0 else []):
        pn = str(r.get("pn") or "unknown")
        fam = str(r.get("family") or r.get("folder") or "")
        c_cnt = _int(r.get("r3_c"), 0, field="r3_c", path=path)
        note = str(r.get("r3_notes") or "").strip()
        if not note or note.upper().startswith("PASS"):
            extra = _find_top_level_reason_indexed(issue_index, pn)
            note = extra or f"{c_cnt} critical automated QA defect(s)"
        label = f"{pn} ({fam}): {note[:100]}" if fam else f"{pn}: {note[:100]}"
        failures.append({
            "label": label,
            "value": c_cnt,
            "expected": 0,
            "error": f"{c_cnt} critical",
            "unit": "",
            "value_label": "found",
            "expected_label": "limit",
            "output": "dwg_qa_issued_critical",
        })
    for r in (maj_rows[:max_failures] if max_failures > 0 else []):
        pn = str(r.get("pn") or "unknown")
        fam = str(r.get("family") or r.get("folder") or "")
        m_cnt = _int(r.get("r3_m"), 0, field="r3_m", path=path)
        note = str(r.get("r3_notes") or "").strip()
        if not note or note.upper().startswith("PASS"):
            extra = _find_top_level_reason_indexed(issue_index, pn)
            note = extra or f"{m_cnt} major defect(s) (note field reported PASS)"
        label = f"{pn} ({fam}): {note[:100]}" if fam else f"{pn}: {note[:100]}"
        failures.append({
            "label": label,
            "value": m_cnt,
            "expected": 0,
            "error": f"{m_cnt} major",
            "unit": "",
            "value_label": "found",
            "expected_label": "limit",
            "output": "dwg_qa_issued_major",
        })

    outputs = {
        "dwg_qa_issued_critical": crit_sum,
        "dwg_qa_issued_major": maj_sum,
        "dwg_qa_issued_minor": min_sum,
        "dwg_qa_issued_count": len(issued),
        "dwg_qa_held_count": len(held),
        "dwg_qa_total_pages": total_pages,
    }
    notes = f"drawing QA JSON: {len(issued)} issued ({len(held)} held), {crit_sum} critical, {maj_sum} major"
    return outputs, failures, notes


def _parse_markdown_review(path: Path, options: dict[str, Any], *, text: str | None = None) -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    raw_txt = text if text is not None else _read_text_safe(path)
    exclude_families = _as_set(options.get("exclude_families"), ["pending_a31", "pending", "held"])
    issued_only = _as_bool(options.get("issued_only", True), True)
    max_failures = max(0, _int(options.get("max_failures", 25), 25, field="max_failures", path=path))

    rows: list[dict[str, Any]] = []
    for line in raw_txt.splitlines():
        m = _MD_ROW_RE.match(line.strip())
        if not m:
            continue
        sheet, family, rev, _size, verdict, c_s, maj_s, min_s, notes = m.groups()
        rows.append({
            "sheet": sheet.strip(),
            "family": family.strip(),
            "rev": rev.strip(),
            "verdict": verdict.strip().upper(),
            "c": int(c_s),
            "m": int(maj_s),
            "mn": int(min_s),
            "notes": notes.strip(),
        })
    if not rows:
        raise DatumError(f"{path}: no 8-column per-sheet review table rows found")

    def _is_issued(row: dict[str, Any]) -> bool:
        if row["family"].lower() in exclude_families:
            return False
        if issued_only and any(tok in row["rev"].upper() for tok in ("DRAFT", "HELD", "PENDING")):
            return False
        return True

    issued = [r for r in rows if _is_issued(r)]
    issued_crit = sum(r["c"] for r in issued)
    issued_maj = sum(r["m"] for r in issued)
    issued_min = sum(r["mn"] for r in issued)
    issued_rej = sum(1 for r in issued if r["verdict"] == "REJECT")

    bad = [r for r in issued if r["c"] > 0]
    bad.sort(key=lambda r: (-r["c"], -r["m"], r["sheet"]))
    failures: list[dict[str, Any]] = []
    for r in (bad[:max_failures] if max_failures > 0 else []):
        clause = r["notes"].split("(2)")[0].strip()[:110]
        failures.append({
            "label": f"{r['sheet']} ({r['c']}C/{r['m']}M): {clause}",
            "value": r["c"],
            "expected": 0,
            "error": f"{r['c']} critical",
            "unit": "",
            "value_label": "found",
            "expected_label": "limit",
            "output": "dwg_rev_issued_critical",
        })

    outputs = {
        "dwg_rev_issued_critical": issued_crit,
        "dwg_rev_issued_major": issued_maj,
        "dwg_rev_issued_minor": issued_min,
        "dwg_rev_issued_rejected": issued_rej,
        "dwg_rev_issued_sheets": len(issued),
        "dwg_rev_total_critical": sum(r["c"] for r in rows),
        "dwg_rev_total_major": sum(r["m"] for r in rows),
        "dwg_rev_total_minor": sum(r["mn"] for r in rows),
        "dwg_rev_total_sheets": len(rows),
    }
    extra_note = f" (showing top {max_failures} of {len(bad)} sheets with critical defects)" if len(bad) > max_failures else ""
    notes = f"drawing review MD: {len(issued)}/{len(rows)} issued sheets, {issued_rej} REJECT, {issued_crit} critical{extra_note}"
    return outputs, failures, notes


def _parse_path(path: Path, options: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    if not path.is_file():
        raise DatumError(f"drawing_review source file not found: {path}")
    text = _read_text_safe(path)
    head = text.lstrip()[:1]
    fmt = str(options.get("format") or "").strip().lower()
    if fmt == "json":
        if head != "{":
            raise DatumError(f"drawing_review ({path}): explicit format='json' mismatch (content does not start with '{{')")
        return _parse_json_qa(path, options, text=text)
    if fmt in ("md", "markdown"):
        if head == "{":
            raise DatumError(f"drawing_review ({path}): explicit format={fmt!r} mismatch (content looks like JSON)")
        return _parse_markdown_review(path, options, text=text)
    if fmt:
        raise DatumError(f"drawing_review: unsupported format {fmt!r}")
    if path.suffix.lower() == ".json":
        return _parse_json_qa(path, options, text=text)
    if path.suffix.lower() in (".md", ".markdown", ".txt"):
        return _parse_markdown_review(path, options, text=text)
    return _parse_json_qa(path, options, text=text) if head == "{" else _parse_markdown_review(path, options, text=text)


def _remap(metrics: dict[str, Any], failures: list[dict[str, Any]], mapping: dict[str, str]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if not mapping:
        return metrics, failures
    fmt_kind = "json_qa" if "dwg_qa_issued_critical" in metrics else "markdown_review"
    outputs: dict[str, Any] = {}
    sel_to_param: dict[str, str] = {}
    for pid, sel in mapping.items():
        if sel not in metrics:
            raise DatumError(
                f"drawing_review ({fmt_kind}) metric {sel!r} not available for {pid!r} "
                f"(have: {', '.join(sorted(metrics))})"
            )
        outputs[pid] = metrics[sel]
        sel_to_param[sel] = pid
    out_fails = []
    for f in failures:
        nf = dict(f)
        sel = nf.get("output")
        if sel in sel_to_param:
            nf["output"] = sel_to_param[sel]
        elif sel in metrics:
            # Unmapped selector: never leak a raw selector into failure attribution.
            nf["output"] = ""
        out_fails.append(nf)
    return outputs, out_fails


def import_data(store, source: str | list[str], mapping: dict[str, str], options: dict[str, Any], analysis=None) -> ImportedPayload:
    src = source[0] if isinstance(source, list) else source
    if not Path(str(src)).is_absolute() and ".." in Path(str(src).replace("\\", "/")).parts:
        raise DatumError(f"drawing_review: relative path contains '..' traversal: {src!r}")
    p = store.path(src) if store is not None else Path(src)
    metrics, failures, notes = _parse_path(p, options)
    outputs, failures = _remap(metrics, failures, mapping)
    rel = store.rel(p) if store is not None else str(p).replace("\\", "/")
    return ImportedPayload(outputs=outputs, files={rel: sha256_file(p)}, failures=failures, notes=notes)


def read(path: str | Path, selector: str, **options: Any) -> Any:
    metrics, _, _ = _parse_path(Path(path), options)
    if selector not in metrics:
        raise DatumError(f"drawing_review metric {selector!r} not found (have: {', '.join(sorted(metrics))})")
    return metrics[selector]
