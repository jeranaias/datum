import pytest

from datum.adapters import read_all, read_csv, read_excel, read_json, read_keyvalue, read_openfoam


def test_json_path(tmp_path):
    f = tmp_path / "r.json"
    f.write_text('{"results": {"cases": [{"cd": 0.02}, {"cd": 0.03}]}, "mass": 12.5}')
    assert read_json(f, "mass") == 12.5
    assert read_json(f, "results.cases[1].cd") == 0.03
    assert read_json(f, "$.results.cases[-1].cd") == 0.03
    with pytest.raises(KeyError):
        read_json(f, "results.nope")


def test_csv_column(tmp_path):
    f = tmp_path / "t.csv"
    f.write_text("case,cl,cd\nlow,0.2,0.021\nmid,0.5,0.030\nhigh,0.8,0.050\n")
    assert read_csv(f, "cd") == 0.05
    assert read_csv(f, "cl", row=0) == 0.2
    assert read_csv(f, "cd", where="case=mid") == 0.03
    assert read_csv(f, "cl", agg="mean") == pytest.approx(0.5)
    assert read_csv(f, "case", agg="first") == "low"
    with pytest.raises(KeyError):
        read_csv(f, "nope")


def test_excel_named_range(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    from openpyxl.workbook.defined_name import DefinedName
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Calc"
    ws["B2"] = 42.5
    ws["C1"], ws["C2"], ws["C3"] = 1, 2, 3
    wb.defined_names["total_mass"] = DefinedName("total_mass", attr_text="Calc!$B$2")
    wb.defined_names["series"] = DefinedName("series", attr_text="Calc!$C$1:$C$3")
    f = tmp_path / "w.xlsx"
    wb.save(f)
    assert read_excel(f, "total_mass") == 42.5
    assert read_excel(f, "series") == [1, 2, 3]
    with pytest.raises(KeyError):
        read_excel(f, "nope")


def test_openfoam_force_coeffs(tmp_path):
    f = tmp_path / "coefficient.dat"
    lines = ["# Force coefficients", "# dragDir : (1 0 0)", "# Time Cd Cs Cl CmRoll"]
    for i in range(1, 201):
        cd = 1.0 if i <= 150 else 0.5  # converged to 0.5 over the last 50
        lines.append(f"{i}\t{cd}\t0\t{0.1 * (i > 100)}\t0")
    f.write_text("\n".join(lines) + "\n")
    assert read_openfoam(f, "Cd", last_n=50) == pytest.approx(0.5)
    assert read_openfoam(f, "Cl", last_n=100) == pytest.approx(0.1)
    assert read_openfoam(f, "Cd", last_n=1000) == pytest.approx((150 + 25) / 200)
    with pytest.raises(KeyError):
        read_openfoam(f, "Cz")


def test_keyvalue_log(tmp_path):
    f = tmp_path / "run.log"
    f.write_text("start\nmass = 10.0 kg\nstatus: converged\nmass=12.5, iter=40\n")
    assert read_keyvalue(f, "mass") == 12.5
    assert read_keyvalue(f, "mass", occurrence="first") == 10.0
    assert read_keyvalue(f, "status") == "converged"
    assert read_keyvalue(f, "iter") == 40.0
    with pytest.raises(KeyError):
        read_keyvalue(f, "nope")


def test_read_all_mapping(tmp_path):
    f = tmp_path / "r.json"
    f.write_text('{"a": 1, "b": {"c": 2}}')
    assert read_all("json", f, {"p1": "a", "p2": "b.c"}) == {"p1": 1, "p2": 2}
    with pytest.raises(KeyError):
        read_all("nope", f, {})
