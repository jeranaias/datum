"""Adversarial reproducer tests for src/datum/adapters/keyvalue.py.

Covers:
  REM-DAT-0049  Numeric regex silently truncates malformed numbers
  REM-DAT-0053  Selector pattern recompiled on every call
  REM-DAT-0052  Unbounded scan with no early exit on occurrence='first'
  REM-DAT-0051  errors='replace' masks encoding corruption
  REM-DAT-0050  Unknown occurrence value silently falls back to 'first'
"""
from __future__ import annotations

import re
from pathlib import Path
from unittest.mock import patch

import pytest

from src.datum.adapters import keyvalue


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _write(tmp_path: Path, name: str, content: str | bytes) -> Path:
    """Write *content* to *tmp_path/name* and return the path."""
    p = tmp_path / name
    if isinstance(content, bytes):
        p.write_bytes(content)
    else:
        p.write_text(content, encoding="utf-8")
    return p


# ===================================================================
# REM-DAT-0049 — Numeric regex accepts malformed numbers and truncates
# ===================================================================

class TestNumericRegexTruncation:
    """The _NUM regex must not silently truncate malformed numeric tokens."""

    @pytest.mark.parametrize(
        "raw_value",
        [
            "12.5.3",   # double decimal point
            "1e",       # incomplete exponent
            "12abc",    # digits glued to trailing alpha
            "3.14.159",  # multiple dots
            "0x1F",     # hex literal (not a valid decimal float)
        ],
        ids=["double-dot", "incomplete-exponent", "glued-alpha",
             "multi-dot", "hex-literal"],
    )
    def test_malformed_numeric_token_raises_or_returns_string(self, tmp_path, raw_value):
        """Malformed numeric tokens must NOT be silently truncated to a float.

        The current regex ``^[-+]?(\\d+\\.?\\d*|\\.\\d+)([eE][-+]?\\d+)?``
        matches a prefix of these values and returns a truncated float.
        After the fix, the adapter should either raise or return the raw
        string so the caller knows the value was not a clean number.
        """
        path = _write(tmp_path, "log.txt", f"mass = {raw_value}\n")
        result = keyvalue.read(path, "mass")
        # A well-behaved adapter must not silently truncate.
        # Either it raises (ValueError / KeyError) or returns the raw string.
        assert isinstance(result, str), (
            f"Expected malformed token {raw_value!r} to be rejected or "
            f"returned as a string, but got float {result!r}"
        )

    def test_valid_number_still_returns_float(self, tmp_path):
        """A clean numeric value must still be returned as a float."""
        path = _write(tmp_path, "log.txt", "thrust = 42.7\n")
        result = keyvalue.read(path, "thrust")
        assert result == pytest.approx(42.7)
        assert isinstance(result, float)

    def test_number_with_trailing_unit_still_returns_float(self, tmp_path):
        """Documented contract: trailing unit words are ignored (12.5 kg -> 12.5)."""
        path = _write(tmp_path, "log.txt", "mass = 12.5 kg\n")
        result = keyvalue.read(path, "mass")
        assert result == pytest.approx(12.5)
        assert isinstance(result, float)

    def test_number_with_trailing_unit_no_space_returns_float(self, tmp_path):
        """Trailing unit immediately after number (12.5kg) should still parse."""
        path = _write(tmp_path, "log.txt", "mass = 12.5kg\n")
        result = keyvalue.read(path, "mass")
        # This is a valid numeric token followed by a unit word.
        # The adapter should return 12.5 as a float.
        assert result == pytest.approx(12.5)
        assert isinstance(result, float)


# ===================================================================
# REM-DAT-0053 — Selector pattern recompiled on every call
# ===================================================================

class TestSelectorPatternCaching:
    """The compiled selector pattern should be cached, not recompiled per call."""

    def test_repeated_calls_do_not_recompile_pattern(self, tmp_path):
        """Calling read() multiple times with the same selector must not
        invoke re.compile more than once for that selector.

        We patch re.compile to count invocations.  After the fix the
        pattern should be cached (e.g. via lru_cache), so repeated calls
        with the same selector produce at most one compile.
        """
        path = _write(tmp_path, "log.txt", "alpha = 1\nalpha = 2\nalpha = 3\n")

        original_compile = re.compile
        compile_count = 0

        def counting_compile(pattern, *args, **kwargs):
            nonlocal compile_count
            compile_count += 1
            return original_compile(pattern, *args, **kwargs)

        with patch("src.datum.adapters.keyvalue.re.compile", side_effect=counting_compile):
            # First call — compiles the pattern
            keyvalue.read(path, "alpha")
            first_count = compile_count

            # Subsequent calls with the same selector should NOT recompile
            keyvalue.read(path, "alpha")
            keyvalue.read(path, "alpha")
            keyvalue.read(path, "alpha")

        # After the fix, the total compile count for 4 identical-selector
        # calls should be 1 (cached).  Currently it is 4 (recompiled each time).
        assert compile_count <= first_count, (
            f"re.compile was called {compile_count} times across 4 identical "
            f"selector invocations; expected caching to reduce recompilation"
        )


# ===================================================================
# REM-DAT-0052 — Unbounded scan with no early exit on occurrence='first'
# ===================================================================

class TestEarlyExitOnFirstOccurrence:
    """When occurrence='first', the reader should stop after the first match."""

    def test_first_occurrence_stops_reading_early(self, tmp_path):
        """With occurrence='first', the file should not be fully consumed.

        We create a large file where the target key appears on line 1.
        After the fix, the reader should break early and not scan the
        remaining lines.  We verify by counting how many lines are read
        via a wrapper around the file iteration.
        """
        # Build a file with the key on line 1 and many subsequent lines
        total_lines = 5000
        lines = ["target = 42\n"] + [f"filler_{i} = {i}\n" for i in range(total_lines)]
        path = _write(tmp_path, "big.log", "".join(lines))

        # Patch open to track how many lines are actually iterated
        lines_read = 0
        real_open = open

        class CountingFile:
            def __init__(self, f):
                self._f = f

            def __enter__(self):
                self._f.__enter__()
                return self

            def __exit__(self, *args):
                return self._f.__exit__(*args)

            def __iter__(self):
                nonlocal lines_read
                for line in self._f:
                    lines_read += 1
                    yield line

        def counting_open(*args, **kwargs):
            return CountingFile(real_open(*args, **kwargs))

        with patch("builtins.open", side_effect=counting_open):
            result = keyvalue.read(path, "target", occurrence="first")

        assert result == pytest.approx(42.0)
        # After the fix, the reader should stop early (well before 5000 lines).
        # Currently it reads every line.  Allow a generous margin for the
        # regex match on line 1 plus a small buffer.
        assert lines_read < total_lines, (
            f"Read all {lines_read} lines despite occurrence='first'; "
            f"expected early exit after first match"
        )


# ===================================================================
# REM-DAT-0051 — errors='replace' masks encoding corruption
# ===================================================================

class TestEncodingCorruptionSurfaced:
    """Undecodable bytes must raise an error, not silently become U+FFFD."""

    def test_undecodable_bytes_raise_adapter_error(self, tmp_path):
        """A file containing invalid UTF-8 bytes near the target key must
        cause an error rather than silently substituting U+FFFD.

        The current code uses errors='replace', which turns bad bytes into
        U+FFFD and lets the value pass through.  After the fix, the adapter
        should raise (e.g. UnicodeDecodeError or a custom adapter error).
        """
        # Write a file with invalid UTF-8 bytes in the value portion
        raw = b"mass = 12.5 \xff\xfe garbage\n"
        path = tmp_path / "corrupt.log"
        path.write_bytes(raw)

        with pytest.raises((UnicodeDecodeError, ValueError, OSError)):
            keyvalue.read(path, "mass")

    def test_clean_utf8_file_still_works(self, tmp_path):
        """A properly encoded file must continue to work after the fix."""
        path = _write(tmp_path, "clean.log", "speed = 99.1\n")
        result = keyvalue.read(path, "speed")
        assert result == pytest.approx(99.1)


# ===================================================================
# REM-DAT-0050 — Unknown occurrence value silently falls back to 'first'
# ===================================================================

class TestUnknownOccurrenceRejected:
    """An invalid occurrence value must raise, not silently select 'first'."""

    @pytest.mark.parametrize(
        "bad_occurrence",
        ["Last", "latest", "oldest", "", "FIRST", "lastt", "none"],
        ids=["capitalized", "latest", "oldest", "empty",
             "upper-first", "typo", "none"],
    )
    def test_invalid_occurrence_raises_value_error(self, tmp_path, bad_occurrence):
        """Any occurrence string not in {'first', 'last'} must raise ValueError.

        Currently any unrecognized string silently falls through to
        found[0] (i.e. 'first' behavior), which can record the wrong value.
        """
        path = _write(tmp_path, "log.txt", "val = 1\nval = 2\nval = 3\n")

        with pytest.raises(ValueError, match="(?i)occurrence"):
            keyvalue.read(path, "val", occurrence=bad_occurrence)

    def test_valid_occurrence_last_still_works(self, tmp_path):
        """occurrence='last' must continue to work."""
        path = _write(tmp_path, "log.txt", "val = 1\nval = 2\nval = 3\n")
        result = keyvalue.read(path, "val", occurrence="last")
        assert result == pytest.approx(3.0)

    def test_valid_occurrence_first_still_works(self, tmp_path):
        """occurrence='first' must continue to work."""
        path = _write(tmp_path, "log.txt", "val = 1\nval = 2\nval = 3\n")
        result = keyvalue.read(path, "val", occurrence="first")
        assert result == pytest.approx(1.0)


# ===================================================================
# Backwards-compatibility guards (must PASS before and after fix)
# ===================================================================

class TestBackwardsCompatibility:
    """Existing documented behavior must be preserved."""

    def test_missing_key_raises_key_error(self, tmp_path):
        """KeyError is raised when the selector is not found."""
        path = _write(tmp_path, "log.txt", "alpha = 1\n")
        with pytest.raises(KeyError):
            keyvalue.read(path, "nonexistent")

    def test_trailing_unit_ignored(self, tmp_path):
        """'12.5 kg' -> 12.5 (trailing unit word after space is ignored)."""
        path = _write(tmp_path, "log.txt", "mass = 12.5 kg\n")
        result = keyvalue.read(path, "mass")
        assert result == pytest.approx(12.5)

    def test_non_numeric_value_returned_as_string(self, tmp_path):
        """Non-numeric values are returned as stripped strings."""
        path = _write(tmp_path, "log.txt", "status = OK\n")
        result = keyvalue.read(path, "status")
        assert result == "OK"

    def test_colon_delimiter(self, tmp_path):
        """Both '=' and ':' are valid delimiters."""
        path = _write(tmp_path, "log.txt", "pressure: 101.325\n")
        result = keyvalue.read(path, "pressure")
        assert result == pytest.approx(101.325)

    def test_negative_number(self, tmp_path):
        """Negative numbers are parsed correctly."""
        path = _write(tmp_path, "log.txt", "offset = -3.14\n")
        result = keyvalue.read(path, "offset")
        assert result == pytest.approx(-3.14)

    def test_scientific_notation(self, tmp_path):
        """Scientific notation numbers are parsed correctly."""
        path = _write(tmp_path, "log.txt", "force = 1.5e3\n")
        result = keyvalue.read(path, "force")
        assert result == pytest.approx(1500.0)
