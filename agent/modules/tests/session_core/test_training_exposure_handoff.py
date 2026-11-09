"""Real G-02 storage with synthetic identities: legacy conflict and new handoff."""
from pathlib import Path
import sys
import sqlite3

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'data-governance'))
from srp_governance.registry import DedupRegistry, Stage
from srp_governance.errors import GovernanceError
from srp_session_core import SessionCore, OperatorRequest
from srp_session_core.gates import RuntimeDependencies, CallableExposureGate
from srp_session_core.models import SessionStatus
from srp_session_core.errors import SessionCoreError


def test_pre_teaching_exposure_blocks_exit_reentry_but_cannot_be_marked_again_at_core_start(
    tmp_path, manifest_factory, assignment_factory
):
    registry = DedupRegistry(database_path=tmp_path / 'synthetic.sqlite',
                             key_provider=lambda: b'T' * 32,
                             allowed_actors={'data-admin'})
    identity = '+8613912345678'  # Same explicitly synthetic value as G-02 tests.
    reserved = registry.check_and_reserve(identity, Stage.LEVEL_C, 'data-admin')
    assert reserved.allowed

    def mark(manifest, assignment):
        registry.mark_exposed(assignment.reservation_id, 'data-admin')
        return 'SYNTHETIC-G02-EXPOSURE'

    deps = RuntimeDependencies.development()
    deps.exposure_gate = CallableExposureGate(mark)
    manifest = manifest_factory()
    assignment = assignment_factory(manifest, reservation_id=reserved.reservation_id)
    core = SessionCore(dependencies=deps)
    core.prepare(manifest, assignment, 0)

    registry.mark_exposed(reserved.reservation_id, 'data-admin')  # Before teaching.
    blocked = registry.check_and_reserve(identity, Stage.STAGE_1, 'data-admin')
    assert not blocked.allowed and blocked.reason_code == 'PRIOR_EXPOSURE'
    with pytest.raises(GovernanceError, match='INVALID_STATE_TRANSITION'):
        registry.release_before_exposure(reserved.reservation_id, 'PRE_CORE_EXIT', 'data-admin')

    update = core.apply_operator_request(OperatorRequest('synthetic-start', 'start'), 1)
    assert update.snapshot.status is SessionStatus.PREPARED
    assert update.audit_records[-1].reason_code == 'EXPOSURE_GATE_FAILED'


def test_training_exposure_is_recorded_once_and_consumed_at_core_start(
    tmp_path, manifest_factory, assignment_factory
):
    from srp_session_core.gates import G02ExposureGate

    registry = DedupRegistry(database_path=tmp_path / 'training.sqlite',
                             key_provider=lambda: b'T' * 32,
                             allowed_actors={'data-admin'})
    reserved = registry.check_and_reserve('+8613912345678', Stage.STAGE_1, 'data-admin')
    manifest = manifest_factory()
    assignment = assignment_factory(manifest, reservation_id=reserved.reservation_id)
    deps = RuntimeDependencies.development()
    deps.exposure_gate = G02ExposureGate(registry, 'data-admin')
    core = SessionCore(dependencies=deps)
    core.prepare(manifest, assignment, 0)

    training = core.record_condition_training_exposure('SYNTHETIC-TRAINING-01', 1)
    assert training.snapshot.status is SessionStatus.PREPARED
    assert training.session_events[0].event_type == 'condition_training_exposed'
    receipt = training.gate_receipts[0]
    start = core.apply_operator_request(OperatorRequest('synthetic-start', 'start'), 2)
    assert start.snapshot.status is SessionStatus.RUNNING
    assert start.gate_receipts == (receipt,)
    with sqlite3.connect(registry.database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM audit_events WHERE event_type='MARK_EXPOSED'").fetchone()[0] == 1
    assert not registry.check_and_reserve('+8613912345678', Stage.STAGE_3, 'data-admin').allowed


@pytest.fixture
def training_context(tmp_path, manifest_factory, assignment_factory):
    from srp_session_core.gates import G02ExposureGate
    registry = DedupRegistry(database_path=tmp_path / 'training.sqlite',
                             key_provider=lambda: b'T' * 32, allowed_actors={'data-admin'})
    reserved = registry.check_and_reserve('+8613912345678', Stage.STAGE_1, 'data-admin')
    manifest = manifest_factory()
    assignment = assignment_factory(manifest, reservation_id=reserved.reservation_id)
    deps = RuntimeDependencies.development()
    deps.exposure_gate = G02ExposureGate(registry, 'data-admin')
    core = SessionCore(dependencies=deps)
    core.prepare(manifest, assignment, 0)
    return registry, assignment, deps, core


def test_training_gate_cannot_be_skipped(training_context):
    registry, _, _, core = training_context
    update = core.apply_operator_request(OperatorRequest('premature-start', 'start'), 1)
    assert update.snapshot.status is SessionStatus.PREPARED
    assert update.audit_records[-1].reason_code == 'TRAINING_EXPOSURE_REQUIRED'
    with sqlite3.connect(registry.database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM audit_events WHERE event_type='MARK_EXPOSED'").fetchone()[0] == 0


def test_duplicate_training_and_exit_do_not_release_exposure(training_context):
    registry, _, _, core = training_context
    core.record_condition_training_exposure('SYNTHETIC-TRAINING-01', 1)
    with pytest.raises(SessionCoreError, match='TRAINING_EXPOSURE_ALREADY_RECORDED'):
        core.record_condition_training_exposure('SYNTHETIC-TRAINING-01', 2)
    assert core.finish('PRE_CORE_EXIT', 3).status is SessionStatus.ABORTED
    assert not registry.check_and_reserve('+8613912345678', Stage.STAGE_3, 'data-admin').allowed
    with sqlite3.connect(registry.database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM audit_events WHERE event_type='MARK_EXPOSED'").fetchone()[0] == 1


def test_withdrawn_exposure_cannot_start(training_context):
    registry, assignment, _, core = training_context
    core.record_condition_training_exposure('SYNTHETIC-TRAINING-01', 1)
    registry.mark_withdrawn_after_exposure(assignment.reservation_id, 'data-admin')
    update = core.apply_operator_request(OperatorRequest('withdrawn-start', 'start'), 2)
    assert update.snapshot.status is SessionStatus.PREPARED
    assert update.audit_records[-1].reason_code == 'TRAINING_EXPOSURE_EXPOSURE_RECEIPT_INVALID'


def test_registry_receipt_is_bound_to_reservation_stage_and_authorized_actor(training_context):
    registry, assignment, _, _ = training_context
    with pytest.raises(GovernanceError, match='RESERVATION_STAGE_MISMATCH'):
        registry.mark_exposed_with_receipt(assignment.reservation_id, 'data-admin', expected_stage='stage_3')
    event_id = registry.mark_exposed_with_receipt(assignment.reservation_id, 'data-admin', expected_stage='stage_1')
    registry.validate_exposure_receipt(assignment.reservation_id, event_id, 'data-admin', expected_stage='stage_1')
    for reservation_id, receipt, stage in (
        (assignment.reservation_id, 'AUD-OTHER', 'stage_1'),
        ('RSV-OTHER', event_id, 'stage_1'),
        (assignment.reservation_id, event_id, 'stage_3'),
    ):
        with pytest.raises(GovernanceError, match='EXPOSURE_RECEIPT_INVALID'):
            registry.validate_exposure_receipt(reservation_id, receipt, 'data-admin', expected_stage=stage)
    with pytest.raises(GovernanceError):
        registry.validate_exposure_receipt(assignment.reservation_id, event_id, 'unapproved', expected_stage='stage_1')
