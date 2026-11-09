"""Synthetic 2.4 control fixtures; no device, rendering, or participant evidence."""
from copy import deepcopy
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
MODULES = ROOT.parents[1]
sys.path.insert(0, str(MODULES))
from communication.contracts.generate_v23_consumer_fixtures import build as previous_build, control_trace as previous_trace
from srp_session_core import GateReceipt, OperatorRequest, RuntimeDependencies, SessionCore
from srp_session_core.models import PreparedWilliamsAssignmentBundle


class SyntheticExposure:
    formal_capable = False
    requires_condition_training_exposure = True

    def record_training_exposure(self, manifest, assignment):
        return GateReceipt('exposure', 'SYNTHETIC-EXPOSURE-V24', False)

    def validate_training_exposure(self, manifest, assignment, receipt):
        assert receipt == GateReceipt('exposure', 'SYNTHETIC-EXPOSURE-V24', False)


def control_trace(arm):
    manifest = deepcopy(previous_trace(arm)[0]['payload']['manifest'])
    manifest.update(schema_version='2.4', session_id='S-SYNTHETIC-V24', randomization_version='2.1',
                    pre_measurement_receipt_id='SYNTHETIC-PRE-MEASUREMENT-V24')
    assignment = PreparedWilliamsAssignmentBundle(
        allocation_index=manifest['allocation_index'], randomization_list_hash=manifest['randomization_list_hash'],
        weather_sequence=tuple(manifest['weather_sequence']), reservation_id='RSV-SYNTHETIC-V24',
        permit_id='PERMIT-SYNTHETIC-V24', pre_measurement_receipt_id=manifest['pre_measurement_receipt_id'],
        allocation_metadata=dict(block_size=8, order_id=1, remaining_cells_before=8,
            arm_behavior_probability=.5, joint_cell_probability=.125, order_probability_given_arm=.25))
    deps = RuntimeDependencies.development()
    deps.exposure_gate = SyntheticExposure()
    core = SessionCore(dependencies=deps)
    controls = list(core.prepare(manifest, assignment, 0).control_events)

    def acknowledge(event, now):
        core.confirm_delivery(dict(schema_version='2.4', message_type='ack', session_id=manifest['session_id'],
            event_id=event['event_id'], received_monotonic_ns=now, applied_monotonic_ns=now,
            unity_frame=1, result='applied', error_code=None), now)

    acknowledge(controls[0], 0)
    material = json.loads((MODULES.parent / 'tasks/U12-03/outputs/teaching-v2-candidate.json').read_text(encoding='utf-8'))
    event = core.begin_condition_training(material, 1).control_events[0]
    controls.append(event)
    now = 2
    for index in range(8):
        acknowledge(event, now)
        core.confirm_delivery(dict(schema_version='2.4', message_type='training_receipt',
            receipt_id=f'SYNTHETIC-DISPLAY-{index}', session_id=manifest['session_id'],
            event_id=event['event_id'], material_version=material['material_version'], block_index=index,
            kind='completed' if index == 7 else 'presented', unity_frame=index + 2,
            rendered_monotonic_ns=now, evidence_mode='synthetic'), now)
        if index < 7:
            now = core.training_progress()['next_deadline_ns']
            event = core.advance_condition_training(now).control_events[0]
            controls.append(event)
    controls.extend(core.apply_operator_request(OperatorRequest('SYNTHETIC-START-V24', 'start'), now + 1).control_events)
    controls.extend(core.advance(now + 800_000_000_001).control_events)
    return controls


def build():
    previous = previous_build()
    fixed, adaptive = control_trace('fixed_open_loop'), control_trace('native_bounded_adaptive')
    cases = []

    def add(name, kind, value, accepted=True, schema=None):
        cases.append(dict(name=name, kind=kind, schema=schema or value['schema_version'], accepted=accepted,
                          raw=json.dumps(value, ensure_ascii=True, separators=(',', ':'))))

    for arm, controls in [('fixed', fixed), ('adaptive', adaptive)]:
        add(arm + '-prepare-v24', 'control', controls[0])
        for event in controls[1:9]:
            add(arm + '-training-' + str(event['payload']['block_index']), 'control', event)
    for name, changes in [('missing-pre-ref', {'pre_measurement_receipt_id': None}),
                           ('numeric-pre-ref', {'pre_measurement_receipt_id': 1}),
                           ('bad-weather-sequence', {'weather_sequence': ['storm'] * 4}),
                           ('old-allocation', {'randomization_version': '2.0'}),
                           ('wrong-arm-cue', {'cue_mode': 'scene_native'}),
                           ('formal', {'runtime_mode': 'formal_stage_1', 'source_policy': 'real'})]:
        event = deepcopy(fixed[0]); event['payload']['manifest'].update(changes)
        add(name, 'control', event, False)
    for name, changes in [('not-candidate', {'candidate_only': False}),
                           ('wrong-scope', {'presentation_scope': 'formal_training'}),
                           ('bad-index', {'block_index': 8}), ('missing-duration', {'duration_seconds': None}),
                           ('bad-duration', {'duration_seconds': 30}), ('unknown-action', {'action': 'understood'})]:
        event = deepcopy(fixed[1]); event['payload'].update(changes)
        add(name, 'control', event, False)
    event = deepcopy(fixed[1]); event['payload']['unreviewed'] = True
    add('extra-training-field', 'control', event, False)
    for field in ('body', 'heading', 'material_version'):
        event = deepcopy(fixed[1]); del event['payload'][field]
        add('missing-' + field, 'control', event, False)
    base = json.loads((ROOT / 'fixtures-v2.2/valid/telemetry-fade-inhale-2.json').read_text())
    base.update(schema_version='2.4', runtime_mode='dev_replay', policy_decision_id=None)
    add('telemetry-v24', 'telemetry', base)
    for name, changes in [('formal-telemetry', {'runtime_mode': 'formal_stage_1'}),
                           ('bad-step', {'target_step_id': 'hold_1'}),
                           ('stale-policy', {'policy_decision_id': 'SYNTHETIC-OLD'})]:
        event = deepcopy(base); event.update(changes)
        add(name, 'telemetry', event, False)
    cases.extend(previous['cases'])
    variants = []

    def variant(name, controls, confirm_rendered=True):
        variants.append(dict(name=name, controls=[json.dumps(row, separators=(',', ':')) for row in controls],
                             accepted=False, confirm_rendered=confirm_rendered))

    variant('skip-intro', [fixed[0], fixed[2]])
    variant('switch-condition', [fixed[0], adaptive[1]])
    variant('early-start', [fixed[0], fixed[9]])
    variant('ack-is-not-display', fixed[:3], confirm_rendered=False)
    event = deepcopy(fixed[2]); event['payload']['block_id'] = 'heat'
    variant('wrong-weather-order', [*fixed[:2], event])
    event = deepcopy(fixed[2]); event['payload']['material_version'] = 'OTHER'
    variant('material-switch', [*fixed[:2], event])
    return dict(scope='SYNTHETIC_DEVELOPMENT_NO_RENDERING_OR_PARTICIPANTS', cases=cases,
        control_trace=[json.dumps(row, separators=(',', ':')) for row in fixed], mirror_cases=variants,
        legacy_control_traces=[*previous['legacy_control_traces'], dict(schema='2.3', expected_last_module='snow',
            controls=[json.dumps(row, separators=(',', ':')) for row in previous_trace('fixed_open_loop')])])


if __name__ == '__main__':
    target = ROOT / 'consumer-fixtures/v2.4/unity/cases.json'
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(build(), indent=2) + '\n', encoding='utf-8')
    print('WROTE synthetic 2.4 consumer fixtures')
