"""Williams allocation, teaching exposure, core and replay; entirely synthetic."""
from dataclasses import replace
import asyncio
import json
from pathlib import Path
import sys

import pytest

MODULES = Path(__file__).resolve().parents[2]
for directory in ('randomization', 'data-governance'):
    sys.path.insert(0, str(MODULES / directory))
from srp_randomization.williams_v2 import generate_williams_list
from srp_randomization import RandomizationStore, SnapshotGateEvidenceVerifier, AllocationRequest, GateEvidence
from srp_randomization.gate import X01AssignmentGate
from srp_governance.registry import DedupRegistry, Stage
from srp_session_core import RuntimeDependencies, SessionCore, OperatorRequest
from srp_session_core.transport import ControlServer, SessionRuntimeHost
from srp_session_core.gates import G02ExposureGate
from srp_session_core.models import SessionStatus
from srp_session_core.errors import SessionCoreError
from srp_session_store import DurableManifestStore, RecordingSessionCore, ReplayReader, SessionReplayer


@pytest.fixture(params=['fixed_open_loop', 'native_bounded_adaptive'])
def allocated_context(request, tmp_path, manifest_factory):
    registry = DedupRegistry(database_path=tmp_path / 'g02.sqlite', key_provider=lambda: b'T' * 32, allowed_actors={'data-admin'})
    reserved = registry.check_and_reserve('+8613912345678', Stage.STAGE_1, 'data-admin')
    plan = generate_williams_list(('unstratified',), 8, b'SYNTHETIC-WILLIAMS-V2-SEED', block_sizes=(8,))
    store = RandomizationStore(tmp_path / 'x01.sqlite', evidence_verifier=SnapshotGateEvidenceVerifier())
    store.import_list(plan, actor_role='custodian')
    wanted = next(row for row in plan.records if row.arm == request.param)
    for row in plan.records[:wanted.allocation_index]:
        reservation_id = reserved.reservation_id if row == wanted else f'RSV-SYNTHETIC-FILLER-{row.allocation_index}'
        req = AllocationRequest(f'SYNTHETIC-REQ-{row.allocation_index}', 'stage_1', 'unstratified', reservation_id, '2.0')
        evidence = tuple(GateEvidence(g, reservation_id, 'SYNTHETIC-' + g, True)
                         for g in ('eligibility', 'device_readiness', 'dedup_reservation'))
        receipt = store.allocate_and_reveal(req, evidence, actor_role='allocator')
    manifest = manifest_factory(schema_version='2.2')
    manifest.update(schema_version='2.3', randomization_version='2.0',
                    assignment_arm=receipt.arm, cue_mode='abstract_pacer' if receipt.arm == 'fixed_open_loop' else 'scene_native',
                    allocation_index=receipt.allocation_index, randomization_stratum=receipt.stratum,
                    randomization_block=receipt.block, randomization_list_hash=receipt.randomization_list_hash,
                    weather_sequence=list(receipt.weather_sequence))
    assignment = receipt.to_assignment_bundle(manifest['session_id'], 0)
    archive_store = DurableManifestStore.development(tmp_path / 'sessions')
    deps = RuntimeDependencies.development()
    deps.assignment_gate = X01AssignmentGate(store)
    deps.exposure_gate = G02ExposureGate(registry, 'data-admin')
    deps.manifest_store = archive_store
    return manifest, assignment, deps, archive_store, receipt


def test_whole_order_assignment_runs_and_replays_with_true_probabilities(allocated_context, tmp_path, monkeypatch):
    manifest, assignment, deps, archive_store, receipt = allocated_context
    core = RecordingSessionCore(SessionCore(dependencies=deps), archive_store)
    prepared = core.prepare(manifest, assignment, 0)
    witness = prepared.session_events[0].payload['williams_assignment']
    assert witness['joint_cell_probability'] == receipt.joint_cell_probability
    assert witness['order_probability_given_arm'] == receipt.order_probability_given_arm
    assert not assignment.policy_decisions
    core.record_condition_training_exposure('SYNTHETIC-TRAINING-V2', 1)
    core.apply_operator_request(OperatorRequest('SYNTHETIC-START', 'start'), 2)
    pending_end = core.advance(800_000_000_002)
    assert pending_end.snapshot.status is SessionStatus.RUNNING
    end = pending_end.control_events[-1]
    assert end['event_type'] == 'end'
    # Synthetic ACK preserves the original end-confirmation boundary.
    completed = core.confirm_delivery({
        'schema_version': '2.3', 'message_type': 'ack', 'session_id': manifest['session_id'],
        'event_id': end['event_id'], 'received_monotonic_ns': 800_000_000_003,
        'applied_monotonic_ns': 800_000_000_003, 'unity_frame': 1,
        'result': 'applied', 'error_code': None,
    }, 800_000_000_003)
    assert completed.snapshot.status is SessionStatus.COMPLETED
    assert not completed.policy_decisions
    summary = core.finish('SYNTHETIC_DONE', 800_000_000_004)
    archive_store.archive.seal(summary, 800_000_000_004)
    archive_store.archive.close()

    def no_external_gate(*args, **kwargs):
        raise AssertionError('Replay cannot query X-01 or G-02')
    monkeypatch.setattr(RandomizationStore, 'validate_assignment', no_external_gate)
    monkeypatch.setattr(DedupRegistry, 'validate_exposure_receipt', no_external_gate)
    reader = ReplayReader.open(tmp_path / 'sessions', manifest['session_id'])
    assert SessionReplayer(reader).replay_core().valid


def test_changed_assignment_witness_is_rejected_before_storage(allocated_context):
    manifest, assignment, deps, archive_store, _ = allocated_context
    bad = replace(assignment, allocation_metadata={**assignment.allocation_metadata, 'order_id': (assignment.allocation_metadata['order_id'] % 4) + 1})
    with pytest.raises(SessionCoreError):
        SessionCore(dependencies=deps).prepare(manifest, bad, 0)
    assert archive_store.archive is None


def test_new_version_requires_teaching_even_with_old_development_exposure_gate(allocated_context):
    manifest, assignment, deps, archive_store, _ = allocated_context
    deps.exposure_gate = RuntimeDependencies.development().exposure_gate
    core = RecordingSessionCore(SessionCore(dependencies=deps), archive_store)
    core.prepare(manifest, assignment, 0)
    update = core.apply_operator_request(OperatorRequest('SYNTHETIC-EARLY-START', 'start'), 1)
    assert update.audit_records[-1].reason_code == 'TRAINING_EXPOSURE_REQUIRED'
    with pytest.raises(SessionCoreError, match='TRAINING_EXPOSURE_GATE_UNAVAILABLE'):
        core.record_condition_training_exposure('SYNTHETIC-TRAINING-V2', 2)
    core.finish('SYNTHETIC_MISSING_GATE', 3)
    archive_store.archive.close()


def test_runtime_host_consumes_durable_training_receipt_over_v23_control(allocated_context, tmp_path):
    manifest, assignment, deps, archive_store, _ = allocated_context

    async def scenario():
        clock = [0]
        core = RecordingSessionCore(SessionCore(dependencies=deps), archive_store)
        server = ControlServer(core, port=0, now_ns=lambda: clock[0])
        await server.start()
        host = SessionRuntimeHost(core, server)
        prepare = asyncio.create_task(host.prepare(manifest, assignment, 0))
        await asyncio.sleep(0)
        reader, writer = await asyncio.open_connection('127.0.0.1', server.bound_port)

        async def send(value):
            writer.write((json.dumps(value) + '\n').encode())
            await writer.drain()

        async def acknowledge(frame):
            control = json.loads(await reader.readline())
            await send({'schema_version': '2.3', 'message_type': 'ack', 'session_id': manifest['session_id'],
                        'event_id': control['event_id'], 'received_monotonic_ns': clock[0],
                        'applied_monotonic_ns': clock[0], 'unity_frame': frame,
                        'result': 'applied', 'error_code': None})

        try:
            await send({'transport_type': 'hello', 'transport_version': '1.0', 'schema_version': '2.3',
                        'role': 'unity', 'client_instance_id': 'SYNTHETIC-HOST-UNITY'})
            assert json.loads(await reader.readline())['accepted']
            await acknowledge(1)
            assert (await prepare).snapshot.status is SessionStatus.PREPARED
            early = await host.apply_operator_request(OperatorRequest('SYNTHETIC-EARLY', 'start'), 0)
            assert early.audit_records[-1].reason_code == 'TRAINING_EXPOSURE_REQUIRED'
            clock[0] = 1
            training = await host.record_condition_training_exposure('SYNTHETIC-TRAINING-HOST', 1)
            assert training.session_events[0].event_type == 'condition_training_exposed'
            clock[0] = 2
            starting = asyncio.create_task(host.apply_operator_request(OperatorRequest('SYNTHETIC-START', 'start'), 2))
            for frame in (2, 3, 4):
                await acknowledge(frame)
            assert (await starting).snapshot.status is SessionStatus.RUNNING
            clock[0] = 3
            summary = core.finish('SYNTHETIC_HOST_TEST_END', 3)
        finally:
            writer.close()
            await writer.wait_closed()
            await server.close()
            if not prepare.done():
                prepare.cancel()
            if core.snapshot().status is not SessionStatus.ABORTED:
                archive_store.archive.close()
        clock[0] = 4
        archive_store.archive.seal(summary, 4)
        archive_store.archive.close()
        reader_store = ReplayReader.open(tmp_path / 'sessions', manifest['session_id'])
        assert SessionReplayer(reader_store).replay_core().valid

    asyncio.run(scenario())
