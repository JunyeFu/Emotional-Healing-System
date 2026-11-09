"""Versioned Williams allocation uses synthetic seeds and temporary stores only."""
from dataclasses import asdict, replace
import json
from pathlib import Path
import sqlite3

import pytest
import jsonschema

from srp_randomization.adapters import SnapshotGateEvidenceVerifier
from srp_randomization.errors import RandomizationError
from srp_randomization.generator import generate_list, verify_plan
from srp_randomization.io import load_plan, write_plan
from srp_randomization.models import AllocationRequest, GateEvidence
from srp_randomization.store import RandomizationStore
from srp_randomization.williams_v2 import generate_williams_list


SEED = b'SYNTHETIC-WILLIAMS-V2-SEED'


def plan(count=30):
    return generate_williams_list(('unstratified',), count, SEED, block_sizes=(8, 16))


def request(index):
    reservation = f'RSV-SYNTHETIC-{index}'
    req = AllocationRequest(f'REQ-SYNTHETIC-{index}', 'stage_1', 'unstratified', reservation, '2.0')
    gates = tuple(GateEvidence(gate, reservation, 'SYNTHETIC-' + gate, True)
                  for gate in ('eligibility', 'device_readiness', 'dedup_reservation'))
    return req, gates


def test_round_trip_partial_prefix_and_actual_probabilities(tmp_path):
    short, long = plan(30), plan(68)
    assert short.records == long.records[:30]
    assert {r.arm for r in long.records} == {'fixed_open_loop', 'native_bounded_adaptive'}
    for row in long.records:
        assert row.arm_behavior_probability * row.order_probability_given_arm == pytest.approx(row.joint_cell_probability)
        assert row.sequence_step_probabilities == (row.order_probability_given_arm, 1.0, 1.0, 1.0)
    verify_plan(short)
    path = tmp_path / 'candidate.json'
    write_plan(short, path)
    assert load_plan(path) == short
    with pytest.raises(RandomizationError, match='LIST_FILE_ALREADY_EXISTS'):
        write_plan(short, path)


def test_probability_and_order_witness_are_independently_checked():
    original = plan()
    for bad in (replace(original.records[0], arm_behavior_probability=.99),
                replace(original.records[0], joint_cell_probability=.99),
                replace(original.records[0], order_id=5)):
        modified = replace(original, records=(bad, *original.records[1:]))
        # Re-signing must not hide incorrect scientific probability semantics.
        modified = replace(modified, list_hash=modified.calculate_hash())
        with pytest.raises(RandomizationError):
            verify_plan(modified)


def test_old_database_keeps_legacy_rows_and_adds_new_version(tmp_path):
    store = RandomizationStore(tmp_path / 'allocation.sqlite', evidence_verifier=SnapshotGateEvidenceVerifier())
    legacy = generate_list('stage_1', ('unstratified',), 1, SEED)
    store.import_list(legacy, actor_role='custodian')
    with sqlite3.connect(store.database_path) as connection:
        old_rows = connection.execute('SELECT * FROM allocation_records').fetchall()
        # Exercise migration from the previously shipped physical schema.
        connection.execute('ALTER TABLE allocation_records DROP COLUMN allocation_metadata')
        connection.execute('ALTER TABLE randomization_lists DROP COLUMN list_metadata')
    store.import_list(plan(), actor_role='custodian')
    with sqlite3.connect(store.database_path) as connection:
        assert connection.execute('SELECT * FROM allocation_records WHERE list_hash=?', (legacy.list_hash,)).fetchall() == old_rows
    assert store.verify_audit_chain(actor_role='auditor').valid
    with pytest.raises(RandomizationError, match='RANDOMIZATION_VERSION_REQUIRED'):
        store.audit_balance('stage_1', 'unstratified', actor_role='auditor')


def test_reveal_idempotence_tail_and_outcomes_do_not_change_future_assignment(tmp_path):
    stores = [RandomizationStore(tmp_path / f'candidate-{i}.sqlite',
              evidence_verifier=SnapshotGateEvidenceVerifier()) for i in range(2)]
    candidate = plan(17)
    for store in stores:
        store.import_list(candidate, actor_role='custodian')
    for index, row in enumerate(candidate.records, 1):
        req, gates = request(index)
        a, b = [s.allocate_and_reveal(req, gates, actor_role='allocator') for s in stores]
        assert a == b
        assert a.arm == row.arm and a.joint_cell_probability == row.joint_cell_probability
        assert a.sequence_step_probabilities == row.sequence_step_probabilities
        assert stores[0].allocate_and_reveal(req, gates, actor_role='allocator') == a
        stores[0].record_outcome(candidate.list_hash, index, 'ABORTED', actor_role='auditor')
    req, gates = request(18)
    with pytest.raises(RandomizationError, match='LIST_EXHAUSTED'):
        stores[0].allocate_and_reveal(req, gates, actor_role='allocator')
    audit = stores[0].audit_balance('stage_1', 'unstratified', actor_role='auditor', randomization_version='2.0')
    assert audit.assigned_count == audit.incomplete_count == 17
    assert audit.complete_count == 0 and not audit.balanced_by_assignment


def test_stored_probability_tampering_is_rejected(tmp_path):
    store = RandomizationStore(tmp_path / 'candidate.sqlite', evidence_verifier=SnapshotGateEvidenceVerifier())
    store.import_list(plan(), actor_role='custodian')
    with sqlite3.connect(store.database_path) as connection:
        raw = connection.execute('SELECT allocation_metadata FROM allocation_records WHERE allocation_index=1').fetchone()[0]
        witness = json.loads(raw); witness['joint_cell_probability'] = .99
        connection.execute('UPDATE allocation_records SET allocation_metadata=? WHERE allocation_index=1', (json.dumps(witness),))
    req, gates = request(1)
    with pytest.raises(RandomizationError):
        store.allocate_and_reveal(req, gates, actor_role='allocator')


@pytest.mark.parametrize('size', [8, 16])
def test_complete_block_balance_counts_assignments_even_when_all_abort(tmp_path, size):
    candidate = generate_williams_list(('unstratified',), size, SEED, block_sizes=(size,))
    store = RandomizationStore(tmp_path / 'candidate.sqlite', evidence_verifier=SnapshotGateEvidenceVerifier())
    store.import_list(candidate, actor_role='custodian')
    for index in range(1, size + 1):
        req, gates = request(index)
        store.allocate_and_reveal(req, gates, actor_role='allocator')
        store.record_outcome(candidate.list_hash, index, 'ABORTED', actor_role='auditor')
    audit = store.audit_balance('stage_1', 'unstratified', actor_role='auditor', randomization_version='2.0')
    assert audit.balanced_by_assignment and audit.complete_count == 0
    assert set(audit.arm_counts.values()) == {size // 2}


def test_new_receipt_uses_own_schema_and_cannot_misstate_legacy_policy(tmp_path):
    store = RandomizationStore(tmp_path / 'candidate.sqlite', evidence_verifier=SnapshotGateEvidenceVerifier())
    store.import_list(plan(), actor_role='custodian')
    req, gates = request(1)
    receipt = store.allocate_and_reveal(req, gates, actor_role='allocator')
    payload = json.loads(json.dumps(asdict(receipt)))
    schemas = Path(__file__).resolve().parents[2] / 'randomization/contracts'
    jsonschema.Draft202012Validator(json.loads((schemas / 'allocation-receipt-v2.schema.json').read_text())).validate(payload)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.Draft202012Validator(json.loads((schemas / 'allocation-receipt-v1.schema.json').read_text())).validate(payload)
    assignment = receipt.to_assignment_bundle('S-SYNTHETIC-V2', 1)
    assert not assignment.policy_decisions
    assert assignment.allocation_metadata['joint_cell_probability'] == receipt.joint_cell_probability
    with pytest.raises(RandomizationError, match='RUNTIME_CONTRACT_UPGRADE_REQUIRED'):
        store.validate_assignment({'schema_version': '2.2', 'randomization_list_hash': receipt.randomization_list_hash,
                                   'allocation_index': receipt.allocation_index}, assignment)


def test_json_mathematical_integers_have_one_canonical_v2_representation(tmp_path):
    original = plan(8)
    payload = original.to_dict()
    payload['block_sizes'] = [float(size) for size in payload['block_sizes']]
    for row in payload['records']:
        for key in ('allocation_index', 'block', 'block_size', 'order_id', 'remaining_cells_before'):
            row[key] = float(row[key])
    path = tmp_path / 'mathematical-integers.json'
    path.write_text(json.dumps(payload), encoding='utf-8')
    assert load_plan(path) == original
