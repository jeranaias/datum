"""Regression tests for the OpenFOAM ``forceCoeffs`` reader window handling.

The documented contract is "the mean of a coefficient over the last N
iterations". A non-positive ``last_n`` must be rejected explicitly rather than
silently averaging the whole file (``last_n=0``) or taking a forward slice that
discards the newest iterations (negative ``last_n``).

These tests assert the safe, contract-honoring behavior: they FAIL against the
current implementation (which returns a float for ``last_n <= 0``) and PASS once
the entry-point validation is added.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from datum.adapters import openfoam


# Eight iterations of a plausible ``coefficient.dat`` so that a negative
# ``last_n`` forward-slice lands on a non-empty (but wrong) window instead of
# tripping an unrelated ZeroDivisionError.
COEFFICIENT_DAT = """# Time Cd Cs Cl Cm
0.1 0.020 0.010 0.300 0.001
0.2 0.021 0.011 0.310 0.002
0.3 0.022 0.012 0.320 0.003
0.4 0.023 0.013 0.330 0.004
0.5 0.024 0.014 0.340 0.005
0.6 0.025 0.015 0.350 0.006
0.7 0.026 0.016 0.360 0.007
0.8 0.027 0.017 0.370 0.008
"""


def _write(tmp_path: Path, text: str = COEFFICIENT_DAT) -> Path:
    path = tmp_path / "coefficient.dat"
    path.write_text(text, encoding="utf-8")
    return path


def test_last_n_zero_is_rejected(tmp_path: Path) -> None:
    """``last_n=0`` must not silently average every row in the file."""
    path = _write(tmp_path)
    with pytest.raises((ValueError, KeyError)):
        openfoam.read(path, "Cl", last_n=0)


def test_negative_last_n_is_rejected(tmp_path: Path) -> None:
    """A negative ``last_n`` must not forward-slice and drop newest iterations."""
    path = _write(tmp_path)
    with pytest.raises((ValueError, KeyError)):
        openfoam.read(path, "Cl", last_n=-5)


def test_positive_last_n_averages_tail(tmp_path: Path) -> None:
    """Backwards compatibility: the documented tail-mean arithmetic is preserved."""
    path = _write(tmp_path)
    # Mean of the last two Cl values: (0.360 + 0.370) / 2 == 0.365.
    assert openfoam.read(path, "Cl", last_n=2) == pytest.approx(0.365)


def test_last_n_larger_than_row_count_uses_all_rows(tmp_path: Path) -> None:
    """Backwards compatibility: fewer rows than ``last_n`` averages them all."""
    path = _write(tmp_path)
    # Mean of all eight Cl values: (0.300 + ... + 0.370) / 8 == 0.335.
    assert openfoam.read(path, "Cl", last_n=100) == pytest.approx(0.335)


def test_missing_column_still_raises_key_error(tmp_path: Path) -> None:
    """Backwards compatibility: an unknown selector keeps raising KeyError."""
    path = _write(tmp_path)
    with pytest.raises(KeyError):
        openfoam.read(path, "Nope", last_n=2)
