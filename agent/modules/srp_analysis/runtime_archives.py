"""Read sealed runtime originals; command and receipt clocks remain separate."""
import json

import pandas as pd

from randomization.srp_randomization.williams_candidate import ORDERS
from srp_session_store import ReplayReader, SessionReplayer
from .io import safe_input


FACT_COLUMNS = ['research_id', 'session_id', 'source_record_id',
                'recorded_python_monotonic_ns', 'event_id', 'payload_json']
TRAINING_COLUMNS = ['research_id', 'session_id', 'source_record_id',
                    'recorded_python_monotonic_ns', 'event_id', 'receipt_id',
                    'block_index', 'kind', 'material_version', 'evidence_mode',
                    'unity_frame', 'rendered_monotonic_ns', 'schema_version',
                    'presentation_scope', 'candidate_only']


def read_runtime_archives(index, base, allocations, evidence_class):
    required = {'research_id', 'session_id', 'archive_ref', 'archive_hash'}
    if not required.issubset(index) or index[list(required)].isna().any().any():
        raise ValueError('RUNTIME_ARCHIVE_INDEX_COLUMNS_MISSING')
    if index.research_id.duplicated().any() or index.session_id.duplicated().any():
        raise ValueError('DUPLICATE_RUNTIME_ARCHIVE_SESSION')
    if not index.research_id.isin(allocations.research_id).all():
        raise ValueError('RUNTIME_ARCHIVE_WITHOUT_ALLOCATION')
    witnesses, controls, training, training_events, rendered, sessions = [], [], [], [], [], []
    breath_receipts, breath_presentations = [], []
    bounded_contract_seen = False
    for row in index.itertuples():
        envelope = safe_input(base, row.archive_ref + '/archive.json')
        reader = ReplayReader.open(envelope.parent.parent.parent, row.session_id)
        if reader.path.resolve() != envelope.parent:
            raise ValueError('RUNTIME_ARCHIVE_REFERENCE_MISMATCH')
        integrity = reader.verify(mode='strict')
        if not integrity.valid or not integrity.sealed:
            raise ValueError('RUNTIME_ARCHIVE_INVALID_OR_NOT_SEALED')
        # Bind the existing P-02 sealed identity into the existing bundle identity.
        seal = json.loads((envelope.parent / 'seal.json').read_text(encoding='utf-8'))
        if row.archive_hash != seal['archive_hash']:
            raise ValueError('RUNTIME_ARCHIVE_IDENTITY_MISMATCH')
        replay = SessionReplayer(reader).replay_core()
        if not replay.valid:
            raise ValueError('RUNTIME_ARCHIVE_REPLAY_MISMATCH')
        manifest = reader.envelope['manifest']
        if manifest['schema_version'] not in ('2.3', '2.4', '2.5'):
            raise ValueError('RUNTIME_ARCHIVE_REQUIRES_WILLIAMS_CONTRACT')
        bounded_contract_seen = bounded_contract_seen or manifest['schema_version'] == '2.5'
        if row.research_id != manifest['research_id']:
            raise ValueError('RUNTIME_ARCHIVE_RESEARCH_ID_MISMATCH')
        allocated = allocations.loc[allocations.research_id.eq(row.research_id)].iloc[0]
        if (allocated.cohort == 'formal' and evidence_class != 'SYNTHETIC'
                and manifest['runtime_mode'].startswith('dev_')):
            raise ValueError('DEVELOPMENT_ARCHIVE_CANNOT_ESTABLISH_FORMAL_COHORT')
        records = list(reader.iter_l1())
        contexts = [r['payload'] for r in records if r['record_type'] == 'manifest_context']
        if len(contexts) != 1 or not any(r['record_type'] == 'control_event'
                and r['payload']['event_type'] == 'prepare' for r in records):
            raise ValueError('RUNTIME_ARCHIVE_PREPARED_ASSIGNMENT_MISSING')
        assignment = contexts[0]['assignment']
        metadata = assignment['allocation_metadata']
        condition = {'fixed_open_loop': 'A', 'native_bounded_adaptive': 'B'}[manifest['assignment_arm']]
        if (allocated.condition != condition or allocated.order_id != metadata['order_id']
                or not allocated.randomized
                or tuple(manifest['weather_sequence']) != ORDERS[metadata['order_id'] - 1]):
            raise ValueError('RUNTIME_ARCHIVE_ORIGINAL_ALLOCATION_MISMATCH')
        witnesses.append(dict(research_id=row.research_id, session_id=row.session_id,
            runtime_schema_version=manifest['schema_version'], randomization_version=manifest['randomization_version'],
            archive_hash=row.archive_hash, original_arm=manifest['assignment_arm'], condition=condition,
            weather_sequence=json.dumps(manifest['weather_sequence'], separators=(',', ':')),
            allocation_index=assignment['allocation_index'], randomization_list_hash=assignment['randomization_list_hash'],
            randomization_stratum=manifest['randomization_stratum'], randomization_block=manifest['randomization_block'],
            pre_measurement_receipt_id=assignment.get('pre_measurement_receipt_id'), **metadata))
        training_controls = {r['payload']['event_id']: r['payload']['payload'] for r in records
                             if r['record_type'] == 'control_event' and r['payload']['event_type'] == 'training'}
        milestones = {'condition_training_exposed': 0, 'condition_training_completed': 0}
        for record in records:
            kind, payload = record['record_type'], record['payload']
            source = dict(research_id=row.research_id, session_id=row.session_id,
                source_record_id=record['record_id'], recorded_python_monotonic_ns=record['recorded_monotonic_ns'])
            if kind in ('control_event', 'render_receipt'):
                fact = dict(**source, event_id=payload['event_id'],
                            payload_json=json.dumps(payload, ensure_ascii=False, sort_keys=True))
                if kind == 'control_event':
                    controls.append(dict(**fact, event_type=payload['event_type'],
                        clock_domain_id=payload['clock_domain_id'],
                        issued_monotonic_ns=payload['issued_monotonic_ns'],
                        effective_monotonic_ns=payload['effective_monotonic_ns']))
                else:
                    rendered.append(fact)
            elif kind == 'training_receipt':
                control = training_controls[payload['event_id']]
                training.append({**source, **payload, 'presentation_scope': control['presentation_scope'],
                                 'candidate_only': control['candidate_only']})
            elif kind == 'breath_receipt':
                breath_receipts.append(dict(**source, event_id=payload['event_id'],
                    payload_json=json.dumps(payload, ensure_ascii=False, sort_keys=True)))
            elif kind == 'session_event' and payload['event_type'] == 'breath_presentation_reported':
                breath_presentations.append(dict(**source, event_id=payload['event_id'],
                    payload_json=json.dumps(payload, ensure_ascii=False, sort_keys=True)))
            elif kind == 'session_event' and payload['event_type'] in milestones:
                training_events.append(dict(**source, event_id=payload['event_id'],
                    payload_json=json.dumps(payload, ensure_ascii=False, sort_keys=True)))
                milestones[payload['event_type']] += 1
        summary = next(r['payload'] for r in records if r['record_type'] == 'session_summary')
        sessions.append(dict(research_id=row.research_id, session_id=row.session_id,
            archive_ref=row.archive_ref, archive_hash=row.archive_hash, runtime_mode=manifest['runtime_mode'],
            runtime_schema_version=manifest['schema_version'], source_policy=manifest['source_policy'],
            sealed=True, replay_valid=True, operation_count=replay.operation_count,
            core_status=summary['status'], core_reason_code=summary['reason_code'],
            completed_modules=summary['completed_modules'],
            declared_completed=bool(allocated.completed), declared_withdrawn=bool(allocated.withdrawn),
            training_exposure_count=milestones['condition_training_exposed'],
            training_completion_count=milestones['condition_training_completed'],
            training_receipt_count=sum(r['record_type'] == 'training_receipt' for r in records),
            render_receipt_count=sum(r['record_type'] == 'render_receipt' for r in records)))
        if manifest['schema_version'] == '2.5':
            sessions[-1].update(
                breath_receipt_count=sum(r['record_type'] == 'breath_receipt' for r in records),
                breath_presentation_count=sum(r['record_type'] == 'session_event' and
                    r['payload']['event_type'] == 'breath_presentation_reported' for r in records))
    tables = {'allocation_witnesses': pd.DataFrame(witnesses),
              'runtime_control_facts': pd.DataFrame(controls),
              'runtime_training_receipts': pd.DataFrame(training, columns=TRAINING_COLUMNS),
              'runtime_training_events': pd.DataFrame(training_events, columns=FACT_COLUMNS),
              'runtime_render_receipts': pd.DataFrame(rendered, columns=FACT_COLUMNS)}
    if bounded_contract_seen:
        tables['runtime_breath_receipts'] = pd.DataFrame(breath_receipts, columns=FACT_COLUMNS)
        tables['runtime_breath_presentations'] = pd.DataFrame(breath_presentations, columns=FACT_COLUMNS)
    report = dict(sessions=sessions, unindexed_research_ids=sorted(set(allocations.research_id) - set(index.research_id)),
        witness_scope='ARCHIVED_VALUES_REPLAY_VALIDATED_NOT_FULL_RANDOMIZATION_LIST_AUDIT',
        pre_measurement_scope='ARCHIVED_REFERENCE_NOT_QUESTIONNAIRE_SOURCE_VALIDATION',
        evidence_class=evidence_class, research_acceptance=False, clock_mapping_inferred=False,
        actual_G_or_X_inferred=False, teaching_desktop_visibility_verified=False)
    report['training_events_scope'] = 'ARCHIVED_EXPOSURE_REGISTRATION_AND_FLOW_COMPLETION_NOT_DISPLAY_OR_COMPREHENSION'
    report['missing_exposure_event_proves_unexposed'] = False
    if bounded_contract_seen:
        report['breath_receipts_scope'] = 'RAW_DELIVERIES_SEPARATE_FROM_ACCEPTED_SOFTWARE_REPORTS_NOT_EFFECTIVE_G'
        report['whole_cycle_presentation_inferred'] = False
    return tables, report
