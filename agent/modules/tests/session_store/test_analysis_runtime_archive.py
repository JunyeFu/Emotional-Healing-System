"""Analysis consumes sealed allocation facts without inventing G, X or approval."""
import json
import socket

import pandas as pd
import pytest

from srp_analysis.demo import candidate_spec, _artifact
from srp_analysis.io import write_json, digest
from srp_analysis.prepare import prepare, RUNTIME_COLUMNS, ANNOTATION_COLUMNS, QUESTION_COLUMNS
from srp_session_core import OperatorRequest
from srp_session_store import ReplayReader
from test_training_flow import preview, begin, ack, receipt


def make_archived_bundle(preview, tmp_path, *, aborted=False, teaching_exit=None):
    core, archive, _, manifest = preview
    first = begin(preview)
    if teaching_exit != 'before_first_display':
        core.confirm_delivery(receipt(first, 2), 2)
    if teaching_exit:
        registry = core.core.dependencies.exposure_gate.registry
        reservation = core.core._assignment.reservation_id
        registry.mark_withdrawn_after_exposure(reservation, 'data-admin')
        final_time = 3
        aborted = True
        final = core.apply_operator_request(OperatorRequest('SYNTHETIC-EXIT', 'abort', 'USER_EXIT'), final_time).control_events[-1]
    else:
        for _ in range(7):
            deadline = core.training_progress()['next_deadline_ns']
            event = core.advance_condition_training(deadline).control_events[0]
            ack(core, event, deadline)
            core.confirm_delivery(receipt(event, deadline), deadline)
        start = core.apply_operator_request(OperatorRequest('SYNTHETIC-START', 'start'), deadline + 1)
        ack(core, start.control_events[0], deadline + 1)
        final_time = deadline + (5_000_000_001 if aborted else 800_000_000_001)
        final = (core.apply_operator_request(OperatorRequest('SYNTHETIC-EXIT', 'abort', 'USER_EXIT'), final_time)
                 if aborted else core.advance(final_time)).control_events[-1]
    ack(core, final, final_time)
    summary = core.finish('SYNTHETIC_DONE', final_time + 1)
    archive.archive.seal(summary, final_time + 1)
    archive.archive.close()
    rid = manifest['research_id']
    reader=ReplayReader.open(tmp_path/'sessions',manifest['session_id'])
    metadata=next(reader.iter_l1('manifest_context'))['payload']['assignment']['allocation_metadata']
    allocation = dict(research_id=rid, cohort='formal', randomized=True, completed=not aborted,
                      withdrawn=aborted, condition='A' if manifest['assignment_arm']=='fixed_open_loop' else 'B',
                      order_id=metadata['order_id'])
    frames = [('allocations', 'allocations', pd.DataFrame([allocation])),
              ('runtime', 'runtime_facts', pd.DataFrame(columns=RUNTIME_COLUMNS)),
              ('annotations', 'annotations', pd.DataFrame(columns=ANNOTATION_COLUMNS)),
              ('questionnaires', 'questionnaires', pd.DataFrame(columns=QUESTION_COLUMNS)),
              ('device_index', 'device_streams', pd.DataFrame(columns=['research_id','archive_ref','host_origin_ns'])),
              ('runtime_index', 'runtime_facts', pd.DataFrame([dict(research_id=rid,
                  session_id=manifest['session_id'], archive_ref=archive.archive.path.relative_to(tmp_path).as_posix(),
                  archive_hash=json.loads((archive.archive.path/'seal.json').read_text())['archive_hash'])]))]
    artifacts=[]
    for identifier,family,frame in frames:
        path=tmp_path/f'{identifier}.csv';frame.to_csv(path,index=False)
        artifacts.append(_artifact(tmp_path,path,identifier,family))
    spec=tmp_path/'analysis_spec.json';write_json(spec,candidate_spec())
    artifacts.append(_artifact(tmp_path,spec,'configuration','configuration_build'))
    bundle=tmp_path/'bundle.json'
    write_json(bundle,dict(schema_version='1.0',bundle_id='SYNTHETIC-ARCHIVE',session_ref='SYNTHETIC-ARCHIVE',
               families=['device_streams','runtime_facts','questionnaires','allocations','annotations','configuration_build'],
               artifacts=artifacts))
    return bundle, manifest, metadata, archive.archive.path


@pytest.fixture
def archived_bundle(preview, tmp_path):
    return make_archived_bundle(preview, tmp_path)


def rewrite_csv(bundle, identifier, update):
    path=bundle.parent/f'{identifier}.csv'
    data=pd.read_csv(path)
    update(data)
    data.to_csv(path,index=False)
    value=json.loads(bundle.read_text())
    next(a for a in value['artifacts'] if a['artifact_id']==identifier)['content_sha256']=digest(path)
    write_json(bundle,value)


def test_prepare_reads_original_order_and_teaching_without_manufacturing_runtime(archived_bundle, tmp_path, monkeypatch):
    bundle, manifest, metadata, source = archived_bundle
    before={p.relative_to(source):p.read_bytes() for p in source.rglob('*') if p.is_file()}
    def reject_network(*args, **kwargs):
        raise AssertionError('Offline preparation must not use network or live gates')
    monkeypatch.setattr(socket,'socket',reject_network)
    from srp_randomization import RandomizationStore
    from srp_governance.registry import DedupRegistry
    monkeypatch.setattr(RandomizationStore,'validate_assignment',reject_network)
    monkeypatch.setattr(DedupRegistry,'validate_exposure_receipt',reject_network)
    out=prepare(bundle,tmp_path.parent/(tmp_path.name+'-prepared'))
    witnesses=pd.read_csv(out/'allocation_witnesses.csv')
    row=witnesses.iloc[0]
    assert row.research_id==manifest['research_id']
    assert row.original_arm==manifest['assignment_arm']
    assert row.order_id==metadata['order_id']
    assert json.loads(row.weather_sequence)==manifest['weather_sequence']
    assert row.joint_cell_probability==pytest.approx(metadata['joint_cell_probability'])
    assert row.pre_measurement_receipt_id==manifest['pre_measurement_receipt_id']
    training=pd.read_csv(out/'runtime_training_receipts.csv')
    assert training.block_index.tolist()==list(range(8))
    assert training.evidence_mode.eq('synthetic').all()
    assert training.presentation_scope.eq('text_plan_preview').all()
    assert training.candidate_only.eq(True).all()
    assert training.iloc[-1]['kind']=='completed'
    milestones = pd.read_csv(out/'runtime_training_events.csv')
    assert [json.loads(value)['event_type'] for value in milestones.payload_json]==[
        'condition_training_exposed','condition_training_completed']
    assert pd.read_csv(out/'runtime_render_receipts.csv').empty
    assert pd.read_csv(out/'events.csv').empty
    assert pd.read_csv(out/'participant_modules.csv').status.eq('MODULE_NOT_OBSERVED').all()
    report=json.loads((out/'runtime_archive_review.json').read_text())
    assert report['sessions'][0]['replay_valid']
    assert report['sessions'][0]['training_exposure_count']==report['sessions'][0]['training_completion_count']==1
    assert report['missing_exposure_event_proves_unexposed'] is False
    assert report['unindexed_research_ids']==[]
    assert report['research_acceptance'] is False
    assert report['clock_mapping_inferred'] is False
    assert before=={p.relative_to(source):p.read_bytes() for p in source.rglob('*') if p.is_file()}


@pytest.mark.parametrize('change', ['condition', 'order_id', 'randomized'])
def test_normalized_table_cannot_replace_original_assignment(archived_bundle,tmp_path,change):
    bundle,_,_,_=archived_bundle
    def update(frame):
        value={'A':'B','B':'A'}[frame.loc[0,'condition']] if change=='condition' else (
            frame.loc[0,'order_id'] % 4 + 1 if change=='order_id' else False)
        frame.loc[0,change]=value
    rewrite_csv(bundle,'allocations',update)
    out=tmp_path.parent/(tmp_path.name+'-rejected')
    with pytest.raises(ValueError,match='ORIGINAL_ALLOCATION_MISMATCH'):
        prepare(bundle,out)
    assert not out.exists()


@pytest.mark.parametrize('failure', ['corrupt', 'unsealed'])
def test_archive_integrity_and_seal_are_required(archived_bundle,tmp_path,failure):
    bundle,_,_,source=archived_bundle
    if failure=='corrupt':
        path=next((source/'l1').glob('*.jsonl'))
        path.write_bytes(path.read_bytes().replace(b'"control_seq":1',b'"control_seq":9',1)+b'\n')
    else:
        # Test fixture only: retain the seal under a different name to model absent sealing.
        (source/'seal.json').rename(source/'test-unsealed.json')
    with pytest.raises(ValueError,match='INVALID_OR_NOT_SEALED'):
        prepare(bundle,tmp_path.parent/(tmp_path.name+'-invalid'))


def test_development_run_cannot_be_relabelled_as_real_formal_cohort(archived_bundle,tmp_path):
    bundle,_,_,_=archived_bundle
    spec=bundle.parent/'analysis_spec.json';value=json.loads(spec.read_text())
    value['evidence_class']='DEVELOPMENT_UNVERIFIED';write_json(spec,value)
    value=json.loads(bundle.read_text())
    next(a for a in value['artifacts'] if a['artifact_id']=='configuration')['content_sha256']=digest(spec)
    write_json(bundle,value)
    with pytest.raises(ValueError,match='CANNOT_ESTABLISH_FORMAL_COHORT'):
        prepare(bundle,tmp_path.parent/(tmp_path.name+'-relabelled'))


def test_index_must_bind_the_existing_sealed_archive_identity(archived_bundle,tmp_path):
    bundle,_,_,_=archived_bundle
    rewrite_csv(bundle,'runtime_index',lambda data:data.__setitem__('archive_hash','sha256:'+'0'*64))
    with pytest.raises(ValueError,match='RUNTIME_ARCHIVE_IDENTITY_MISMATCH'):
        prepare(bundle,tmp_path.parent/(tmp_path.name+'-wrong-archive'))


def test_exit_keeps_original_allocation_and_post_measurement_without_G_or_X(preview,tmp_path):
    bundle,manifest,_,_=make_archived_bundle(preview,tmp_path,aborted=True)
    rows=[dict(research_id=manifest['research_id'],instrument='PANAS',form_id='SYNTHETIC_GENERAL_PANAS20',
          timepoint='post',item_id=f'{scale}{i}',value=value,response_status='RESPONDED',
          measured_at='2026-11-06T12:00:00+08:00',measurement_delay_s=0)
          for scale,value in [('N',2),('P',3)] for i in range(10)]
    path=bundle.parent/'questionnaires.csv';pd.DataFrame(rows).to_csv(path,index=False)
    value=json.loads(bundle.read_text())
    next(a for a in value['artifacts'] if a['artifact_id']=='questionnaires')['content_sha256']=digest(path)
    write_json(bundle,value)
    out=prepare(bundle,tmp_path.parent/(tmp_path.name+'-exit'))
    person=pd.read_csv(out/'participants.csv').iloc[0]
    assert person.NA_post==20 and pd.isna(person.NA_pre)
    assert person.randomized and person.withdrawn and not person.completed
    session=json.loads((out/'runtime_archive_review.json').read_text())['sessions'][0]
    assert session['core_status']=='ABORTED' and session['declared_withdrawn']
    assert pd.read_csv(out/'events.csv').empty


@pytest.mark.parametrize('phase,display_count', [('before_first_display',0),('after_first_display',1)])
def test_teaching_exit_keeps_exposure_original_allocation_and_no_completion(preview,tmp_path,monkeypatch,phase,display_count):
    bundle,manifest,metadata,source = make_archived_bundle(preview,tmp_path,teaching_exit=phase)
    core,_,_,_ = preview
    registry = core.core.dependencies.exposure_gate.registry
    from srp_governance.registry import Stage
    repeat = registry.check_and_reserve('+8613912345678',Stage.STAGE_1,'data-admin')
    assert not repeat.allowed and repeat.reason_code=='PRIOR_EXPOSURE'
    reader = ReplayReader.open(tmp_path/'sessions',manifest['session_id'])
    exposed = next(r for r in reader.iter_l1('session_event') if r['payload']['event_type']=='condition_training_exposed')
    from srp_randomization import RandomizationStore
    def no_external_call(*args,**kwargs):
        raise AssertionError('Offline analysis cannot reveal or revalidate a live gate')
    monkeypatch.setattr(RandomizationStore,'allocate_and_reveal',no_external_call)
    monkeypatch.setattr(RandomizationStore,'validate_assignment',no_external_call)
    monkeypatch.setattr(type(registry),'validate_exposure_receipt',no_external_call)
    out = prepare(bundle,tmp_path.parent/(tmp_path.name+'-teaching-exit'))
    participant = pd.read_csv(out/'participants.csv').iloc[0]
    assert participant.randomized and participant.withdrawn and not participant.completed
    witness = pd.read_csv(out/'allocation_witnesses.csv').iloc[0]
    assert witness.allocation_index==manifest['allocation_index'] and witness.order_id==metadata['order_id']
    assert len(pd.read_csv(out/'runtime_training_receipts.csv'))==display_count
    milestones = pd.read_csv(out/'runtime_training_events.csv')
    assert len(milestones)==1
    row = milestones.iloc[0]
    assert row.source_record_id==exposed['record_id']
    assert row.event_id==exposed['payload']['event_id']
    assert json.loads(row.payload_json)==exposed['payload']
    assert row.recorded_python_monotonic_ns==exposed['recorded_monotonic_ns']
    session = json.loads((out/'runtime_archive_review.json').read_text())['sessions'][0]
    assert session['training_exposure_count']==1 and session['training_completion_count']==0
    assert session['core_status']=='ABORTED' and session['completed_modules']==[]
    assert pd.read_csv(out/'events.csv').empty
