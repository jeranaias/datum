"""Reproducer coverage for the OpenFOAM ``forceCoeffs`` reader adapter.

Three defects in ``src/datum/adapters/openfoam.py`` are pinned here:

* the entire solver history is materialised into a list even though only the
  last ``last_n`` rows feed the mean — unbounded memory and O(all rows) work for
  a bounded-window statistic;
* column matching is exact and case-sensitive, so valid OpenFOAM header aliases
  such as ``cd`` for ``Cd`` or ``cs`` for ``(Cs)`` are rejected with a bare
  ``KeyError``;
* short/malformed rows are silently dropped, so a half-written run still yields
  a plausible mean that the run record then hashes as authoritative provenance.

The compatibility guards at the bottom (tail-mean arithmetic, ``KeyError`` on an
unknown column, ``last_n`` validation) must keep passing unchanged.
"""
from __future__ import annotations

import re
import tracemalloc
from pathlib import Path

import pytest

from datum.adapters import openfoam

HEADER = "# Time Cd Cs Cl"


def write_coeffs(path: Path, rows: list[str], header: str = HEADER) -> Path:
    """Write a ``coefficient.dat``-shaped file and return its path."""
    path.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")
    return path


def row(time: int, cd: float, cs: float, cl: float) -> str:
    return f"{time} {cd:.4f} {cs:.4f} {cl:.4f}"


def test_bounded_window_does_not_materialise_the_full_solver_history(tmp_path: Path) -> None:
    """A last-N mean must not retain every row of a long solver history."""
    path = tmp_path / "coefficient.dat"
    total_rows = 100_000
    with path.open("w", encoding="utf-8") as fh:
        fh.write("# Time Cd Cs Cl\n")
        for i in range(total_rows):
            fh.write(f"{i} 0.0200 0.0100 0.3000\n")

    tracemalloc.start()
    try:
        value = openfoam.read(path, "Cd", last_n=50)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert value == pytest.approx(0.02)
    # 100k split rows is tens of MB; a 50-row window is a few KB.
    assert peak < 4 * 1024 * 1024, f"peak allocation {peak} bytes for a 50-row window"


def test_lowercase_selector_matches_canonical_header_column(tmp_path: Path) -> None:
    """``cd`` must resolve to the ``Cd`` column instead of being rejected."""
    path = write_coeffs(
        tmp_path / "coefficient.dat",
        [row(0, 0.0300, 0.0100, 0.3000), row(1, 0.0100, 0.0100, 0.3000)],
    )

    assert openfoam.read(path, "cd", last_n=2) == pytest.approx(0.02)


def test_parenthesised_header_alias_resolves_to_column(tmp_path: Path) -> None:
    """``(Cs)``-style OpenFOAM headers must be reachable via the plain name."""
    path = write_coeffs(
        tmp_path / "coefficient.dat",
        [row(0, 0.0200, 0.0400, 0.3000), row(1, 0.0200, 0.0200, 0.3000)],
        header="# Time (Cd) (Cs) (Cl)",
    )

    assert openfoam.read(path, "cs", last_n=2) == pytest.approx(0.03)


def test_alias_lookup_preserves_tail_mean_arithmetic(tmp_path: Path) -> None:
    """Alias resolution must average exactly the same tail window as an exact match."""
    rows = [row(0, 0.0200, 0.0100, 0.1000), row(1, 0.0200, 0.0100, 0.2000), row(2, 0.0200, 0.0100, 0.9000)]
    path = write_coeffs(tmp_path / "coefficient.dat", rows)

    assert openfoam.read(path, "CL", last_n=2) == pytest.approx(0.55)
    assert openfoam.read(path, "Cl", last_n=2) == pytest.approx(0.55)


def test_unknown_column_still_raises_keyerror_naming_available_columns(tmp_path: Path) -> None:
    """A genuinely absent column keeps failing loudly and lists the header."""
    path = write_coeffs(tmp_path / "coefficient.dat", [row(0, 0.0200, 0.0100, 0.3000)])

    with pytest.raises(KeyError) as excinfo:
        openfoam.read(path, "Clift", last_n=5)

    message = str(excinfo.value)
    assert "Cl" in message
    assert "Cd" in message


def test_ragged_tail_rows_fail_loudly_with_dropped_row_count(tmp_path: Path) -> None:
    """Half-written rows must not be averaged away as if they were valid."""
    path = write_coeffs(
        tmp_path / "coefficient.dat",
        [
            row(0, 0.0200, 0.0100, 0.3000),
            row(1, 0.0200, 0.0100, 0.3000),
            "2 0.0200 0.0100",
            "3 0.0200 0.0100",
        ],
    )

    with pytest.raises(KeyError) as excinfo:
        openfoam.read(path, "Cl", last_n=4)

    message = str(excinfo.value)
    assert "Cl" in message
    assert re.search(r"\b2\b", message), f"dropped-row count missing from {message!r}"


def test_tail_of_only_ragged_rows_raises_keyerror_not_zerodivision(tmp_path: Path) -> None:
    """An all-malformed tail must surface as a loud failure, never a crash or a mean."""
    path = write_coeffs(tmp_path / "coefficient.dat", ["0 0.0200", "1 0.0300"])

    with pytest.raises(KeyError):
        openfoam.read(path, "Cl", last_n=2)


def test_clean_file_mean_is_unchanged(tmp_path: Path) -> None:
    """Baseline: a well-formed file still averages the requested tail window."""
    path = write_coeffs(
        tmp_path / "coefficient.dat",
        [row(0, 0.0500, 0.0100, 0.1000), row(1, 0.0300, 0.0100, 0.2000), row(2, 0.0100, 0.0100, 0.3000)],
    )

    assert openfoam.read(path, "Cd", last_n=2) == pytest.approx(0.02)
    assert openfoam.read(path, "Cd", last_n=1) == pytest.approx(0.01)


def test_last_n_below_one_is_rejected(tmp_path: Path) -> None:
    """Compatibility: an empty window stays an explicit error."""
    path = write_coeffs(tmp_path / "coefficient.dat", [row(0, 0.0200, 0.0100, 0.3000)])

    with pytest.raises((ValueError, KeyError)):
        openfoam.read(path, "Cd", last_n=0)
