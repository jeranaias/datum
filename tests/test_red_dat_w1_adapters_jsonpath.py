"""Tests for REM-DAT-0042: finditer silently skips malformed selector segments.

The ``dig`` function in ``src/datum/adapters/jsonpath.py`` uses
``_TOKEN.finditer`` which silently ignores unmatched text in the selector
path.  A typo'd or malformed selector (e.g. ``'a..b'``, ``'a['``, ``'a[x]'``,
``'a[0]b'``) yields a partial traversal and a plausible wrong value instead of
raising an error.

Every test below asserts the *correct* post-fix behaviour (KeyError on
malformed selectors) and will therefore **fail** against the current buggy
code.
"""
from __future__ import annotations

import pytest

from datum.adapters.jsonpath import dig

# ---------------------------------------------------------------------------
# Shared fixture data
# ---------------------------------------------------------------------------

NESTED = {
    "results": {
        "cases": [
            {"cd": 1.5, "cl": 0.1},
            {"cd": 2.5, "cl": 0.2},
        ]
    },
    "polar": [
        {"cl": 0.3},
        {"cl": 0.4},
    ],
    "a": {"b": {"c": 42}},
    "list": [10, 20, 30],
}


# ---------------------------------------------------------------------------
# 1. Double-dot gap: 'a..b'
# ---------------------------------------------------------------------------

class TestDoubleDotGap:
    """A '..' sequence leaves an empty segment that finditer silently skips."""

    def test_double_dot_raises_key_error(self):
        """'a..b' must not silently resolve to obj['a']['b']."""
        with pytest.raises(KeyError):
            dig(NESTED, "a..b")

    def test_double_dot_with_leading_dollar(self):
        """'$.a..b' must also be rejected."""
        with pytest.raises(KeyError):
            dig(NESTED, "$.a..b")

    def test_triple_dot_raises_key_error(self):
        """'a...b' has two gaps and must be rejected."""
        with pytest.raises(KeyError):
            dig(NESTED, "a...b")


# ---------------------------------------------------------------------------
# 2. Trailing dot: 'a.'
# ---------------------------------------------------------------------------

class TestTrailingDot:
    """A trailing '.' is an incomplete segment that finditer ignores."""

    def test_trailing_dot_raises_key_error(self):
        with pytest.raises(KeyError):
            dig(NESTED, "a.")

    def test_trailing_dot_after_bracket(self):
        """'list[0].' has a trailing dot after a valid bracket index."""
        with pytest.raises(KeyError):
            dig(NESTED, "list[0].")


# ---------------------------------------------------------------------------
# 3. Leading dot (without '$' prefix): '.a'
# ---------------------------------------------------------------------------

class TestLeadingDot:
    """A selector starting with '.' (no '$') has an empty first segment."""

    def test_leading_dot_raises_key_error(self):
        with pytest.raises(KeyError):
            dig(NESTED, ".a")


# ---------------------------------------------------------------------------
# 4. Unclosed bracket: 'a['
# ---------------------------------------------------------------------------

class TestUnclosedBracket:
    """An opening bracket without a closing bracket is malformed."""

    def test_unclosed_bracket_raises_key_error(self):
        with pytest.raises(KeyError):
            dig(NESTED, "a[")

    def test_unclosed_bracket_with_key(self):
        with pytest.raises(KeyError):
            dig(NESTED, "list[")


# ---------------------------------------------------------------------------
# 5. Non-integer bracket content: 'a[x]'
# ---------------------------------------------------------------------------

class TestNonIntegerBracket:
    """Bracket content that is not a valid integer must be rejected."""

    def test_alpha_bracket_raises_key_error(self):
        with pytest.raises(KeyError):
            dig(NESTED, "a[x]")

    def test_float_bracket_raises_key_error(self):
        with pytest.raises(KeyError):
            dig(NESTED, "list[1.5]")

    def test_empty_bracket_raises_key_error(self):
        with pytest.raises(KeyError):
            dig(NESTED, "list[]")


# ---------------------------------------------------------------------------
# 6. Trailing garbage after bracket: 'list[0]b'
# ---------------------------------------------------------------------------

class TestTrailingGarbageAfterBracket:
    """Characters immediately after ']' without a '.' separator are malformed."""

    def test_trailing_char_after_bracket_raises_key_error(self):
        with pytest.raises(KeyError):
            dig(NESTED, "list[0]b")

    def test_trailing_digits_after_bracket_raises_key_error(self):
        with pytest.raises(KeyError):
            dig(NESTED, "list[0]1")


# ---------------------------------------------------------------------------
# 7. Missing separator between bracket and key: 'list[0]b'
# ---------------------------------------------------------------------------

class TestMissingSeparatorAfterBracket:
    """After ']' a '.' is required before the next key token."""

    def test_no_dot_before_key_raises_key_error(self):
        with pytest.raises(KeyError):
            dig(NESTED, "results[0]cd")


# ---------------------------------------------------------------------------
# 8. Stray characters anywhere in the path
# ---------------------------------------------------------------------------

class TestStrayCharacters:
    """Any character not matching the token grammar must cause an error."""

    def test_at_sign_raises_key_error(self):
        with pytest.raises(KeyError):
            dig(NESTED, "a@b")

    def test_space_raises_key_error(self):
        with pytest.raises(KeyError):
            dig(NESTED, "a b")

    def test_trailing_comma_raises_key_error(self):
        with pytest.raises(KeyError):
            dig(NESTED, "a,b")


# ---------------------------------------------------------------------------
# 9. Backwards-compatibility: valid selectors must still work
# ---------------------------------------------------------------------------

class TestValidSelectorsStillWork:
    """Ensure the fix does not break legitimate selector paths."""

    def test_simple_key(self):
        assert dig({"x": 1}, "x") == 1

    def test_dollar_prefix(self):
        assert dig({"x": 1}, "$.x") == 1

    def test_dollar_prefix_no_dot(self):
        """'$[0]' should be kept as-is (bracket index on root)."""
        assert dig([10, 20], "$[0]") == 10

    def test_dollar_prefix_bracket(self):
        assert dig([10, 20], "$[1]") == 20

    def test_nested_keys(self):
        assert dig(NESTED, "a.b.c") == 42

    def test_bracket_index(self):
        assert dig(NESTED, "list[0]") == 10

    def test_bracket_then_key(self):
        assert dig(NESTED, "results.cases[0].cd") == 1.5

    def test_negative_index(self):
        """Negative index support must be preserved."""
        assert dig(NESTED, "results.cases[-1].cd") == 2.5

    def test_negative_index_polar(self):
        assert dig(NESTED, "polar[-1].cl") == 0.4

    def test_root_dollar(self):
        """'$.  ' or '$' alone returns the whole object."""
        obj = {"k": 1}
        assert dig(obj, "$") is obj

    def test_empty_path_returns_root(self):
        obj = {"k": 1}
        assert dig(obj, "") is obj

    def test_deeply_nested_negative(self):
        data = {"a": [{"b": [{"c": 99}]}]}
        assert dig(data, "a[0].b[-1].c") == 99


# ---------------------------------------------------------------------------
# Only a JSONPath root marker is stripped; keys that start with ``$`` resolve
# ---------------------------------------------------------------------------

_DOLLAR_DOC = {
    "$schema": "https://example.invalid/schema.json",
    "$ref": "#/defs/x",
    "schema": "WRONG-schema",
    "ref": "WRONG-ref",
    "a": {"b": 7, "$id": "inner"},
}


@pytest.mark.parametrize("selector, expected", [
    ("$schema", "https://example.invalid/schema.json"),
    ("$ref", "#/defs/x"),
    ("$.$schema", "https://example.invalid/schema.json"),
    ("a.$id", "inner"),
    ("$.a.b", 7),
    ("a.b", 7),
])
def test_dollar_prefixed_keys_and_root_marker(selector, expected):
    assert dig(_DOLLAR_DOC, selector) == expected


def test_root_marker_with_index():
    assert dig([10, 20], "$[0]") == 10
    assert dig([10, 20], "$[-1]") == 20


def test_bare_root_marker_returns_whole_document():
    assert dig(_DOLLAR_DOC, "$") is _DOLLAR_DOC


def test_dollar_key_absent_is_not_rewritten_to_plain_key():
    with pytest.raises(KeyError):
        dig({"schema": 1}, "$schema")
