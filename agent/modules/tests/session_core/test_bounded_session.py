"""05-control-spec timing oracles through the real core; all inputs synthetic."""
from dataclasses import asdict, replace
import json
from pathlib import Path
import sys
import pytest

from srp_session_core import OperatorRequest, RuntimeDependencies, SessionCore, load_breath_protocol_config
from srp_session_core.models import PreparedWilliamsAssignmentBundle, SessionStatus
from .helpers import ack_for
from .test_bounded_control import NS, parameters


def candidate(manifest_factory, arm='fixed_open_loop'):
    from randomization.srp_randomization.williams_candidate import ORDERS
    manifest = manifest_factory(schema_version='2.2')
    modules = load_breath_protocol_config().modules
    manifest.update(schema_version='2.5', randomization_version='2.1', assignment_arm=arm,
        cue_mode='abstract_pacer' if arm == 'fixed_open_loop' else 'scene_native',
        weather_sequence=list(ORDERS[0]), pre_measurement_receipt_id='SYNTHETIC-PRE',
        bounded_control_config={'candidate_id': 'RBC-SYNTHETIC-20261106', 'candidate_only': True,
            'resume_transition_ns': 2 * NS, 'modules': {
                name: asdict(replace(parameters(), parameter_set_id='SYNTHETIC-' + name,
                    absolute_step_limits_seconds={s.step_id: s.duration_seconds * 2
                        for s in ideal.steps})) for name, ideal in modules.items()}})
    assignment = PreparedWilliamsAssignmentBundle(
        manifest['allocation_index'], manifest['randomization_list_hash'], ORDERS[0],
        allocation_metadata={'block_size': 8, 'order_id': 1, 'remaining_cells_before': 8,
            'joint_cell_probability': 0.125, 'order_probability_given_arm': 0.25,
            'arm_behavior_probability': 0.5}, pre_measurement_receipt_id='SYNTHETIC-PRE')
    return manifest, assignment


def begin_core(core, manifest, assignment):
    prepared = core.prepare(manifest, assignment, 0)
    core.confirm_delivery(ack_for(prepared.control_events[0], now_ns=0), 0)
    material_path = Path(__file__).resolve().parents[3] / 'tasks/U12-03/outputs/teaching-v2-candidate.json'
    event = core.begin_condition_training(json.loads(material_path.read_text(encoding='utf-8')), 1).control_events[0]
    now = 2
    for index in range(8):
        core.confirm_delivery(ack_for(event, now_ns=now), now)
        p = event['payload']
        core.confirm_delivery(dict(schema_version='2.5', message_type='training_receipt',
            receipt_id='SYNTHETIC-' + event['event_id'], session_id=manifest['session_id'],
            event_id=event['event_id'], material_version=p['material_version'],
            block_index=p['block_index'], kind='completed' if index == 7 else 'presented',
            unity_frame=index + 1, rendered_monotonic_ns=now, evidence_mode='synthetic'), now)
        if index < 7:
            now = core.training_progress()['next_deadline_ns']
            event = core.advance_condition_training(now).control_events[0]
    started = core.apply_operator_request(OperatorRequest('SYNTHETIC-START', 'start'), now)
    assert started.snapshot.status is SessionStatus.RUNNING
    return now


def development_core(tmp_path, assignment):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'data-governance'))
    from srp_governance.registry import DedupRegistry, Stage
    from srp_session_core.gates import G02ExposureGate
    registry = DedupRegistry(database_path=tmp_path / 'g02.sqlite',
        key_provider=lambda: b'T' * 32, allowed_actors={'data-admin'})
    reservation = registry.check_and_reserve('+8613912345678', Stage.STAGE_1, 'data-admin')
    deps = RuntimeDependencies.development()
    deps.exposure_gate = G02ExposureGate(registry, 'data-admin')
    return SessionCore(dependencies=deps), replace(assignment, reservation_id=reservation.reservation_id)


def breath_events(update):
    return [event for event in update.control_events if event['event_type'] == 'breath_control']


def test_a_core_owns_cycle_clock_and_late_poll_does_not_fabricate_catchup_cycles(manifest_factory, tmp_path):
    manifest, assignment = candidate(manifest_factory)
    core, assignment = development_core(tmp_path, assignment)
    start = begin_core(core, manifest, assignment)
    first = breath_events(core.advance(start + 25 * NS))[0]['payload']
    assert first['action'] == 'START_NEW_CYCLE' and first['cycle_index'] == 0
    assert first['planned_start_ns'] == start + 25 * NS
    assert first['planned_end_ns'] == start + 37 * NS
    assert [s['duration_ns'] for s in first['steps']] == [3 * NS] * 4
    assert first['actual_feedback_mode'] == 'NOT_PRESENTED'
    assert not breath_events(core.advance(start + 26 * NS))
    late = breath_events(core.advance(start + 38 * NS))
    assert len(late) == 1 and late[0]['payload']['cycle_index'] == 1
    assert late[0]['payload']['planned_start_ns'] == start + 38 * NS
    assert late[0]['payload']['remaining_exposure_ns'] == 137 * NS
    assert late[0]['payload']['candidate_only'] is True


def test_pause_discards_old_cycle_and_resume_transition_consumes_effective_budget(manifest_factory, tmp_path):
    manifest, assignment = candidate(manifest_factory)
    core, assignment = development_core(tmp_path, assignment)
    start = begin_core(core, manifest, assignment)
    first = breath_events(core.advance(start + 25 * NS))[0]['payload']
    paused = core.apply_operator_request(OperatorRequest('SYNTHETIC-PAUSE', 'pause'), start + 28 * NS)
    withdrawal = breath_events(paused)[0]['payload']
    assert withdrawal['interrupted_cycle_instance_id'] == first['cycle_instance_id']
    assert withdrawal['steps'] == [] and withdrawal['mode'] == 'PAUSED'
    resumed = core.apply_operator_request(OperatorRequest('SYNTHETIC-RESUME', 'start'), start + 38 * NS)
    transition = breath_events(resumed)[0]['payload']
    assert transition['mode'] == 'RESUME_TRANSITION' and transition['steps'] == []
    assert transition['resume_transition_remaining_ns'] == 2 * NS
    assert not breath_events(core.advance(start + 39 * NS))
    next_cycle = breath_events(core.advance(start + 40 * NS))[0]['payload']
    assert next_cycle['cycle_index'] == 1 and next_cycle['planned_start_ns'] == start + 40 * NS
    assert next_cycle['remaining_exposure_ns'] == 145 * NS
    assert core.snapshot().paused_duration_ns == 10 * NS


def current_observation(now, *, alignment=True, cycles=()):
    from srp_session_core.bounded_control import ControlObservation
    return ControlObservation(now, True, True, alignment, cycles)


def update(core, now, **changes):
    snap = core.snapshot()
    return core.update_breath_observation(snap.module_id, snap.module_position,
        current_observation(now, **changes), now)


def slow_or_offset_window(start, *, ratio=1.2, offset=0):
    from srp_session_core.bounded_control import CycleEvidence
    actual = {'inhale_1': round(3 * NS * ratio), 'hold_1': 3 * NS,
              'exhale_1': round(3 * NS * ratio), 'hold_2': 3 * NS}
    guidance = {key: 3 * NS for key in actual}
    return tuple(CycleEvidence('SYNTHETIC-X-' + str(i), start + end * NS,
        start + available * NS, dict(actual), dict(guidance), True, offset)
        for i, end, available in [(0, 37, 38), (1, 48, 49)])


def test_b_slowdown_reaches_core_wire_only_at_next_whole_cycle(manifest_factory, tmp_path):
    manifest, assignment = candidate(manifest_factory, 'native_bounded_adaptive')
    core, assignment = development_core(tmp_path, assignment)
    start = begin_core(core, manifest, assignment)
    missing = breath_events(core.advance(start + 25 * NS))[0]['payload']
    assert missing['rule'] == 'R04' and missing['steps'] == []
    first = breath_events(update(core, start + 25 * NS))[0]['payload']
    assert first['rule'] == 'R05' and first['cycle_index'] == 0
    update(core, start + 37 * NS)
    mid = update(core, start + 48 * NS, cycles=slow_or_offset_window(start))
    assert not breath_events(mid)
    changed = breath_events(update(core, start + 49 * NS,
        cycles=slow_or_offset_window(start)))[0]
    p = changed['payload']
    assert changed['schema_version'] == '2.5' and p['rule'] == 'R07' and p['cycle_index'] == 2
    assert [s['duration_ns'] for s in p['steps']] == [3_300_000_000, 3 * NS, 3_300_000_000, 3 * NS]
    assert p['planned_end_ns'] == start + 61_600_000_000
    assert p['used_cycle_ids'] == ['SYNTHETIC-X-0', 'SYNTHETIC-X-1']
    assert changed['event_id'] == changed['session_id'] + ':control:' + f"{changed['control_seq']:06d}"


def test_stale_q_interrupts_cycle_and_recovery_needs_new_legal_boundary(manifest_factory, tmp_path):
    manifest, assignment = candidate(manifest_factory, 'native_bounded_adaptive')
    manifest['bounded_control_config']['modules']['storm']['freshness_limit_ns'] = 2 * NS
    core, assignment = development_core(tmp_path, assignment)
    start = begin_core(core, manifest, assignment)
    core.advance(start + 25 * NS)
    first = breath_events(update(core, start + 25 * NS))[0]['payload']
    failure = breath_events(core.advance(start + 28 * NS))[0]['payload']
    assert failure['rule'] == 'R04' and failure['steps'] == []
    assert failure['interrupted_cycle_instance_id'] == first['cycle_instance_id']
    pending = breath_events(update(core, start + 29 * NS, alignment=False))[0]['payload']
    assert pending['rule'] == 'R05' and pending['steps'] == []
    recovered = breath_events(update(core, start + 30 * NS))[0]['payload']
    assert recovered['rule'] == 'R05' and recovered['cycle_index'] == 1
    assert recovered['planned_start_ns'] == start + 30 * NS


def test_core_buffer_expires_without_adding_time_or_unissued_cycles(manifest_factory, tmp_path):
    manifest, assignment = candidate(manifest_factory, 'native_bounded_adaptive')
    core, assignment = development_core(tmp_path, assignment)
    start = begin_core(core, manifest, assignment)
    core.advance(start + 25 * NS)
    update(core, start + 25 * NS)
    update(core, start + 37 * NS)
    buffered = breath_events(update(core, start + 49 * NS, alignment=False,
        cycles=slow_or_offset_window(start, ratio=1, offset=2 * NS)))[0]['payload']
    assert buffered['rule'] == 'R08' and buffered['buffer_remaining_ns'] == 4 * NS
    assert buffered['steps'] == [] and buffered['cycle_instance_id'] is None
    assert not breath_events(core.advance(start + 52 * NS))
    expired = breath_events(core.advance(start + 54 * NS))[0]['payload']
    assert expired['mode'] == 'NEUTRAL' and expired['steps'] == []
    assert expired['buffer_total_used_ns'] == 4 * NS
    assert expired['remaining_exposure_ns'] == 121 * NS


def test_legacy_contract_rejects_new_control_and_formal_mode_rejects_v25(manifest_factory, tmp_path):
    from communication import runtime_contract_v24
    from srp_session_core.errors import SessionCoreError
    manifest, assignment = candidate(manifest_factory)
    core, assignment = development_core(tmp_path, assignment)
    start = begin_core(core, manifest, assignment)
    event = breath_events(core.advance(start + 25 * NS))[0]
    with pytest.raises(runtime_contract_v24.ContractValidationError, match='INVALID_ENUM'):
        runtime_contract_v24.validate_and_filter('control_event', {**event, 'schema_version': '2.4'})
    formal = manifest_factory(runtime_mode='formal_stage_1', schema_version='2.2')
    manifest.update(runtime_mode=formal['runtime_mode'], source_policy=formal['source_policy'],
                    device_config=formal['device_config'])
    with pytest.raises(SessionCoreError, match='CANDIDATE_FORMAL_FORBIDDEN'):
        SessionCore().prepare(manifest, assignment, 0)


def test_recording_core_saves_observation_and_replays_new_clock_without_live_sources(manifest_factory, tmp_path):
    from srp_session_store import DurableManifestStore, RecordingSessionCore, ReplayReader, SessionReplayer
    manifest, assignment = candidate(manifest_factory, 'native_bounded_adaptive')
    underlying, assignment = development_core(tmp_path, assignment)
    archive = DurableManifestStore.development(tmp_path / 'sessions')
    underlying.dependencies.manifest_store = archive
    core = RecordingSessionCore(underlying, archive)
    start = begin_core(core, manifest, assignment)
    core.advance(start + 25 * NS)
    update(core, start + 25 * NS)
    update(core, start + 37 * NS)
    change = update(core, start + 49 * NS, cycles=slow_or_offset_window(start))
    assert breath_events(change)[0]['payload']['rule'] == 'R07'
    core.apply_operator_request(OperatorRequest('SYNTHETIC-ABORT', 'abort'), start + 50 * NS)
    summary = core.finish('SYNTHETIC_DONE', start + 50 * NS)
    archive.archive.seal(summary, start + 50 * NS)
    report = SessionReplayer(ReplayReader.open(tmp_path / 'sessions', manifest['session_id'])).replay_core()
    assert report.valid and report.expected_final_hash == report.actual_final_hash
    archive.archive.close()


def test_b_cannot_resume_using_pre_pause_quality_or_a_delayed_old_packet(manifest_factory, tmp_path):
    manifest, assignment = candidate(manifest_factory, 'native_bounded_adaptive')
    core, assignment = development_core(tmp_path, assignment)
    start = begin_core(core, manifest, assignment)
    core.advance(start + 25 * NS)
    update(core, start + 25 * NS)
    core.apply_operator_request(OperatorRequest('SYNTHETIC-PAUSE', 'pause'), start + 28 * NS)
    core.apply_operator_request(OperatorRequest('SYNTHETIC-RESUME', 'start'), start + 38 * NS)
    expired_transition = breath_events(core.advance(start + 40 * NS))[0]['payload']
    assert expired_transition['action'] == 'WITHDRAW' and expired_transition['steps'] == []
    old = core.update_breath_observation('storm', 0,
        current_observation(start + 25 * NS), start + 41 * NS)
    assert not any(e['payload']['action'] == 'START_NEW_CYCLE' for e in breath_events(old))
    fresh = breath_events(update(core, start + 42 * NS))[0]['payload']
    assert fresh['rule'] == 'R05' and fresh['cycle_index'] == 1


def test_same_x_window_cannot_drive_another_change_without_new_completed_x(manifest_factory, tmp_path):
    manifest, assignment = candidate(manifest_factory, 'native_bounded_adaptive')
    core, assignment = development_core(tmp_path, assignment)
    start = begin_core(core, manifest, assignment)
    core.advance(start + 25 * NS)
    update(core, start + 25 * NS)
    update(core, start + 37 * NS)
    old = slow_or_offset_window(start)
    first = breath_events(update(core, start + 49 * NS, cycles=old))[0]['payload']
    assert first['scale'] == pytest.approx(0.1)
    # The quality timestamp is fresh; the completed X window has not changed.
    second = breath_events(update(core, first['planned_end_ns'], cycles=old))[0]['payload']
    assert second['rule'] == 'R10' and second['scale'] == pytest.approx(0.1)


def test_poll_across_modules_resets_controller_and_never_fills_skipped_modules(manifest_factory, tmp_path):
    manifest, assignment = candidate(manifest_factory)
    core, assignment = development_core(tmp_path, assignment)
    start = begin_core(core, manifest, assignment)
    core.advance(start + 25 * NS)
    events = breath_events(core.advance(start + 425 * NS))
    assert len(events) == 2
    assert events[0]['payload']['action'] == 'WITHDRAW'
    current = events[1]['payload']
    assert current['module_position'] == 2 and current['module_id'] == manifest['weather_sequence'][2]
    assert current['cycle_index'] == 0 and current['planned_start_ns'] == start + 425 * NS
    assert not any(e['payload']['module_position'] == 1 for e in events)


@pytest.mark.parametrize('failure', [False, True])
def test_host_publishes_only_after_durable_commit(manifest_factory, tmp_path, monkeypatch, failure):
    import asyncio
    from srp_session_core.transport import SessionRuntimeHost
    from srp_session_store import DurableManifestStore, RecordingSessionCore
    from srp_session_store.errors import StoreError
    manifest, assignment = candidate(manifest_factory, 'native_bounded_adaptive')
    underlying, assignment = development_core(tmp_path, assignment)
    archive = DurableManifestStore.development(tmp_path / 'sessions')
    underlying.dependencies.manifest_store = archive
    core = RecordingSessionCore(underlying, archive)
    start = begin_core(core, manifest, assignment)
    core.advance(start + 25 * NS)
    published = []

    class ControlSink:
        async def publish_control(self, event):
            published.append(event)

        def pop_delivery_update(self, event_id):
            return None

    if failure:
        original_append = archive.archive.append_l1

        def fail_commit(record_type, payload, now_ns):
            if record_type == 'operation_commit':
                raise StoreError('SYNTHETIC_WRITE_FAILURE')
            return original_append(record_type, payload, now_ns)

        monkeypatch.setattr(archive.archive, 'append_l1', fail_commit)
    host = SessionRuntimeHost(core, ControlSink())
    call = host.update_breath_observation('storm', 0, current_observation(start + 25 * NS), start + 25 * NS)
    if failure:
        with pytest.raises(StoreError, match='BOUNDED_CONTROL_NOT_COMMITTED'):
            asyncio.run(call)
        assert not published and underlying.snapshot().status is SessionStatus.ABORTED
    else:
        result = asyncio.run(call)
        assert published == list(result.control_events) and len(published) == 1
    archive.archive.close()


@pytest.mark.parametrize('field,value', [('scale', -0.1), ('module_position', 4),
    ('interrupted_cycle_instance_id', 42), ('requested_scale', -1), ('reason', {})])
def test_v25_rejects_invalid_cycle_identity_scope_and_scale(manifest_factory, tmp_path, field, value):
    from communication import runtime_contract_v25 as contract
    manifest, assignment = candidate(manifest_factory)
    core, assignment = development_core(tmp_path, assignment)
    start = begin_core(core, manifest, assignment)
    event = breath_events(core.advance(start + 25 * NS))[0]
    event['payload'][field] = value
    with pytest.raises(contract.ContractValidationError):
        contract.validate_and_filter('control_event', event)


def test_v25_step_interval_requires_integer_clock_and_withdrawal_has_no_plan(manifest_factory, tmp_path):
    from copy import deepcopy
    from communication import runtime_contract_v25 as contract
    manifest, assignment = candidate(manifest_factory)
    core, assignment = development_core(tmp_path, assignment)
    start = begin_core(core, manifest, assignment)
    event = breath_events(core.advance(start + 25 * NS))[0]
    invalid = deepcopy(event)
    invalid['payload']['steps'][0]['planned_start_ns'] = float(invalid['payload']['planned_start_ns'])
    with pytest.raises(contract.ContractValidationError, match='INVALID_INTEGER'):
        contract.validate_and_filter('control_event', invalid)
    invalid = deepcopy(event)
    invalid['payload']['action'] = 'WITHDRAW'
    with pytest.raises(contract.ContractValidationError, match='BOUNDED_WITHDRAW_MUST_NOT_PLAN'):
        contract.validate_and_filter('control_event', invalid)
    invalid = deepcopy(event)
    invalid['payload']['steps'] = [None]
    with pytest.raises(contract.ContractValidationError, match='INVALID_TYPE'):
        contract.validate_and_filter('control_event', invalid)
