"""Adversarial, public-API tests for uncertainty and replacement lineage."""

from __future__ import annotations

import uuid

import pytest

from hexudon_cli.errors import CliError
from hexudon_cli.ledger import Ledger


SERVICE = "https://solver.example/hexudon"
GAME = "game-2046"
PRINCIPAL = "team:verified-42"


def _context(*, auth_ref=None, mode="competitive", game_id=GAME, base_url=SERVICE):
    return {
        "profile": "test",
        "base_url": base_url,
        "service_key": base_url,
        "mode": mode,
        "game_id": game_id,
        "auth_ref": auth_ref or str(uuid.uuid4()),
        "allow_live": False,
        "allow_http": False,
        "adapter": "btc",
    }


def _submit(*, game_id=GAME, day=0, marker=0):
    return {
        "game_id": game_id,
        "day": day,
        "actions": [[marker], [marker], [marker]],
    }


def _types(*, game_id=GAME, values=(0, 1, 0)):
    return {"game_id": game_id, "types": list(values)}


def _finish(ledger, operation_id, status, *, response=None):
    return ledger.finish(operation_id, status, response=response)


def _unknown_submit(ledger, context, *, marker=0, day=0):
    operation_id = ledger.intent(context, "submit", _submit(day=day, marker=marker))
    _finish(ledger, operation_id, "unknown", response={"note": "fixture lost connection after dispatch"})
    return operation_id


def _accepted_submit(ledger, context, *, marker=0, day=0, replace=False):
    operation_id = ledger.intent(context, "submit", _submit(day=day, marker=marker), replace=replace)
    _finish(ledger, operation_id, "accepted", response={"accepted": True})
    return operation_id


def test_accepted_types_submit_reset_starts_a_new_practice_day_zero(tmp_path):
    ledger = Ledger(tmp_path)
    context = _context(mode="practice")
    types_payload = _types()
    types_id = ledger.intent(context, "types", types_payload)
    _finish(ledger, types_id, "accepted", response={"ok": True})

    first_submit = _accepted_submit(ledger, context, marker=0)
    reset_payload = {"game_id": GAME}
    reset_id = ledger.intent(context, "practice_reset", reset_payload)
    _finish(ledger, reset_id, "accepted", response={"ok": True})

    second_submit = ledger.intent(context, "submit", _submit(marker=1))
    second = _finish(ledger, second_submit, "accepted", response={"ok": True})

    assert second["operation_status"] == "accepted"
    assert second["api_day"] == 0
    assert ledger.show(first_submit)["operation_status"] == "accepted"
    assert ledger.show(reset_id)["operation_status"] == "accepted"
    assert ledger.heads(context, "submit", _submit()) == []


def test_acknowledged_unknown_then_rejected_child_does_not_clear_ancestor(tmp_path):
    ledger = Ledger(tmp_path)
    context = _context()
    original = _unknown_submit(ledger, context, marker=0)

    child = ledger.intent(context, "submit", _submit(marker=1), ack_ids=[original])
    _finish(ledger, child, "rejected", response={"rejected": True})

    with pytest.raises(CliError) as error:
        ledger.intent(context, "submit", _submit(marker=2))
    assert error.value.code == "UNKNOWN_OUTCOME_HOLD"
    assert error.value.details["required_ack_ids"] == [original]
    assert ledger.show(original)["operation_status"] == "unknown"
    assert ledger.show(child)["operation_status"] == "rejected"


def test_accepted_replacement_unknown_child_remains_blocking_after_ack_child_accepts(tmp_path):
    ledger = Ledger(tmp_path)
    context = _context()
    accepted_a = _accepted_submit(ledger, context, marker=0)
    unknown_b = ledger.intent(context, "submit", _submit(marker=1), replace=True)
    _finish(ledger, unknown_b, "unknown", response={"uncertain": True})

    accepted_c = ledger.intent(context, "submit", _submit(marker=2), ack_ids=[unknown_b])
    record_c = _finish(ledger, accepted_c, "accepted", response={"accepted": True})
    assert record_c["operation_status"] == "accepted"
    assert record_c["ack_ids"] == [unknown_b]
    assert record_c["parent_receipt_ids"] == [accepted_a]

    with pytest.raises(CliError) as error:
        ledger.intent(context, "submit", _submit(marker=3))
    assert error.value.code == "UNKNOWN_OUTCOME_HOLD"
    assert error.value.details["required_ack_ids"] == [unknown_b]
    assert ledger.show(unknown_b)["operation_status"] == "unknown"


def test_consecutive_accepted_replacements_use_the_current_incumbent(tmp_path):
    ledger = Ledger(tmp_path)
    context = _context()
    accepted_a = _accepted_submit(ledger, context, marker=0)
    accepted_b = _accepted_submit(ledger, context, marker=1, replace=True)

    current_heads = ledger.heads(context, "submit", _submit())
    assert [row["id"] for row in current_heads] == []
    # B supersedes A, so an unqualified replacement selects the single current
    # accepted incumbent rather than treating historical A as a second branch.
    accepted_c = ledger.intent(context, "submit", _submit(marker=2), replace=True)
    record_c = _finish(ledger, accepted_c, "accepted", response={"accepted": True})

    assert record_c["parent_receipt_ids"] == [accepted_b]
    assert accepted_a not in record_c["parent_receipt_ids"]
    assert ledger.show(accepted_a)["operation_status"] == "accepted"


def test_unknown_types_receipt_holds_live_submit_across_mode_change(tmp_path):
    ledger = Ledger(tmp_path)
    shared_auth_ref = str(uuid.uuid4())
    competitive = _context(auth_ref=shared_auth_ref, mode="competitive")
    live = _context(auth_ref=shared_auth_ref, mode="live")
    types_id = ledger.intent(competitive, "types", _types())
    _finish(ledger, types_id, "unknown", response={"uncertain": True})

    with pytest.raises(CliError) as error:
        ledger.intent(live, "submit", _submit())
    assert error.value.code == "UNKNOWN_OUTCOME_HOLD"
    assert error.value.details["required_ack_ids"] == [types_id]
    assert ledger.show(types_id)["operation_status"] == "unknown"


def test_types_ack_metadata_unblocks_dependent_submit_but_not_types_mutations(tmp_path):
    ledger = Ledger(tmp_path)
    context = _context(mode="competitive")
    types_payload = _types()
    unknown_types = ledger.intent(context, "types", types_payload)
    _finish(ledger, unknown_types, "unknown", response={"uncertain": True})

    acknowledgement = ledger.acknowledge(
        [unknown_types],
        "Observed the configured type in authenticated state; accepting late-effect risk.",
        context=context,
    )
    assert acknowledgement["operation_status"] == "unknown"
    assert acknowledgement["acknowledged_ids"] == [unknown_types]
    assert ledger.show(unknown_types)["operation_status"] == "unknown"

    submit_guard = ledger.guard(context, "submit", _submit())
    assert submit_guard["risk_ack_ids"] == [unknown_types]
    submitted = ledger.intent(context, "submit", _submit())
    submitted_record = _finish(ledger, submitted, "accepted", response={"accepted": True})
    assert submitted_record["risk_ack_ids"] == [unknown_types]

    with pytest.raises(CliError) as error:
        ledger.intent(context, "types", _types(values=(1, 1, 0)))
    assert error.value.code == "UNKNOWN_OUTCOME_HOLD"
    assert error.value.details["required_ack_ids"] == [unknown_types]
    assert ledger.show(unknown_types)["operation_status"] == "unknown"


def test_unknown_reset_requires_context_bound_run_ack_and_stays_unknown(tmp_path):
    ledger = Ledger(tmp_path)
    context = _context(mode="practice")
    reset = ledger.intent(context, "practice_reset", {"game_id": GAME})
    _finish(ledger, reset, "unknown", response={"uncertain": True})

    with pytest.raises(CliError) as error:
        ledger.new_run(context, "operator saw reset screen")
    assert error.value.code == "RESET_ACK_REQUIRED"
    assert error.value.details["required_ack_ids"] == [reset]

    wrong_context = _context(
        auth_ref=context["auth_ref"], mode="practice", game_id="different-game"
    )
    records_before = {row["id"]: row["operation_status"] for row in ledger.list()}
    with pytest.raises(CliError) as error:
        ledger.new_run(wrong_context, "wrong game", ack_reset_ids=[reset])
    assert error.value.code == "ACK_SCOPE_MISMATCH"
    assert {row["id"]: row["operation_status"] for row in ledger.list()} == records_before

    old_epoch = ledger.epoch(context)
    new_run = ledger.new_run(
        context,
        "Operator explicitly accepts that the old reset may arrive late.",
        ack_reset_ids=[reset],
    )
    assert new_run["previous_epoch"] == old_epoch
    assert new_run["epoch"] != old_epoch
    assert new_run["ack_reset_ids"] == [reset]
    assert new_run["unknown_holds_preserved"] is True
    assert ledger.show(reset)["operation_status"] == "unknown"

    # The run declaration is a scoped local risk decision, not an outcome for
    # the remote reset. It permits dependent work only in this physical context.
    submit_guard = ledger.guard(context, "submit", _submit())
    assert submit_guard["risk_ack_ids"] == [reset]
    new_submit = ledger.intent(context, "submit", _submit())
    record = _finish(ledger, new_submit, "accepted", response={"accepted": True})
    assert record["risk_ack_ids"] == [reset]


def test_verified_slots_union_unknown_heads_and_require_the_exact_ack_set(tmp_path):
    ledger = Ledger(tmp_path)
    slot_a = _context(mode="competitive")
    slot_b = _context(mode="live")
    first = _unknown_submit(ledger, slot_a, marker=0)
    second = _unknown_submit(ledger, slot_b, marker=1)

    ledger.bind_principal(slot_a, PRINCIPAL, "authenticated config response")
    ledger.bind_principal(slot_b, PRINCIPAL, "authenticated config response")
    heads = ledger.heads(slot_a, "submit", _submit())
    expected = sorted([first, second])
    assert sorted(row["id"] for row in heads) == expected

    with pytest.raises(CliError) as error:
        ledger.intent(slot_a, "submit", _submit(marker=2), ack_ids=[first])
    assert error.value.code == "UNKNOWN_OUTCOME_HOLD"
    assert error.value.details["required_ack_ids"] == expected

    one_operation = ledger.intent(slot_a, "submit", _submit(marker=3), ack_ids=expected)
    record = _finish(ledger, one_operation, "accepted", response={"accepted": True})
    assert sorted(record["ack_ids"]) == expected
    assert ledger.show(first)["operation_status"] == "unknown"
    assert ledger.show(second)["operation_status"] == "unknown"


def test_unknown_ack_can_continue_alongside_merged_accepted_incumbent(tmp_path):
    ledger = Ledger(tmp_path)
    slot_unknown = _context(mode="live")
    slot_accepted = _context(mode="competitive")
    unknown = _unknown_submit(ledger, slot_unknown, marker=0)
    accepted = _accepted_submit(ledger, slot_accepted, marker=1)

    ledger.bind_principal(slot_unknown, PRINCIPAL, "authenticated config response")
    ledger.bind_principal(slot_accepted, PRINCIPAL, "authenticated config response")

    # The acknowledgement is the continuation decision for the merged scope;
    # it must not be rejected as mutually exclusive with replacement metadata.
    child = ledger.intent(slot_accepted, "submit", _submit(marker=2), ack_ids=[unknown])
    record = _finish(ledger, child, "accepted", response={"accepted": True})
    assert record["ack_ids"] == [unknown]
    assert record["parent_receipt_ids"] == [accepted]
    assert ledger.show(unknown)["operation_status"] == "unknown"


def test_external_practice_run_does_not_retire_same_day_unknown_submit(tmp_path):
    ledger = Ledger(tmp_path)
    context = _context(mode="practice")
    original = _unknown_submit(ledger, context, marker=0, day=0)
    declaration = ledger.new_run(
        context,
        "A reset was performed outside this CLI.",
        external_reset=True,
    )
    assert declaration["external_reset"] is True
    assert ledger.show(original)["operation_status"] == "unknown"

    with pytest.raises(CliError) as error:
        ledger.intent(context, "submit", _submit(marker=1, day=0))
    assert error.value.code == "UNKNOWN_OUTCOME_HOLD"
    assert error.value.details["required_ack_ids"] == [original]


def test_corrupt_ledger_is_not_auto_erased_or_treated_as_empty(tmp_path):
    ledger = Ledger(tmp_path)
    context = _context()
    operation_id = _unknown_submit(ledger, context)
    database = ledger.db_path
    corrupted = b"not a sqlite database; preserve this evidence"
    database.write_bytes(corrupted)

    with pytest.raises(CliError) as error:
        Ledger(tmp_path).intent(context, "submit", _submit(marker=9))
    assert error.value.code == "JOURNAL_CORRUPT"
    assert database.read_bytes() == corrupted
    assert operation_id

