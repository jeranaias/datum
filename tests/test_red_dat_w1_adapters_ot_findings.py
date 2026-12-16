"""Regression tests for ot_findings ragged CSV overflow and strict severity parsing (REM-DAT-0068, REM-DAT-0070)."""

from __future__ import annotations

from pathlib import Path

import pytest

from datum.adapters import import_payload
from datum.store import DatumError, Store


def _store(tmp_path: Path) -> Store:
    (tmp_path / ".datum").mkdir(exist_ok=True)
    return Store(tmp_path)


def test_ragged_csv_overflow_raises_datum_error_not_attribute_error(tmp_path: Path) -> None:
    st = _store(tmp_path)
    csv_p = tmp_path / "findings.csv"
    csv_p.write_text(
        "finding_id,item_id,severity,what_is_wrong\n"
        "F-1,P-1,critical,valid row\n"
        "F-2,P-2,major,summary,unexpected_extra_col\n",
        encoding="utf-8",
    )
    with pytest.raises(DatumError, match="overflow"):
        import_payload("ot_findings", st, "findings.csv")


def test_empty_trailing_overflow_columns_do_not_crash(tmp_path: Path) -> None:
    st = _store(tmp_path)
    csv_p = tmp_path / "findings.csv"
    csv_p.write_text(
        "finding_id,item_id,severity,what_is_wrong\n"
        "F-1,P-1,blocker,blocked part,\n",
        encoding="utf-8",
    )
    payload = import_payload("ot_findings", st, "findings.csv")
    assert payload.outputs["ot_findings_issued_critical"] == 1


@pytest.mark.parametrize("alias", ["blocker", "fatal", "S1", "high", "sev1", "P0"])
def test_critical_severity_aliases_are_never_downgraded_to_minor(tmp_path: Path, alias: str) -> None:
    st = _store(tmp_path)
    (tmp_path / "findings.csv").write_text(
        "finding_id,item_id,severity,what_is_wrong\n"
        f"F-1,P-1,{alias},severe defect\n",
        encoding="utf-8",
    )
    payload = import_payload("ot_findings", st, "findings.csv")
    assert payload.outputs["ot_findings_issued_critical"] == 1
    assert payload.outputs["ot_findings_minor"] == 0


def test_unrecognized_severity_raises_datum_error(tmp_path: Path) -> None:
    st = _store(tmp_path)
    (tmp_path / "findings.csv").write_text(
        "finding_id,item_id,severity,what_is_wrong\n"
        "F-1,P-1,catastrophic-unknown,weird value\n",
        encoding="utf-8",
    )
    with pytest.raises(DatumError, match="unrecognized finding severity"):
        import_payload("ot_findings", st, "findings.csv")


@pytest.mark.parametrize("cell", ["", "   "])
def test_blank_severity_cell_defaults_to_minor(tmp_path: Path, cell: str) -> None:
    st = _store(tmp_path)
    (tmp_path / "findings.csv").write_text(
        "finding_id,item_id,severity,what_is_wrong\n"
        f"F-1,P-1,{cell},no severity given\n",
        encoding="utf-8",
    )
    payload = import_payload("ot_findings", st, "findings.csv")
    assert payload.outputs["ot_findings_minor"] == 1
    assert payload.outputs["ot_findings_issued_critical"] == 0


def test_missing_severity_column_defaults_to_minor(tmp_path: Path) -> None:
    st = _store(tmp_path)
    (tmp_path / "findings.csv").write_text(
        "finding_id,item_id,what_is_wrong\n"
        "F-1,P-1,no severity column\n"
        "F-2,P-2,also none\n",
        encoding="utf-8",
    )
    payload = import_payload("ot_findings", st, "findings.csv")
    assert payload.outputs["ot_findings_minor"] == 2
    assert payload.outputs["ot_findings_issued_critical"] == 0
