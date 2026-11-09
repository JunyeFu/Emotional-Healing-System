"""Generate the development-only whole-order allocation wire contract."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def build():
    schema = json.loads((ROOT / 'runtime-contract-v2.2.schema.json').read_text(encoding='utf-8'))
    schema['$id'] = 'https://srp.local/contracts/runtime-contract-v2.3.schema.json'
    schema['title'] = 'SRP Runtime v2.3 Williams development contract'
    schema['oneOf'] = [item for item in schema['oneOf'] if item['$ref'] != '#/$defs/policy_decision']
    del schema['$defs']['policy_decision']
    for definition in schema['$defs'].values():
        if 'schema_version' in definition.get('properties', {}):
            definition['properties']['schema_version'] = {'const': '2.3'}
    manifest = schema['$defs']['session_manifest']
    manifest['properties'].update(
        study_stage={'const': 'stage_1'}, randomization_version={'const': '2.0'},
        runtime_mode={'enum': ['dev_mock', 'dev_replay']}, strategy_version={'type': 'null'},
        assignment_arm={'enum': ['fixed_open_loop', 'native_bounded_adaptive']},
    )
    schema['$defs']['telemetry_frame']['properties']['runtime_mode'] = {'enum': ['dev_mock', 'dev_replay']}
    schema['$defs']['telemetry_frame']['properties']['policy_decision_id'] = {'type': 'null'}
    for arm, cue in [('fixed_open_loop', 'abstract_pacer'), ('native_bounded_adaptive', 'scene_native')]:
        manifest['allOf'].append({'if': {'properties': {'assignment_arm': {'const': arm}}, 'required': ['assignment_arm']},
                                  'then': {'properties': {'cue_mode': {'const': cue}}}})
    return schema


if __name__ == '__main__':
    (ROOT / 'runtime-contract-v2.3.schema.json').write_text(json.dumps(build(), indent=2) + '\n', encoding='utf-8')
