"""05-control-spec section 2: planned G, reported frames and X stay separate."""
from copy import deepcopy
import asyncio
import pytest
from .helpers import ack_for
from .test_bounded_session import NS, begin_core, breath_events, candidate, development_core


def receipt_for(event, *, step_id='inhale_1', kind='step_presented', receipt_id='BR-SYNTHETIC-1'):
    return dict(schema_version='2.5', message_type='breath_receipt', receipt_id=receipt_id,
        session_id=event['session_id'], event_id=event['event_id'],
        cycle_instance_id=event['payload']['cycle_instance_id'], step_id=step_id, kind=kind,
        client_instance_id='SYNTHETIC-UNITY', clock_domain_id='unity:SYNTHETIC-UNITY',
        unity_frame=2, rendered_monotonic_ns=100, evidence_mode='synthetic',
        presentation_scope='development_bounded_control')


def test_step_receipt_records_only_reported_frame_after_applied_ack(manifest_factory, tmp_path):
    manifest, assignment = candidate(manifest_factory)
    core, assignment = development_core(tmp_path, assignment)
    start = begin_core(core, manifest, assignment)
    control = breath_events(core.advance(start + 25 * NS))[0]
    core.confirm_delivery(ack_for(control, now_ns=start + 25 * NS), start + 25 * NS)
    update = core.confirm_delivery(receipt_for(control), start + 25 * NS + 1)
    assert update.audit_records[-1].result == 'applied'
    event = update.session_events[-1]
    assert event.event_type == 'breath_presentation_reported'
    assert event.payload['step_id'] == 'inhale_1'
    assert event.payload['clock_domain_id'] == 'unity:SYNTHETIC-UNITY'
    assert event.payload['rendered_monotonic_ns'] == 100
    assert event.observed_monotonic_ns == start + 25 * NS + 1
    assert event.payload['current_control'] is True
    assert event.payload['whole_cycle_presented_inferred'] is False
    assert event.payload['evidence_mode'] == 'synthetic'


@pytest.fixture
def planned(manifest_factory, tmp_path):
    manifest, assignment = candidate(manifest_factory)
    core, assignment = development_core(tmp_path, assignment)
    start = begin_core(core, manifest, assignment)
    control = breath_events(core.advance(start + 25 * NS))[0]
    return core, control, start


def acknowledge(core, control, now):
    return core.confirm_delivery(ack_for(control, now_ns=now), now)


def test_ack_is_required_and_receipt_retry_is_idempotent(planned):
    core, control, start = planned
    r = receipt_for(control)
    denied = core.confirm_delivery(r, start + 25 * NS)
    assert denied.audit_records[-1].reason_code == 'CONTROL_NOT_ACKNOWLEDGED'
    acknowledge(core, control, start + 25 * NS)
    accepted = core.confirm_delivery(r, start + 25 * NS + 1)
    repeated = core.confirm_delivery(r, start + 25 * NS + 2)
    assert len(accepted.session_events) == 1 and repeated.session_events == ()
    assert repeated.audit_records[-1].result == 'duplicate_ignored'
    changed = core.confirm_delivery({**r, 'unity_frame': 9}, start + 25 * NS + 3)
    assert changed.audit_records[-1].reason_code == 'BREATH_RECEIPT_ID_MISMATCH'
    new_id = core.confirm_delivery({**r, 'receipt_id': 'OTHER'}, start + 25 * NS + 4)
    assert new_id.audit_records[-1].reason_code == 'BREATH_PRESENTATION_ALREADY_REPORTED'


@pytest.mark.parametrize('changes,reason', [
    ({'cycle_instance_id': 'OTHER'}, 'BREATH_PLAN_IDENTITY_MISMATCH'),
    ({'step_id': 'inhale_2'}, 'BREATH_PLAN_IDENTITY_MISMATCH'),
    ({'event_id': 'UNKNOWN'}, 'BREATH_CONTROL_UNKNOWN'),
    ({'kind': 'withdrawn', 'cycle_instance_id': None, 'step_id': None}, 'BREATH_WITHDRAWAL_CONTROL_MISMATCH'),
])
def test_receipt_must_bind_to_issued_cycle_and_step(planned, changes, reason):
    core, control, start = planned
    acknowledge(core, control, start + 25 * NS)
    result = core.confirm_delivery({**receipt_for(control), **changes}, start + 25 * NS + 1)
    assert result.audit_records[-1].reason_code == reason and not result.session_events


def test_late_step_remains_historical_and_withdrawal_is_separate(planned):
    from srp_session_core import OperatorRequest
    core, control, start = planned
    acknowledge(core, control, start + 25 * NS)
    pause = core.apply_operator_request(OperatorRequest('SYNTHETIC-PAUSE', 'pause'), start + 26 * NS)
    withdrawal = breath_events(pause)[0]
    late = core.confirm_delivery(receipt_for(control), start + 26 * NS + 1)
    assert late.session_events[-1].payload['current_control'] is False
    acknowledge(core, withdrawal, start + 26 * NS + 2)
    result = core.confirm_delivery(receipt_for(withdrawal, step_id=None, kind='withdrawn', receipt_id='WITHDRAW'),
        start + 26 * NS + 3)
    assert result.session_events[-1].payload['kind'] == 'withdrawn'
    assert result.session_events[-1].payload['whole_cycle_presented_inferred'] is False


def test_missing_earlier_steps_are_not_filled_from_later_step_receipt(planned):
    core, control, start = planned
    acknowledge(core, control, start + 25 * NS)
    result = core.confirm_delivery(receipt_for(control, step_id='exhale_1'), start + 32 * NS)
    assert len(result.session_events) == 1
    assert [e.payload['step_id'] for e in core.session_event_log
            if e.event_type == 'breath_presentation_reported'] == ['exhale_1']


def test_transport_receipt_requires_sent_control_and_connected_client(planned):
    from srp_session_core.transport import ControlServer
    from srp_session_core.errors import TransportError
    core, control, start = planned
    server = ControlServer(core, now_ns=lambda: start + 25 * NS + 1)
    server._unity_client_id = 'SYNTHETIC-UNITY'
    r = receipt_for(control)
    with pytest.raises(TransportError, match='BREATH_CONTROL_NOT_SENT'):
        asyncio.run(server._handle_unity_message(r))
    server._sent_event_ids.add(control['event_id'])
    with pytest.raises(TransportError, match='BREATH_RECEIPT_CLIENT_MISMATCH'):
        asyncio.run(server._handle_unity_message({**r, 'client_instance_id': 'OTHER'}))
    acknowledge(core, control, start + 25 * NS)
    asyncio.run(server._handle_unity_message(r))
    assert core.session_event_log[-1].event_type == 'breath_presentation_reported'


def test_p02_preserves_raw_receipts_and_replays_their_classification(manifest_factory, tmp_path):
    from srp_session_store import DurableManifestStore, RecordingSessionCore, ReplayReader, SessionReplayer
    from srp_session_core import OperatorRequest
    manifest, assignment = candidate(manifest_factory)
    underlying, assignment = development_core(tmp_path, assignment)
    store = DurableManifestStore.development(tmp_path / 'recorded')
    underlying.dependencies.manifest_store = store
    core = RecordingSessionCore(underlying, store)
    start = begin_core(core, manifest, assignment)
    control = breath_events(core.advance(start + 25 * NS))[0]
    acknowledge(core, control, start + 25 * NS)
    r = receipt_for(control)
    core.confirm_delivery(r, start + 25 * NS + 1)
    core.confirm_delivery(r, start + 25 * NS + 2)
    core.apply_operator_request(OperatorRequest('SYNTHETIC-ABORT', 'abort'), start + 26 * NS)
    summary = core.finish('SYNTHETIC_DONE', start + 26 * NS)
    store.archive.seal(summary, start + 26 * NS)
    report = SessionReplayer(ReplayReader.open(tmp_path / 'recorded', manifest['session_id'])).replay_core()
    assert report.valid
    store.archive.close()
    # Full six-input A-01 preparation, with raw retries separate from accepted reports.
    import json
    import pandas as pd
    from srp_analysis.demo import _artifact, candidate_spec
    from srp_analysis.io import write_json
    from srp_analysis.prepare import prepare, RUNTIME_COLUMNS, ANNOTATION_COLUMNS, QUESTION_COLUMNS
    rid = manifest['research_id']
    frames = [
        ('allocations', 'allocations', pd.DataFrame([dict(research_id=rid, cohort='formal',
            randomized=True, completed=False, withdrawn=True, condition='A', order_id=1)])),
        ('runtime', 'runtime_facts', pd.DataFrame(columns=RUNTIME_COLUMNS)),
        ('annotations', 'annotations', pd.DataFrame(columns=ANNOTATION_COLUMNS)),
        ('questionnaires', 'questionnaires', pd.DataFrame(columns=QUESTION_COLUMNS)),
        ('device_index', 'device_streams', pd.DataFrame(columns=['research_id', 'archive_ref', 'host_origin_ns'])),
        ('runtime_index', 'runtime_facts', pd.DataFrame([dict(research_id=rid,
            session_id=manifest['session_id'], archive_ref=store.archive.path.relative_to(tmp_path).as_posix(),
            archive_hash=json.loads((store.archive.path / 'seal.json').read_text())['archive_hash'])]))]
    artifacts = []
    for identifier, family, frame in frames:
        path = tmp_path / (identifier + '.csv')
        frame.to_csv(path, index=False)
        artifacts.append(_artifact(tmp_path, path, identifier, family))
    spec = tmp_path / 'analysis_spec.json'
    write_json(spec, candidate_spec())
    artifacts.append(_artifact(tmp_path, spec, 'configuration', 'configuration_build'))
    bundle = tmp_path / 'bundle.json'
    write_json(bundle, dict(schema_version='1.0', bundle_id='SYNTHETIC-BREATH-REPORTS',
        session_ref='SYNTHETIC-BREATH-REPORTS', families=['device_streams', 'runtime_facts',
        'questionnaires', 'allocations', 'annotations', 'configuration_build'], artifacts=artifacts))
    prepared = prepare(bundle, tmp_path.parent / (tmp_path.name + '-prepared'))
    assert len(pd.read_csv(prepared / 'runtime_breath_receipts.csv')) == 2
    accepted = pd.read_csv(prepared / 'runtime_breath_presentations.csv')
    assert len(accepted) == 1
    assert json.loads(accepted.iloc[0].payload_json)['payload']['whole_cycle_presented_inferred'] is False
    review = json.loads((prepared / 'runtime_archive_review.json').read_text())
    assert review['sessions'][0]['breath_receipt_count'] == 2
    assert review['sessions'][0]['breath_presentation_count'] == 1
    assert review['actual_G_or_X_inferred'] is False and review['clock_mapping_inferred'] is False
    assert pd.read_csv(prepared / 'events.csv').empty


@pytest.mark.parametrize('field,value', [('phase', 'exhale'), ('step_id', 'inhale_2')])
def test_cycle_contract_preserves_template_identity_before_consumer_use(planned, field, value):
    from communication import runtime_contract_v25 as contract
    _, control, _ = planned
    invalid = deepcopy(control)
    invalid['payload']['steps'][0][field] = value
    with pytest.raises(contract.ContractValidationError, match='BOUNDED_STEP_IDENTITY_INVALID'):
        contract.validate_and_filter('control_event', invalid)
