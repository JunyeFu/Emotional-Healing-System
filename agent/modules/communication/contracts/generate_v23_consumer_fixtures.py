"""Synthetic cases for the real Unity codec and TD telemetry adapter."""
from copy import deepcopy
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
MODULES = ROOT.parents[1]
sys.path.insert(0, str(MODULES))
from srp_session_core import GateReceipt, OperatorRequest, RuntimeDependencies, SessionCore, load_breath_protocol_config
from srp_session_core.models import WilliamsAssignmentBundle


class _SyntheticTrainingGate:
    formal_capable = False
    requires_condition_training_exposure = True

    def record_training_exposure(self, manifest, assignment):
        return GateReceipt('exposure', 'SYNTHETIC-EXPOSURE-V23', False)

    def validate_training_exposure(self, manifest, assignment, receipt):
        assert receipt == GateReceipt('exposure', 'SYNTHETIC-EXPOSURE-V23', False)


def control_trace(arm):
    manifest = json.loads((MODULES / 'srp_session_core/fixtures/golden/four-module-trace-v1.json').read_text())['manifest']
    config = load_breath_protocol_config()
    manifest.update(schema_version='2.3', session_id='S-SYNTHETIC-V23',
                    assignment_arm=arm, cue_mode='abstract_pacer' if arm == 'fixed_open_loop' else 'scene_native',
                    randomization_version='2.0', randomization_list_hash='sha256:' + 'c' * 64,
                    weather_sequence=['storm', 'heat', 'fade', 'snow'],
                    breath_protocol_config_version=config.breath_protocol_config_version,
                    breath_protocol_config_hash=config.config_hash)
    assignment = WilliamsAssignmentBundle(
        allocation_index=manifest['allocation_index'], randomization_list_hash=manifest['randomization_list_hash'],
        weather_sequence=tuple(manifest['weather_sequence']), reservation_id='RSV-SYNTHETIC-V23',
        permit_id='PERMIT-SYNTHETIC-V23', allocation_metadata={
            'block_size': 8, 'order_id': 1, 'remaining_cells_before': 8,
            'arm_behavior_probability': .5, 'joint_cell_probability': .125, 'order_probability_given_arm': .25,
        },
    )
    deps = RuntimeDependencies.development()
    deps.exposure_gate = _SyntheticTrainingGate()
    core = SessionCore(dependencies=deps)
    controls = list(core.prepare(manifest, assignment, 0).control_events)
    core.record_condition_training_exposure('SYNTHETIC-TRAINING-V23', 1)
    controls.extend(core.apply_operator_request(OperatorRequest('SYNTHETIC-START', 'start'), 2).control_events)
    controls.extend(core.advance(800_000_000_002).control_events)
    return controls


def build():
    cases = []

    def add(name, kind, value, accepted=True, schema=None):
        cases.append({'name': name, 'kind': kind, 'schema': schema or value['schema_version'],
                      'accepted': accepted, 'raw': json.dumps(value, ensure_ascii=True, separators=(',', ':'))})

    fixed = control_trace('fixed_open_loop')
    adaptive = control_trace('native_bounded_adaptive')
    add('fixed-prepare-v23', 'control', fixed[0])
    add('adaptive-prepare-v23', 'control', adaptive[0])
    base = json.loads((ROOT / 'fixtures-v2.2/valid/telemetry-fade-inhale-2.json').read_text())
    base.update(schema_version='2.3', runtime_mode='dev_replay', session_id='S-SYNTHETIC-V23', policy_decision_id=None)
    add('telemetry-v23', 'telemetry', base)
    for name, changes in [('formal-telemetry', {'runtime_mode': 'formal_stage_1'}),
                           ('bad-step', {'target_step_id': 'hold_1'}),
                           ('unknown-version', {'schema_version': '9.9'}),
                           ('stale-policy-reference', {'policy_decision_id': 'SYNTHETIC-STALE-POLICY'})]:
        item = deepcopy(base); item.update(changes)
        add(name, 'telemetry', item, False)
    item = deepcopy(base); del item['target_step_id']
    add('missing-step', 'telemetry', item, False)
    for name, changes in [
        ('formal-prepare', {'runtime_mode': 'formal_stage_1', 'source_policy': 'real'}),
        ('wrong-inner-version', {'schema_version': '2.2'}),
        ('wrong-arm-cue', {'cue_mode': 'scene_native'}),
        ('wrong-stage', {'study_stage': 'stage_3'}),
        ('wrong-randomization', {'randomization_version': '1.0'}),
    ]:
        item = deepcopy(fixed[0]); item['payload']['manifest'].update(changes)
        add(name, 'control', item, False)
    for name, folder, filename, kind in [
        ('legacy-v21-control', 'fixtures/valid', 'control-event.json', 'control'),
        ('legacy-v21-telemetry', 'fixtures/valid', 'telemetry-frame.json', 'telemetry'),
        ('legacy-v22-control', 'fixtures-v2.2/valid', 'control-event.json', 'control'),
        ('legacy-v22-telemetry', 'fixtures-v2.2/valid', 'telemetry-fade-inhale-2.json', 'telemetry'),
    ]:
        item = json.loads((ROOT / folder / filename).read_text())
        if kind == 'control' and item['event_type'] == 'prepare' and 'manifest' not in item['payload']:
            add(name + '-missing-manifest-rejected', kind, item, False)
            version = item['schema_version']
            golden = json.loads((MODULES / 'srp_session_core/fixtures/golden/four-module-trace-v1.json').read_text())
            item = deepcopy(golden['control_events'][0])
            item['schema_version'] = version
            item['payload']['manifest']['schema_version'] = version
            if version == '2.2':
                config = load_breath_protocol_config()
                item['payload']['manifest'].update(breath_protocol_config_version=config.breath_protocol_config_version,
                                                 breath_protocol_config_hash=config.config_hash)
        if kind == 'telemetry' and item['schema_version'] == '2.1':
            add(name + '-formal-rejected', kind, item, False)
            item['runtime_mode'] = 'dev_replay'
        add(name, kind, item)
    original = json.loads((MODULES / 'srp_session_core/fixtures/golden/four-module-trace-v1.json').read_text())
    legacy = []
    for version in ('2.1', '2.2'):
        controls = deepcopy(original['control_events'])
        for row in controls:
            row['schema_version'] = version
            if row['event_type'] == 'prepare':
                manifest = row['payload']['manifest']
                manifest['schema_version'] = version
                if version == '2.2':
                    config = load_breath_protocol_config()
                    manifest.update(breath_protocol_config_version=config.breath_protocol_config_version,
                                    breath_protocol_config_hash=config.config_hash)
        legacy.append({'schema': version, 'expected_last_module': original['manifest']['weather_sequence'][-1],
                       'controls': [json.dumps(row, separators=(',', ':')) for row in controls]})
    return {'scope': 'SYNTHETIC_DEVELOPMENT_ONLY_NO_DEVICE_OR_RENDERING_EVIDENCE',
            'cases': cases, 'control_trace': [json.dumps(row, separators=(',', ':')) for row in fixed],
            'legacy_control_traces': legacy}


if __name__ == '__main__':
    target = ROOT / 'consumer-fixtures/v2.3/unity/cases.json'
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(build(), indent=2) + '\n', encoding='utf-8')
    print('WROTE', target.relative_to(MODULES), 'synthetic consumer cases')
