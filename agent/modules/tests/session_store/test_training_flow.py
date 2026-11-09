"""Synthetic text-preview teaching is not a rendered or human teaching acceptance."""
from copy import deepcopy
import asyncio
import json
from pathlib import Path
import sys

import pytest

for directory in ('randomization', 'data-governance'):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / directory))
from srp_governance.registry import DedupRegistry, Stage
from srp_randomization import AllocationRequest, GateEvidence, RandomizationStore, SnapshotGateEvidenceVerifier, generate_williams_list
from srp_randomization.gate import X01AssignmentGate
from srp_session_core import OperatorRequest, RuntimeDependencies, SessionCore
from srp_session_core.errors import SessionCoreError
from srp_session_core.gates import G02ExposureGate
from srp_session_core.models import SessionStatus
from srp_session_core.transport import ControlServer, SessionRuntimeHost
from srp_session_store import DurableManifestStore, RecordingSessionCore, ReplayReader, SessionReplayer
from srp_session_store.errors import StoreError


MATERIAL = Path(__file__).resolve().parents[3] / 'tasks/U12-03/outputs/teaching-v2-candidate.json'


@pytest.fixture(params=['fixed_open_loop', 'native_bounded_adaptive'])
def preview(request, tmp_path, manifest_factory):
    registry = DedupRegistry(database_path=tmp_path / 'g02.sqlite', key_provider=lambda: b'T' * 32,
                             allowed_actors={'data-admin'})
    reserved = registry.check_and_reserve('+8613912345678', Stage.STAGE_1, 'data-admin')
    plan = generate_williams_list(('unstratified',), 8, b'SYNTHETIC-TRAINING-FLOW-SEED',
                                  block_sizes=(8,), randomization_version='2.1')
    store = RandomizationStore(tmp_path / 'x01.sqlite', evidence_verifier=SnapshotGateEvidenceVerifier())
    store.import_list(plan, actor_role='custodian')
    wanted = next(row for row in plan.records if row.arm == request.param)
    for row in plan.records[:wanted.allocation_index]:
        reservation = reserved.reservation_id if row == wanted else f'RSV-SYNTHETIC-FILL-{row.allocation_index}'
        req = AllocationRequest(f'SYNTHETIC-REQ-{row.allocation_index}', 'stage_1', 'unstratified', reservation, '2.1')
        evidence = tuple(GateEvidence(gate, reservation, f'SYNTHETIC-{gate}-{row.allocation_index}', True)
                         for gate in ('eligibility', 'device_readiness', 'dedup_reservation', 'pre_measurement'))
        receipt = store.allocate_and_reveal(req, evidence, actor_role='allocator')
    manifest = manifest_factory(schema_version='2.2')
    manifest.update(schema_version='2.4', randomization_version='2.1', assignment_arm=receipt.arm,
                    cue_mode='abstract_pacer' if receipt.arm == 'fixed_open_loop' else 'scene_native',
                    allocation_index=receipt.allocation_index, randomization_stratum=receipt.stratum,
                    randomization_block=receipt.block, randomization_list_hash=receipt.randomization_list_hash,
                    weather_sequence=list(receipt.weather_sequence),
                    pre_measurement_receipt_id=receipt.pre_measurement_receipt_id)
    archive = DurableManifestStore.development(tmp_path / 'sessions')
    deps = RuntimeDependencies.development()
    deps.assignment_gate = X01AssignmentGate(store)
    deps.exposure_gate = G02ExposureGate(registry, 'data-admin')
    deps.manifest_store = archive
    core = RecordingSessionCore(SessionCore(dependencies=deps), archive)
    prepared = core.prepare(manifest, receipt.to_assignment_bundle(manifest['session_id'], 0), 0)
    ack(core, prepared.control_events[0], 0)
    yield core, archive, json.loads(MATERIAL.read_text(encoding='utf-8')), manifest
    archive.archive.close()


def ack(core, event, now):
    return core.confirm_delivery(dict(schema_version='2.4', message_type='ack',
        session_id=event['session_id'], event_id=event['event_id'], received_monotonic_ns=now,
        applied_monotonic_ns=now, unity_frame=1, result='applied', error_code=None), now)


def receipt(event, now):
    payload = event['payload']
    return dict(schema_version='2.4', message_type='training_receipt',
                receipt_id='SYNTHETIC-' + event['event_id'], session_id=event['session_id'],
                event_id=event['event_id'], material_version=payload['material_version'],
                block_index=payload['block_index'], kind='completed' if payload['action'] == 'complete' else 'presented',
                unity_frame=payload['block_index'] + 2, rendered_monotonic_ns=now, evidence_mode='synthetic')


def begin(preview):
    core, _, material, _ = preview
    first = core.begin_condition_training(material, 1).control_events[0]
    ack(core, first, 1)
    return first


def test_preview_budget_and_receipts_gate_core_then_replay_without_external_calls(preview, tmp_path, monkeypatch):
    core, archive, material, manifest = preview
    first = begin(preview)
    assert first['payload']['presentation_scope'] == 'text_plan_preview'
    assert first['payload']['body'] == material['common_instruction'] + '\n' + material['conditions'][manifest['assignment_arm']]['intro']
    denied = core.apply_operator_request(OperatorRequest('SYNTHETIC-EARLY', 'start'), 1)
    assert denied.audit_records[-1].reason_code == 'TRAINING_COMPLETION_REQUIRED'
    core.confirm_delivery(receipt(first, 2), 2)
    order = []
    for index in range(7):
        progress = core.training_progress()
        order.append(progress['block_id'])
        deadline = progress['next_deadline_ns']
        event = core.advance_condition_training(deadline).control_events[0]
        ack(core, event, deadline)
        if index < 6:
            core.confirm_delivery(receipt(event, deadline), deadline)
    assert order == ['intro', *manifest['weather_sequence'], 'unavailable', 'recap']
    assert deadline == 180_000_000_002
    assert not core.training_progress()['completed']  # The complete command's ACK is not completion.
    completed = core.confirm_delivery(receipt(event, deadline), deadline)
    assert completed.session_events[-1].event_type == 'condition_training_completed'
    assert completed.session_events[-1].payload['evidence_mode'] == 'synthetic'
    assert completed.session_events[-1].payload['presentation_scope'] == 'text_plan_preview'
    start = core.apply_operator_request(OperatorRequest('SYNTHETIC-START', 'start'), deadline + 1)
    assert start.snapshot.status is SessionStatus.RUNNING
    final = core.advance(deadline + 800_000_000_001).control_events[-1]
    ack(core, final, deadline + 800_000_000_001)
    summary = core.finish('SYNTHETIC_DONE', deadline + 800_000_000_002)
    archive.archive.seal(summary, deadline + 800_000_000_002)
    archive.archive.close()
    monkeypatch.setattr(RandomizationStore, 'validate_assignment', lambda *args: pytest.fail('Replay queried X-01'))
    monkeypatch.setattr(DedupRegistry, 'validate_exposure_receipt', lambda *args: pytest.fail('Replay queried G-02'))
    reader = ReplayReader.open(tmp_path / 'sessions', manifest['session_id'])
    assert SessionReplayer(reader).replay_core().valid


def test_exposure_alone_and_ack_alone_do_not_complete_preview(preview):
    core, _, material, _ = preview
    core.record_condition_training_exposure(material['material_version'], 1)
    assert core.apply_operator_request(OperatorRequest('SYNTHETIC-EXPOSED', 'start'), 1).audit_records[-1].reason_code == 'TRAINING_COMPLETION_REQUIRED'
    first = core.begin_condition_training(material, 2).control_events[0]
    ack(core, first, 2)
    assert core.advance_condition_training(180_000_000_002).control_events == ()
    assert core.training_progress()['first_presented_ns'] is None
    assert not core.training_progress()['completed']
    assert len([e for e in core.core.session_event_log if e.event_type == 'condition_training_exposed']) == 1


@pytest.mark.parametrize('change', [{'material_version': 'OTHER'}, {'block_index': 1}, {'kind': 'completed'}])
def test_wrong_display_receipt_cannot_start_clock(preview, change):
    core, _, _, _ = preview
    first = begin(preview)
    bad = {**receipt(first, 2), **change}
    rejected = core.confirm_delivery(bad, 2)
    assert rejected.audit_records[-1].result == 'rejected'
    assert core.training_progress()['first_presented_ns'] is None


def test_exact_duplicate_is_idempotent_but_changed_receipt_and_mode_are_rejected(preview):
    core, _, _, _ = preview
    first = begin(preview)
    original = receipt(first, 2)
    core.confirm_delivery(original, 2)
    assert core.confirm_delivery(original, 3).audit_records[-1].result == 'duplicate_ignored'
    changed = {**original, 'unity_frame': 99}
    assert core.confirm_delivery(changed, 3).audit_records[-1].reason_code == 'TRAINING_RECEIPT_CONFLICT'
    deadline = core.training_progress()['next_deadline_ns']
    second = core.advance_condition_training(deadline).control_events[0]
    ack(core, second, deadline)
    mixed = {**receipt(second, deadline), 'evidence_mode': 'rendered'}
    assert core.confirm_delivery(mixed, deadline).audit_records[-1].reason_code == 'TRAINING_EVIDENCE_MODE_MISMATCH'
    assert not core.training_progress()['block_presented']


@pytest.mark.parametrize('failure', ['missing_block', 'jump', 'disconnect'])
def test_incomplete_or_interrupted_preview_cannot_be_skipped(preview, failure):
    core, _, _, _ = preview
    first = begin(preview)
    core.confirm_delivery(receipt(first, 2), 2)
    deadline = core.training_progress()['next_deadline_ns']
    if failure == 'missing_block':
        core.advance_condition_training(deadline)
        update = core.advance_condition_training(core.training_progress()['next_deadline_ns'])
    elif failure == 'jump':
        update = core.advance_condition_training(180_000_000_002)
    else:
        update = core.transport_failure('SYNTHETIC_DISCONNECT', 3)
    assert update.snapshot.status is SessionStatus.ABORTED
    assert not core.training_progress()['completed']


@pytest.mark.parametrize('phase', ['_begin', '_commit'])
@pytest.mark.parametrize('method', ['begin_condition_training', 'advance_condition_training', 'confirm_delivery'])
def test_storage_failure_returns_no_permission_and_aborts(preview, monkeypatch, phase, method):
    core, _, material, _ = preview
    arguments = (material, 1)
    if method != 'begin_condition_training':
        first = begin(preview)
        if method == 'advance_condition_training':
            core.confirm_delivery(receipt(first, 2), 2)
            arguments = (core.training_progress()['next_deadline_ns'],)
        else:
            arguments = (receipt(first, 2), 2)
    def fail(*args, **kwargs):
        raise StoreError('SYNTHETIC_WRITE_FAILURE')
    monkeypatch.setattr(core, phase, fail)
    with pytest.raises(StoreError, match='TRAINING_FLOW_NOT_COMMITTED'):
        getattr(core, method)(*arguments)
    assert core.snapshot().status is SessionStatus.ABORTED


def test_wrong_material_identity_and_formal_claim_are_rejected_before_exposure(preview):
    core, _, material, _ = preview
    bad = deepcopy(material)
    bad['formal_collection_allowed'] = True
    with pytest.raises(SessionCoreError, match='TRAINING_MATERIAL_INVALID'):
        core.begin_condition_training(bad, 1)
    assert not any(e.event_type == 'condition_training_exposed' for e in core.core.session_event_log)


def test_withdrawal_stops_the_next_block_and_offline_replay_preserves_rejection(preview, tmp_path, monkeypatch):
    core, archive, _, manifest = preview
    first = begin(preview)
    core.confirm_delivery(receipt(first, 2), 2)
    registry = core.core.dependencies.exposure_gate.registry
    registry.mark_withdrawn_after_exposure(core.core._assignment.reservation_id, 'data-admin')
    deadline = core.training_progress()['next_deadline_ns']
    stopped = core.advance_condition_training(deadline)
    assert stopped.snapshot.status is SessionStatus.ABORTED
    assert all(event['event_type'] != 'training' for event in stopped.control_events)
    summary = core.finish('SYNTHETIC_WITHDRAWN', deadline)
    archive.archive.seal(summary, deadline)
    archive.archive.close()
    monkeypatch.setattr(DedupRegistry, 'validate_exposure_receipt', lambda *args: pytest.fail('Replay queried G-02'))
    assert SessionReplayer(ReplayReader.open(tmp_path / 'sessions', manifest['session_id'])).replay_core().valid


def test_raw_receipt_write_failure_aborts_before_returning_completion(preview, monkeypatch):
    core, archive, _, _ = preview
    first = begin(preview)
    original_append = archive.archive.append_l1

    def append(record_type, *args, **kwargs):
        if record_type == 'training_receipt':
            raise StoreError('SYNTHETIC_RAW_RECEIPT_WRITE_FAILURE')
        return original_append(record_type, *args, **kwargs)

    monkeypatch.setattr(archive.archive, 'append_l1', append)
    with pytest.raises(StoreError, match='TRAINING_FLOW_NOT_COMMITTED'):
        core.confirm_delivery(receipt(first, 2), 2)
    assert core.snapshot().status is SessionStatus.ABORTED
    assert not core.training_progress()['completed']


def test_receipt_needs_ack_and_cannot_reuse_an_old_block_or_frame(preview):
    core, _, material, _ = preview
    first = core.begin_condition_training(material, 1).control_events[0]
    original = receipt(first, 2)
    assert core.confirm_delivery(original, 2).audit_records[-1].reason_code == 'TRAINING_CONTROL_ACK_REQUIRED'
    ack(core, first, 2)
    core.confirm_delivery(original, 2)
    deadline = core.training_progress()['next_deadline_ns']
    second = core.advance_condition_training(deadline).control_events[0]
    ack(core, second, deadline)
    stale = {**original, 'receipt_id': 'SYNTHETIC-STALE-NEW-ID'}
    assert core.confirm_delivery(stale, deadline).audit_records[-1].reason_code == 'TRAINING_EVENT_NOT_CURRENT'
    reused_frame = {**receipt(second, deadline), 'unity_frame': original['unity_frame']}
    assert core.confirm_delivery(reused_frame, deadline).audit_records[-1].reason_code == 'TRAINING_FRAME_NOT_NEW'


def test_late_block_display_cannot_count_as_a_full_candidate_block(preview):
    core, _, _, _ = preview
    first = begin(preview)
    core.confirm_delivery(receipt(first, 2), 2)
    deadline = core.training_progress()['next_deadline_ns']
    second = core.advance_condition_training(deadline).control_events[0]
    ack(core, second, deadline)
    late = deadline + core.core.config.transport.max_scheduler_lag_ms * 1_000_000 + 1
    update = core.confirm_delivery(receipt(second, late), late)
    assert update.audit_records[-1].reason_code == 'TRAINING_DISPLAY_RECEIPT_LATE'
    assert not core.training_progress()['block_presented']


def test_host_tcp_routes_separate_receipts_after_control_ack(preview, tmp_path):
    core, archive, material, manifest = preview

    async def scenario():
        clock = [1]
        server = ControlServer(core, port=0, now_ns=lambda: clock[0])
        server.expect_schema_version('2.4')
        await server.start()
        host = SessionRuntimeHost(core, server)
        reader, writer = await asyncio.open_connection('127.0.0.1', server.bound_port)

        async def send(value):
            writer.write((json.dumps(value) + '\n').encode())
            await writer.drain()

        async def client():
            while line := await reader.readline():
                event = json.loads(line)
                await send(dict(schema_version='2.4', message_type='ack', session_id=manifest['session_id'],
                    event_id=event['event_id'], received_monotonic_ns=clock[0], applied_monotonic_ns=clock[0],
                    unity_frame=1, result='applied', error_code=None))
                if event['event_type'] == 'training':
                    # Explicitly synthetic, despite traversing the actual TCP server.
                    # Display arrives on a later frame, after publish_control consumed its ACK.
                    await asyncio.sleep(.001)
                    await send(receipt(event, clock[0]))

        async def wait_presented(completed=False):
            async def wait():
                while not core.training_progress()['completed' if completed else 'block_presented']:
                    await asyncio.sleep(.001)
            await asyncio.wait_for(wait(), 2)

        task = None
        try:
            await send(dict(transport_type='hello', transport_version='1.0', schema_version='2.4',
                            role='unity', client_instance_id='SYNTHETIC-PREVIEW-CLIENT'))
            assert json.loads(await reader.readline())['accepted']
            task = asyncio.create_task(client())
            await host.begin_condition_training(material, clock[0])
            await wait_presented()
            for index in range(7):
                clock[0] = core.training_progress()['next_deadline_ns']
                await host.advance_condition_training(clock[0])
                await wait_presented(completed=index == 6)
            assert core.training_progress()['evidence_mode'] == 'synthetic'
            started = await host.apply_operator_request(OperatorRequest('SYNTHETIC-TCP-START', 'start'), clock[0])
            assert started.snapshot.status is SessionStatus.RUNNING
            clock[0] += 800_000_000_000
            completed = await host.advance(clock[0])
            assert completed.snapshot.status is SessionStatus.COMPLETED
            summary = core.finish('SYNTHETIC_TCP_DONE', clock[0])
            archive.archive.seal(summary, clock[0])
            archive.archive.close()
        finally:
            writer.close()
            await writer.wait_closed()
            await server.close()
            if task is not None:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    asyncio.run(scenario())
    assert SessionReplayer(ReplayReader.open(tmp_path / 'sessions', manifest['session_id'])).replay_core().valid
