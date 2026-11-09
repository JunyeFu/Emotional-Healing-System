"""Pre-measurement precedes the new candidate reveal; all identities are synthetic."""
from dataclasses import asdict, replace
import json
from pathlib import Path
import sqlite3

import jsonschema
import pytest

from srp_randomization import (
    AllocationRequest, CurrentGateEvidenceVerifier, GateEvidence, RandomizationError,
    RandomizationStore, SnapshotGateEvidenceVerifier, generate_williams_list, load_plan,
    verify_plan, write_plan,
)


GATES = ('eligibility', 'device_readiness', 'dedup_reservation', 'pre_measurement')


def candidate(version='2.1', count=16):
    return generate_williams_list(('unstratified',), count,
                                  b'SYNTHETIC-PRE-MEASUREMENT-ONLY',
                                  block_sizes=(8, 16), randomization_version=version)


def request(index=1, version='2.1'):
    reservation = f'RSV-SYNTHETIC-PRE-{index}'
    req = AllocationRequest(f'REQ-SYNTHETIC-PRE-{index}', 'stage_1', 'unstratified',
                            reservation, version)
    evidence = tuple(GateEvidence(gate, reservation, f'SYNTHETIC-{gate}-{index}', True)
                     for gate in GATES)
    return req, evidence


def store_at(tmp_path):
    store = RandomizationStore(tmp_path / 'candidate.sqlite',
                               evidence_verifier=SnapshotGateEvidenceVerifier())
    store.import_list(candidate(), actor_role='custodian')
    return store


def test_versioned_plan_round_trip_and_legacy_domain_are_separate(tmp_path):
    current, old = candidate(), candidate('2.0')
    assert current.schema_version == current.randomization_version == '2.1'
    assert current.seed_commitment != old.seed_commitment
    assert current.records == candidate(count=40).records[:16]
    verify_plan(current)
    path = tmp_path / 'candidate.json'
    write_plan(current, path)
    assert load_plan(path) == current
    with pytest.raises(RandomizationError, match='RANDOMIZATION_VERSION_UNSUPPORTED'):
        candidate('2.2')


@pytest.mark.parametrize('failure', ['missing', 'rejected', 'wrong_reservation', 'empty'])
def test_pre_measurement_failure_cannot_consume_or_reveal_allocation(tmp_path, failure):
    store = store_at(tmp_path)
    req, evidence = request()
    pre = evidence[-1]
    if failure == 'missing':
        evidence = evidence[:-1]
    else:
        updates = {'rejected': {'passed': False},
                   'wrong_reservation': {'reservation_id': 'OTHER'},
                   'empty': {'evidence_id': ''}}
        evidence = (*evidence[:-1], replace(pre, **updates[failure]))
    with pytest.raises(RandomizationError):
        store.allocate_and_reveal(req, evidence, actor_role='allocator')
    with sqlite3.connect(store.database_path) as connection:
        assert connection.execute('SELECT COUNT(*) FROM allocation_records WHERE request_id IS NOT NULL').fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM audit_events WHERE event_type='ASSIGNMENT_REVEALED'").fetchone()[0] == 0


def test_current_receipt_is_checked_before_reveal_and_survives_reopen(tmp_path):
    store = store_at(tmp_path)
    checked = []

    def current(req, item):
        with sqlite3.connect(store.database_path) as connection:
            assert connection.execute('SELECT COUNT(*) FROM allocation_records WHERE request_id IS NOT NULL').fetchone()[0] == 0
        checked.append(item.gate)
        return item.reservation_id == req.reservation_id

    store.evidence_verifier = CurrentGateEvidenceVerifier({gate: current for gate in GATES})
    req, evidence = request()
    receipt = store.allocate_and_reveal(req, evidence, actor_role='allocator')
    assert checked == list(GATES)
    assert receipt.pre_measurement_receipt_id == evidence[-1].evidence_id
    assert not store.formal_capable
    reopened = RandomizationStore(store.database_path, evidence_verifier=SnapshotGateEvidenceVerifier())
    assert reopened.allocate_and_reveal(req, evidence, actor_role='allocator') == receipt
    with pytest.raises(RandomizationError, match='REQUEST_ID_CONFLICT'):
        reopened.allocate_and_reveal(req, (*evidence[:-1], replace(evidence[-1], evidence_id='OTHER')),
                                     actor_role='allocator')
    assert reopened.verify_audit_chain(actor_role='auditor').valid
    bundle = receipt.to_assignment_bundle('S-SYNTHETIC-PRE', 1)
    assert bundle.pre_measurement_receipt_id == receipt.pre_measurement_receipt_id
    assert not bundle.policy_decisions
    schemas = Path(__file__).resolve().parents[2] / 'randomization/contracts'
    payload = json.loads(json.dumps(asdict(receipt)))
    schema = json.loads((schemas / 'allocation-receipt-v2.1.schema.json').read_text())
    jsonschema.Draft202012Validator(schema).validate(payload)
    del payload['pre_measurement_receipt_id']
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.Draft202012Validator(schema).validate(payload)


@pytest.mark.parametrize('validators_missing', [True, False])
def test_pre_receipt_cannot_be_an_unchecked_or_invalid_current_assertion(tmp_path, validators_missing):
    store = store_at(tmp_path)
    validators = {gate: lambda req, item: True for gate in GATES[:-1]}
    if not validators_missing:
        validators['pre_measurement'] = lambda req, item: False
    store.evidence_verifier = CurrentGateEvidenceVerifier(validators)
    req, evidence = request()
    with pytest.raises(RandomizationError, match='GATE_CURRENT_VERIFIER_MISSING|GATE_NO_LONGER_VALID'):
        store.allocate_and_reveal(req, evidence, actor_role='allocator')
    # Failed check leaves the same first allocation available to valid evidence.
    store.evidence_verifier = SnapshotGateEvidenceVerifier()
    assert store.allocate_and_reveal(req, evidence, actor_role='allocator').allocation_index == 1


def test_new_receipt_is_bound_to_future_runtime_and_pre_ref(tmp_path):
    store = store_at(tmp_path)
    req, evidence = request()
    receipt = store.allocate_and_reveal(req, evidence, actor_role='allocator')
    bundle = receipt.to_assignment_bundle('S-SYNTHETIC-PRE', 1)
    manifest = dict(schema_version='2.4', randomization_list_hash=receipt.randomization_list_hash,
                    allocation_index=receipt.allocation_index, study_stage='stage_1',
                    randomization_stratum='unstratified', randomization_block=receipt.block,
                    assignment_arm=receipt.arm, randomization_version='2.1',
                    cue_mode={'fixed_open_loop': 'abstract_pacer', 'native_bounded_adaptive': 'scene_native'}[receipt.arm],
                    weather_sequence=list(receipt.weather_sequence),
                    pre_measurement_receipt_id=receipt.pre_measurement_receipt_id)
    assert store.validate_assignment(manifest, bundle) == receipt.evidence_id
    with pytest.raises(RandomizationError, match='RUNTIME_CONTRACT_UPGRADE_REQUIRED'):
        store.validate_assignment({**manifest, 'schema_version': '2.3'}, bundle)
    with pytest.raises(RandomizationError, match='PRE_MEASUREMENT_RECEIPT_MISMATCH'):
        store.validate_assignment({**manifest, 'pre_measurement_receipt_id': 'OTHER'}, bundle)
    with pytest.raises(RandomizationError, match='PRE_MEASUREMENT_RECEIPT_MISMATCH'):
        store.validate_assignment(manifest, replace(bundle, pre_measurement_receipt_id='OTHER'))


def test_old_assigned_rows_and_receipts_keep_three_gate_scope(tmp_path):
    store = RandomizationStore(tmp_path / 'candidate.sqlite', evidence_verifier=SnapshotGateEvidenceVerifier())
    old = candidate('2.0')
    store.import_list(old, actor_role='custodian')
    req, evidence = request(version='2.0')
    receipt = store.allocate_and_reveal(req, evidence[:-1], actor_role='allocator')
    with sqlite3.connect(store.database_path) as connection:
        rows_before = connection.execute('SELECT * FROM allocation_records WHERE list_hash=?', (old.list_hash,)).fetchall()
        events_before = connection.execute('SELECT * FROM audit_events').fetchall()
    store.import_list(candidate(), actor_role='custodian')
    assert store.verify_audit_chain(actor_role='auditor').valid
    with sqlite3.connect(store.database_path) as connection:
        assert connection.execute('SELECT * FROM allocation_records WHERE list_hash=?', (old.list_hash,)).fetchall() == rows_before
        assert connection.execute('SELECT * FROM audit_events ORDER BY sequence LIMIT ?', (len(events_before),)).fetchall() == events_before
    assert store.allocate_and_reveal(req, evidence[:-1], actor_role='allocator') == receipt
    assert 'pre_measurement_receipt_id' not in asdict(receipt)
    assert 'pre_measurement_receipt_id' not in asdict(receipt.to_assignment_bundle('OLD', 1))
