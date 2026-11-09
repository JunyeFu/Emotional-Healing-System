"""Durable teaching exposure and read-only replay using synthetic identities."""
from dataclasses import replace
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'data-governance'))
from srp_governance.registry import DedupRegistry, Stage
from srp_session_core import SessionCore, RuntimeDependencies, OperatorRequest
from srp_session_core.gates import G02ExposureGate
from srp_session_core.models import SessionStatus
from srp_session_store import DurableManifestStore, RecordingSessionCore, ReplayReader, SessionReplayer
from srp_session_store import StoreError
import pytest


def test_durable_training_and_core_start_replay_without_repeating_g02(
    tmp_path, manifest_factory, assignment_factory, monkeypatch
):
    registry = DedupRegistry(database_path=tmp_path / 'governance' / 'test.sqlite',
                             key_provider=lambda: b'T' * 32, allowed_actors={'data-admin'})
    reserved = registry.check_and_reserve('+8613912345678', Stage.STAGE_1, 'data-admin')
    manifest = manifest_factory()
    assignment = replace(assignment_factory(manifest), reservation_id=reserved.reservation_id)
    store = DurableManifestStore.development(tmp_path / 'sessions')
    deps = RuntimeDependencies.development()
    deps.manifest_store = store
    deps.exposure_gate = G02ExposureGate(registry, 'data-admin')
    core = RecordingSessionCore(SessionCore(dependencies=deps), store)
    prepared = core.prepare(manifest, assignment, 0)
    assert prepared.session_events[0].payload['condition_training_exposure_required']
    assert core.apply_operator_request(OperatorRequest('too-early', 'start'), 1).snapshot.status is SessionStatus.PREPARED
    training = core.record_condition_training_exposure('SYNTHETIC-TRAINING-01', 2)
    started = core.apply_operator_request(OperatorRequest('start-after-teaching', 'start'), 3)
    assert started.gate_receipts == training.gate_receipts
    summary = core.finish('SYNTHETIC_DONE', 4)
    store.archive.seal(summary, 4)
    store.archive.close()
    reader = ReplayReader.open(tmp_path / 'sessions', manifest['session_id'])
    events = [r['payload'] for r in reader.iter_l1() if r['record_type'] == 'session_event']
    assert len([e for e in events if e['event_type'] == 'condition_training_exposed']) == 1

    def no_external_call(*args, **kwargs):
        raise AssertionError('Replay must not call G-02')
    monkeypatch.setattr(DedupRegistry, 'mark_exposed_with_receipt', no_external_call)
    monkeypatch.setattr(DedupRegistry, 'validate_exposure_receipt', no_external_call)
    report = SessionReplayer(reader).replay_core()
    assert report.valid and report.operation_count == 5
    with sqlite3.connect(registry.database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM audit_events WHERE event_type='MARK_EXPOSED'").fetchone()[0] == 1


@pytest.mark.parametrize('failure_type', ['operation_begin', 'operation_commit'])
def test_failed_training_commit_cannot_return_a_display_permission_or_start_core(
    tmp_path, manifest_factory, assignment_factory, monkeypatch, failure_type
):
    registry = DedupRegistry(database_path=tmp_path / 'governance' / 'test.sqlite',
                             key_provider=lambda: b'T' * 32, allowed_actors={'data-admin'})
    reserved = registry.check_and_reserve('+8613912345678', Stage.STAGE_1, 'data-admin')
    manifest = manifest_factory()
    assignment = replace(assignment_factory(manifest), reservation_id=reserved.reservation_id)
    store = DurableManifestStore.development(tmp_path / 'sessions')
    deps = RuntimeDependencies.development()
    deps.manifest_store = store
    deps.exposure_gate = G02ExposureGate(registry, 'data-admin')
    core = RecordingSessionCore(SessionCore(dependencies=deps), store)
    core.prepare(manifest, assignment, 0)
    append = store.archive.append_l1

    def fail_commit(record_type, payload, now_ns):
        if record_type == failure_type and payload['method'] == 'record_condition_training_exposure':
            raise StoreError('SYNTHETIC_APPEND_FAILURE')
        return append(record_type, payload, now_ns)

    monkeypatch.setattr(store.archive, 'append_l1', fail_commit)
    with pytest.raises(StoreError, match='TRAINING_EXPOSURE_NOT_COMMITTED'):
        core.record_condition_training_exposure('SYNTHETIC-TRAINING-01', 1)
    assert core.snapshot().status is SessionStatus.ABORTED
    with sqlite3.connect(registry.database_path) as connection:
        expected = 1 if failure_type == 'operation_commit' else 0
        assert connection.execute("SELECT COUNT(*) FROM audit_events WHERE event_type='MARK_EXPOSED'").fetchone()[0] == expected
    store.archive.close()


def test_replay_preserves_withdrawal_rejection(tmp_path, manifest_factory, assignment_factory):
    registry = DedupRegistry(database_path=tmp_path / 'governance' / 'test.sqlite',
                             key_provider=lambda: b'T' * 32, allowed_actors={'data-admin'})
    reserved = registry.check_and_reserve('+8613912345678', Stage.STAGE_1, 'data-admin')
    manifest = manifest_factory()
    assignment = replace(assignment_factory(manifest), reservation_id=reserved.reservation_id)
    store = DurableManifestStore.development(tmp_path / 'sessions')
    deps = RuntimeDependencies.development()
    deps.manifest_store = store
    deps.exposure_gate = G02ExposureGate(registry, 'data-admin')
    core = RecordingSessionCore(SessionCore(dependencies=deps), store)
    core.prepare(manifest, assignment, 0)
    core.record_condition_training_exposure('SYNTHETIC-TRAINING-01', 1)
    registry.mark_withdrawn_after_exposure(reserved.reservation_id, 'data-admin')
    rejected = core.apply_operator_request(OperatorRequest('withdrawn-start', 'start'), 2)
    assert rejected.audit_records[-1].reason_code == 'TRAINING_EXPOSURE_EXPOSURE_RECEIPT_INVALID'
    summary = core.finish('WITHDRAWN', 3)
    store.archive.seal(summary, 3)
    store.archive.close()
    reader = ReplayReader.open(tmp_path / 'sessions', manifest['session_id'])
    assert SessionReplayer(reader).replay_core().valid
