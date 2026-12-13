"""Reproducer tests for REM-DAT-0156 and REM-DAT-0157 in src/datum/model.py.

REM-DAT-0156: RunContract accepts an arbitrary actor dict/str, enabling
    person-impersonation provenance laundering.  A tool-authored datum.run.json
    can declare {"kind": "person", "name": "alice"} and the resulting Actor
    would be indistinguishable from a genuine human sign-off.

REM-DAT-0157: RunContract lacks explicit ``files``, ``variant``, and
    ``exit_code`` fields.  With ``extra="allow"`` those keys silently pass
    validation but are never surfaced, so downstream code cannot recover
    SHA-256 provenance, variant attribution, or the command exit status.
"""

import pytest

from datum.model import Actor, RunContract


# ---------------------------------------------------------------------------
# REM-DAT-0156 — actor provenance laundering
# ---------------------------------------------------------------------------


class TestRunContractActorProvenance:
    """RunContract must not allow an external run to self-declare person identity."""

    def test_actor_dict_with_person_kind_is_rejected(self):
        """A datum.run.json that declares kind=person must be refused at parse time."""
        with pytest.raises((ValueError, TypeError)):
            RunContract(
                analysis="mass_rollup",
                actor={"kind": "person", "name": "alice"},
            )

    def test_actor_str_person_prefix_is_rejected(self):
        """A datum.run.json that declares actor='person:alice' must be refused."""
        with pytest.raises((ValueError, TypeError)):
            RunContract(
                analysis="mass_rollup",
                actor="person:alice",
            )

    def test_actor_dict_with_agent_kind_is_accepted(self):
        """An agent-identified actor is the only kind an external run may declare."""
        contract = RunContract(
            analysis="mass_rollup",
            actor={"kind": "agent", "name": "ci-bot", "model": "gpt-4"},
        )
        assert contract.actor is not None
        # The actor must be resolvable as an agent, never as a person
        if isinstance(contract.actor, dict):
            assert contract.actor.get("kind") == "agent"
        elif isinstance(contract.actor, str):
            assert contract.actor.startswith("agent:")

    def test_actor_str_agent_prefix_is_accepted(self):
        """A bare 'agent:ci-bot' string is acceptable provenance."""
        contract = RunContract(
            analysis="mass_rollup",
            actor="agent:ci-bot:gpt-4",
        )
        assert contract.actor is not None
        if isinstance(contract.actor, str):
            assert contract.actor.startswith("agent:")

    def test_actor_none_is_accepted(self):
        """Omitting the actor is fine; the service layer stamps the real caller."""
        contract = RunContract(analysis="mass_rollup", actor=None)
        assert contract.actor is None

    def test_actor_dict_missing_kind_defaults_to_agent(self):
        """A dict without 'kind' must not silently become a person."""
        contract = RunContract(
            analysis="mass_rollup",
            actor={"name": "ci-bot"},
        )
        # If the actor is stored as a dict, its kind must not be "person"
        if isinstance(contract.actor, dict):
            assert contract.actor.get("kind", "agent") != "person"
        elif isinstance(contract.actor, str):
            assert not contract.actor.startswith("person:")


# ---------------------------------------------------------------------------
# REM-DAT-0157 — missing files / variant / exit_code fields
# ---------------------------------------------------------------------------


class TestRunContractMissingFields:
    """RunContract must expose files, variant, and exit_code as first-class fields."""

    def test_files_field_is_declared_and_round_trips(self):
        """Top-level 'files' (path→sha256) must be a declared field, not swallowed by extra."""
        contract = RunContract(
            analysis="cost",
            files={"data/bom.csv": "abcdef1234567890"},
        )
        # The field must exist on the model (not just in model_extra)
        assert "files" in type(contract).model_fields, (
            "RunContract must declare a 'files' field so SHA-256 provenance "
            "is not silently dropped"
        )
        assert contract.files == {"data/bom.csv": "abcdef1234567890"}

    def test_variant_field_is_declared_and_round_trips(self):
        """Top-level 'variant' must be a declared field for variant attribution."""
        contract = RunContract(
            analysis="performance",
            variant="heavy-payload",
        )
        assert "variant" in type(contract).model_fields, (
            "RunContract must declare a 'variant' field so runs land on "
            "the correct variant instead of defaulting silently"
        )
        assert contract.variant == "heavy-payload"

    def test_exit_code_field_is_declared_and_round_trips(self):
        """Top-level 'exit_code' must be a declared field for command status."""
        contract = RunContract(
            analysis="stability",
            exit_code=1,
        )
        assert "exit_code" in type(contract).model_fields, (
            "RunContract must declare an 'exit_code' field so the command "
            "exit status is preserved through the contract boundary"
        )
        assert contract.exit_code == 1

    def test_files_defaults_to_empty_dict(self):
        """When no files are provided the field should default to an empty dict."""
        contract = RunContract(analysis="cost")
        assert contract.files == {}

    def test_variant_defaults_to_none(self):
        """When no variant is provided the field should default to None."""
        contract = RunContract(analysis="cost")
        assert contract.variant is None

    def test_exit_code_defaults_to_none(self):
        """When no exit_code is provided the field should default to None."""
        contract = RunContract(analysis="cost")
        assert contract.exit_code is None

    def test_all_three_fields_coexist_with_existing_fields(self):
        """files, variant, and exit_code must work alongside analysis, inputs, outputs."""
        contract = RunContract(
            analysis="mass_rollup",
            inputs={"propulsion_mass_kg": 2.14},
            outputs={"total_mass_kg": 14.2},
            files={"src/mass.py": "aaa", "data/bom.csv": "bbb"},
            variant="baseline",
            exit_code=0,
        )
        assert contract.analysis == "mass_rollup"
        assert contract.inputs == {"propulsion_mass_kg": 2.14}
        assert contract.outputs == {"total_mass_kg": 14.2}
        assert contract.files == {"src/mass.py": "aaa", "data/bom.csv": "bbb"}
        assert contract.variant == "baseline"
        assert contract.exit_code == 0
