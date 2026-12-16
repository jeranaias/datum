"""Verification importer for flight/physics model check JSON reports.

Supports four JSON report layouts (auto-detected by top-level keys or ``options["format"]``):

* ``physics_check_v1`` — structured check suite (``{"checks": [...], "metrics": {...}, "n_fail": int}``)
* ``openloop_verify`` — ground-effect + inertia verification sweeps (``{"ground_effect": [...], "inertia": {...}}``)
* ``model_check`` — derivative comparison table (``{"items": [...], "n_fail": int, "passed": bool}``)
* ``doublet`` — closed-loop damping evaluation (either nested ``yaw_damper.doublet.gains`` or ``damper_on``/``damper_off``)
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from ..store import DatumError, sha256_file
from .base import ImportedPayload


def _num_field(mapping: Any, key: str, ctx: str) -> float:
    if not isinstance(mapping, dict) or key not in mapping or mapping[key] is None:
        raise DatumError(f"{ctx}: missing required numeric field {key!r}")
    val = mapping[key]
    if isinstance(val, bool):
        raise DatumError(f"{ctx}: field {key!r} must be numeric, got bool")
    try:
        num = float(val)
    except (TypeError, ValueError) as exc:
        raise DatumError(f"{ctx}: invalid numeric field {key!r}={val!r}") from exc
    if not math.isfinite(num):
        raise DatumError(f"{ctx}: non-finite field {key!r}={val!r}")
    return num


def _float_opt(options: dict[str, Any], key: str, default: float | None = None) -> float | None:
    v = options.get(key)
    if v is None or v == "":
        return default
    return float(v)


def _int_opt(options: dict[str, Any], key: str, default: int) -> int:
    v = options.get(key)
    if v is None or v == "":
        return default
    return int(v)


def _detect_format(data: dict[str, Any], options: dict[str, Any]) -> str:
    explicit = str(options.get("format") or "").strip().lower()
    if explicit:
        return explicit
    if "checks" in data and isinstance(data["checks"], list):
        return "physics_check_v1"
    if "ground_effect" in data and "inertia" in data:
        return "openloop_verify"
    if "items" in data and "n_fail" in data:
        return "model_check"
    if "damper_on" in data or "yaw_damper" in data or "frozen_flat_final" in data or "gains" in data:
        return "doublet"
    raise DatumError("cannot detect model_physics JSON format; pass option format=physics_check_v1|openloop_verify|model_check|doublet")


def _parse_physics_check_v1(data: dict[str, Any], options: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    checks = data.get("checks") or []
    metrics = dict(data.get("metrics") or {})
    ixz_fail = 0
    ge_fail = 0
    total_fail = 0
    failures: list[dict[str, Any]] = []
    for chk in checks:
        passed = bool(chk.get("passed", False))
        if passed:
            continue
        total_fail += 1
        group = str(chk.get("group") or "").strip().lower()
        if group == "inertia_sign":
            ixz_fail += 1
            out_key = "sim_ixz_sign_failures"
        elif group == "ground_effect":
            ge_fail += 1
            out_key = "sim_ge_hb_failures"
        else:
            out_key = "sim_physics_failures"
        failures.append({
            "label": str(chk.get("label") or chk.get("id") or "Physics check"),
            "value": chk.get("measured"),
            "expected": chk.get("expected"),
            "error": str(chk.get("error") or chk.get("detail") or "outside tolerance"),
            "unit": str(chk.get("unit") or ""),
            "value_label": "model",
            "expected_label": "expected",
            "output": out_key,
        })
    reported_fail = int(data["n_fail"]) if isinstance(data.get("n_fail"), int) else total_fail
    # REM-DAT-0054: a reported n_fail must never lower the computed failure count,
    # otherwise a red run can publish a green (zero-failure) metric while
    # failures[] is non-empty.  Take the conservative maximum.
    n_fail = max(reported_fail, total_fail, len(failures))
    outputs: dict[str, Any] = {
        **metrics,
        "sim_ixz_sign_failures": ixz_fail,
        "sim_ge_hb_failures": ge_fail,
        "sim_physics_failures": n_fail,
    }
    notes = f"physics_check_v1: {len(checks) - total_fail}/{len(checks)} checks passed"
    return outputs, failures, notes


def _parse_openloop_verify(data: dict[str, Any], options: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    inertia_map = data.get("inertia") or {}
    if not isinstance(inertia_map, dict) or not inertia_map:
        raise DatumError("openloop_verify JSON has no 'inertia' section")
    tag = str(options.get("tag") or ("fixed" if "fixed" in inertia_map else next(iter(inertia_map))))
    if tag not in inertia_map:
        raise DatumError(f"openloop_verify has no inertia tag {tag!r} (available: {', '.join(inertia_map)})")
    in_tag = inertia_map[tag]
    ixz_tol = _float_opt(options, "ixz_tol", 0.01)
    if ixz_tol is None:
        raise DatumError("ixz_tol must not be None")
    cad_dry = _float_opt(options, "cad_ixz_dry")
    cad_full = _float_opt(options, "cad_ixz_full")
    kge_1b_max = _float_opt(options, "kge_1b_max", 1.005)
    if kge_1b_max is None:
        raise DatumError("kge_1b_max must not be None")
    phi_td_min = _float_opt(options, "phi_td_min", 0.80)
    if phi_td_min is None:
        raise DatumError("phi_td_min must not be None")

    # Locate full & dry inertia records (flexible key naming)
    full_rec = in_tag.get("full") or next((v for k, v in in_tag.items() if k.endswith("_full") and "lin" not in k), None)
    dry_rec = in_tag.get("dry") or next((v for k, v in in_tag.items() if k.endswith("_dry") and "lin" not in k), None)
    if full_rec is None and in_tag:
        full_rec = next(iter(in_tag.values()))
    ixz_full = float(full_rec["Ixz"]) if isinstance(full_rec, dict) and "Ixz" in full_rec else None
    ixz_dry = float(dry_rec["Ixz"]) if isinstance(dry_rec, dict) and "Ixz" in dry_rec else None

    failures: list[dict[str, Any]] = []
    ixz_fails = 0
    if cad_full is not None and ixz_full is not None:
        if (ixz_full * cad_full < 0) or abs(ixz_full - cad_full) > ixz_tol:
            ixz_fails += 1
            sign_note = "sign inverted" if (ixz_full * cad_full < 0) else f"delta {ixz_full - cad_full:+.4f}"
            failures.append({
                "label": f"Cross-product inertia Ixz (full, tag={tag})",
                "value": round(ixz_full, 5),
                "expected": round(cad_full, 5),
                "error": sign_note,
                "unit": "kg*m^2",
                "value_label": "model",
                "expected_label": "expected",
                "output": "sim_ixz_sign_failures",
            })
    if cad_dry is not None and ixz_dry is not None:
        if (ixz_dry * cad_dry < 0) or abs(ixz_dry - cad_dry) > ixz_tol:
            ixz_fails += 1
            sign_note = "sign inverted" if (ixz_dry * cad_dry < 0) else f"delta {ixz_dry - cad_dry:+.4f}"
            failures.append({
                "label": f"Cross-product inertia Ixz (dry, tag={tag})",
                "value": round(ixz_dry, 5),
                "expected": round(cad_dry, 5),
                "error": sign_note,
                "unit": "kg*m^2",
                "value_label": "model",
                "expected_label": "expected",
                "output": "sim_ixz_sign_failures",
            })
    if cad_full is not None and cad_dry is not None and ixz_full is not None and ixz_dry is not None:
        cad_shift = cad_full - cad_dry
        mod_shift = ixz_full - ixz_dry
        if abs(cad_shift) > 1e-6 and (cad_shift * mod_shift < 0):
            ixz_fails += 1
            failures.append({
                "label": f"Fuel-shift Ixz delta (full - dry, tag={tag})",
                "value": round(mod_shift, 5),
                "expected": round(cad_shift, 5),
                "error": "fuel shift moves Ixz in opposite direction",
                "unit": "kg*m^2",
                "value_label": "model",
                "expected_label": "expected",
                "output": "sim_ixz_sign_failures",
            })
    if cad_full is None and cad_dry is None:
        exp_sign = _float_opt(options, "expected_ixz_sign")
        if exp_sign is not None and ixz_full is not None and (ixz_full * exp_sign < 0):
            ixz_fails += 1
            failures.append({
                "label": f"Cross-product inertia Ixz sign (tag={tag})",
                "value": round(ixz_full, 5),
                "expected": exp_sign,
                "error": "sign inverted",
                "unit": "kg*m^2",
                "value_label": "model",
                "expected_label": "expected",
                "output": "sim_ixz_sign_failures",
            })

    # Ground-effect assertions
    raw_ge = data.get("ground_effect")
    ge_rows = [row for row in (raw_ge or []) if isinstance(row, dict) and tag in row] if isinstance(raw_ge, list) else []
    if raw_ge not in (None, []) and not ge_rows:
        raise DatumError(f"openloop_verify(tag={tag}): ground_effect present but contains no usable rows for tag {tag!r}")
    ge_fails = 0
    kge_1b: float | None = None
    phi_td: float | None = None
    if ge_rows:
        ctx = f"openloop_verify(tag={tag})"
        row_1b = min(ge_rows, key=lambda r: abs(_num_field(r, "h_over_b", ctx) - 1.0))
        if abs(_num_field(row_1b, "h_over_b", ctx) - 1.0) <= 0.25:
            kge_1b = _num_field(row_1b[tag], "kge", ctx)
            if kge_1b > kge_1b_max:
                ge_fails += 1
                failures.append({
                    "label": f"Ground-effect lift factor kge at h/b={row_1b.get('h_over_b'):g} ({row_1b.get('h_m')} m)",
                    "value": round(kge_1b, 5),
                    "expected": kge_1b_max,
                    "error": f"exceeds <= {kge_1b_max} (h/b double-divided?)",
                    "unit": "",
                    "value_label": "model",
                    "expected_label": "expected",
                    "output": "sim_ge_hb_failures",
                })
        row_td = min(ge_rows, key=lambda r: _num_field(r, "h_m", ctx))
        phi_td = _num_field(row_td[tag], "phi_ge", ctx)
        if phi_td < phi_td_min:
            ge_fails += 1
            failures.append({
                "label": f"Ground-effect induced-drag factor phi_ge at touchdown ({row_td.get('h_m')} m)",
                "value": round(phi_td, 5),
                "expected": phi_td_min,
                "error": f"below >= {phi_td_min}",
                "unit": "",
                "value_label": "model",
                "expected_label": "expected",
                "output": "sim_ge_hb_failures",
            })

    outputs: dict[str, Any] = {
        "sim_ixz_sign_failures": ixz_fails,
        "sim_ge_hb_failures": ge_fails,
        "sim_physics_failures": ixz_fails + ge_fails,
    }
    if ixz_full is not None:
        outputs["sim_ixz_full_kgm2"] = round(ixz_full, 5)
    if ixz_dry is not None:
        outputs["sim_ixz_dry_kgm2"] = round(ixz_dry, 5)
    if kge_1b is not None:
        outputs["sim_ge_kge_1b"] = round(kge_1b, 5)
    if phi_td is not None:
        outputs["sim_ge_phi_td"] = round(phi_td, 5)
    notes = f"openloop_verify (tag={tag}): {ixz_fails} inertia, {ge_fails} ground-effect failure(s)"
    return outputs, failures, notes


def _parse_model_check(data: dict[str, Any], options: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    items = data.get("items") or []
    failures: list[dict[str, Any]] = []
    n_fail = 0
    for it in items:
        if it.get("passed", True):
            continue
        n_fail += 1
        name = str(it.get("name") or "derivative")
        alpha = it.get("alpha_deg")
        label = f"{name} at {alpha:g} deg" if isinstance(alpha, (int, float)) else name
        err_pct = it.get("err_pct")
        err_str = f"{float(err_pct):+.1f} %" if isinstance(err_pct, (int, float)) and math.isfinite(err_pct) else str(err_pct or "out of tol")
        failures.append({
            "label": label,
            "value": it.get("measured"),
            "expected": it.get("cfd"),
            "error": err_str,
            "unit": str(it.get("unit") or ""),
            "value_label": "model",
            "expected_label": "CFD",
            "output": "sim_model_check_failures",
        })
    reported_fail = int(data["n_fail"]) if isinstance(data.get("n_fail"), int) else n_fail
    # REM-DAT-0054: never let a reported n_fail understate the failing items;
    # publish the conservative maximum of reported, computed and failures[].
    published_fail = max(reported_fail, n_fail, len(failures))
    outputs = {
        "sim_model_check_failures": published_fail,
        "sim_model_check_items": len(items),
    }
    notes = f"model_check: {len(items) - reported_fail}/{len(items)} derivatives within tolerance"
    return outputs, failures, notes


def _parse_doublet(data: dict[str, Any], options: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    zeta_min = _float_opt(options, "zeta_min", 0.19)
    if zeta_min is None:
        raise DatumError("zeta_min must not be None")
    zwn_min = _float_opt(options, "zwn_min", 0.35)
    if zwn_min is None:
        raise DatumError("zwn_min must not be None")
    min_good = _int_opt(options, "min_good", 1)

    zeta_off: float | None
    if "damper_on" in data:
        on = data["damper_on"] or {}
        off = data.get("damper_off") or {}
        zeta_on = _num_field(on, "zeta_mean", "doublet.damper_on")
        wn_on = _num_field(on, "wn_mean", "doublet.damper_on")
        zeta_off = _num_field(off, "zeta_mean", "doublet.damper_off") if isinstance(off, dict) and off.get("zeta_mean") is not None else None
        n_good = int(on.get("n_good", 0))
        passed_flag = bool(data.get("pass", True))
        zwn_on = zeta_on * wn_on
    else:
        node = data
        for key in ("frozen_flat_final", "yaw_damper", "doublet"):
            if isinstance(node, dict) and key in node:
                node = node[key]
        gains = node.get("gains") if isinstance(node, dict) else None
        if not isinstance(gains, dict) or not gains:
            raise DatumError("doublet JSON has neither 'damper_on' nor 'gains'")
        chosen = str(options.get("gain") or node.get("chosen") or next(iter(gains)))
        if chosen not in gains:
            raise DatumError(f"doublet gain {chosen!r} not in gains ({', '.join(gains)})")
        g = gains[chosen]
        ctx = f"doublet.gains[{chosen!r}]"
        zeta_on = _num_field(g, "zeta_on", ctx)
        wn_on = _num_field(g, "wn_on", ctx)
        zeta_off = _num_field(g, "zeta_off", ctx) if isinstance(g, dict) and g.get("zeta_off") is not None else None
        n_good = int(g.get("n_good_on", 0))
        passed_flag = bool(g.get("pass_", g.get("pass", True)))
        zwn_on = float(g["zwn_on"]) if isinstance(g, dict) and g.get("zwn_on") is not None else (zeta_on * wn_on)

    delta_zeta = (zeta_on - zeta_off) if zeta_off is not None else None
    failures: list[dict[str, Any]] = []
    if zeta_on < zeta_min:
        failures.append({
            "label": "Doublet damping ratio zeta_on",
            "value": round(zeta_on, 4),
            "expected": zeta_min,
            "error": f"below >= {zeta_min}",
            "unit": "",
            "value_label": "measured",
            "expected_label": "required",
            "output": "sim_doublet_zeta_on",
        })
    if zwn_on < zwn_min:
        failures.append({
            "label": "Doublet damping product zeta*wn",
            "value": round(zwn_on, 4),
            "expected": zwn_min,
            "error": f"below >= {zwn_min} rad/s",
            "unit": "rad/s",
            "value_label": "measured",
            "expected_label": "required",
            "output": "sim_doublet_zeta_wn",
        })
    if delta_zeta is None:
        failures.append({
            "label": "Damper-off baseline zeta_off missing",
            "value": None,
            "expected": "present",
            "error": "absent damper_off baseline — cannot verify damper improvement",
            "unit": "",
            "value_label": "measured",
            "expected_label": "required",
            "output": "sim_doublet_delta_zeta",
        })
    elif delta_zeta <= 0:
        failures.append({
            "label": "Damper effectiveness delta_zeta (on - off)",
            "value": round(delta_zeta, 4),
            "expected": "> 0",
            "error": "damper does not improve damping",
            "unit": "",
            "value_label": "measured",
            "expected_label": "required",
            "output": "sim_doublet_delta_zeta",
        })
    if n_good < min_good:
        failures.append({
            "label": "Valid doublet fits (n_good)",
            "value": n_good,
            "expected": min_good,
            "error": f"fewer than {min_good} valid fits",
            "unit": "",
            "value_label": "measured",
            "expected_label": "required",
            "output": "sim_doublet_failures",
        })
    if not passed_flag and not failures:
        failures.append({
            "label": "Doublet suite pass flag",
            "value": False,
            "expected": True,
            "error": "suite reported pass=false",
            "unit": "",
            "value_label": "measured",
            "expected_label": "required",
            "output": "sim_doublet_failures",
        })
    outputs: dict[str, Any] = {
        "sim_doublet_zeta_on": round(zeta_on, 4),
        "sim_doublet_wn_on": round(wn_on, 4),
        "sim_doublet_zeta_wn": round(zwn_on, 4),
        "sim_doublet_n_good": n_good,
        "sim_doublet_failures": len(failures),
    }
    if zeta_off is not None and delta_zeta is not None:
        outputs["sim_doublet_zeta_off"] = round(zeta_off, 4)
        outputs["sim_doublet_delta_zeta"] = round(delta_zeta, 4)
        notes = f"doublet: zeta_on={zeta_on:.3f}, zeta*wn={zwn_on:.3f} rad/s, delta_zeta={delta_zeta:+.3f}"
    else:
        notes = f"doublet: zeta_on={zeta_on:.3f}, zeta*wn={zwn_on:.3f} rad/s (damper_off baseline absent)"
    return outputs, failures, notes


def _parse_path(path: Path, options: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    if not path.is_file():
        raise DatumError(f"model_physics source file not found: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as e:
        raise DatumError(f"{path}: invalid JSON ({e})") from None
    if not isinstance(data, dict):
        raise DatumError(f"{path}: expected a JSON object")
    fmt_name = _detect_format(data, options)
    if fmt_name == "physics_check_v1":
        return _parse_physics_check_v1(data, options)
    if fmt_name == "openloop_verify":
        return _parse_openloop_verify(data, options)
    if fmt_name == "model_check":
        return _parse_model_check(data, options)
    if fmt_name == "doublet":
        return _parse_doublet(data, options)
    raise DatumError(f"unknown model_physics format {fmt_name!r}")


def _remap(metrics: dict[str, Any], failures: list[dict[str, Any]], mapping: dict[str, str]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if not mapping:
        return metrics, failures
    outputs: dict[str, Any] = {}
    sel_to_param: dict[str, str] = {}
    for pid, sel in mapping.items():
        if sel not in metrics:
            raise DatumError(f"model_physics metric {sel!r} not available (have: {', '.join(sorted(metrics))})")
        outputs[pid] = metrics[sel]
        sel_to_param[sel] = pid
    remapped_failures = []
    for f in failures:
        nf = dict(f)
        if nf.get("output") in sel_to_param:
            nf["output"] = sel_to_param[nf["output"]]
        remapped_failures.append(nf)
    return outputs, remapped_failures


def import_data(store, source: str | list[str], mapping: dict[str, str], options: dict[str, Any], analysis=None) -> ImportedPayload:
    sources = list(source) if isinstance(source, list) else [source]
    if not sources:
        raise DatumError("model_physics received empty source list")
    files_map: dict[str, str] = {}
    parsed_paths: list[Path] = []
    for raw_src in sources:
        if not Path(str(raw_src)).is_absolute() and ".." in Path(str(raw_src).replace("\\", "/")).parts:
            raise DatumError(f"model_physics: relative path contains '..' traversal: {raw_src!r}")
        p = store.path(raw_src) if store is not None else Path(raw_src)
        if not p.is_file():
            raise DatumError(f"model_physics source file not found: {p}")
        rel = store.rel(p) if store is not None else str(p).replace("\\", "/")
        files_map[rel] = sha256_file(p)
        parsed_paths.append(p)

    metrics, failures, notes = _parse_path(parsed_paths[0], options)
    outputs, failures = _remap(metrics, failures, mapping)
    return ImportedPayload(outputs=outputs, files=files_map, failures=failures, notes=notes)


def read(path: str | Path, selector: str, **options: Any) -> Any:
    metrics, _, _ = _parse_path(Path(path), options)
    if selector not in metrics:
        raise DatumError(f"model_physics metric {selector!r} not found (have: {', '.join(sorted(metrics))})")
    return metrics[selector]
