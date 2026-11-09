"""Generate development 2.4 without rewriting the recorded 2.3 contract."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def build():
    schema = json.loads((ROOT / 'runtime-contract-v2.3.schema.json').read_text(encoding='utf-8'))
    schema['$id'] = 'https://srp.local/contracts/runtime-contract-v2.4.schema.json'
    schema['title'] = 'SRP Runtime v2.4 pre-measurement and text-preview teaching development contract'
    for definition in schema['$defs'].values():
        if 'schema_version' in definition.get('properties', {}):
            definition['properties']['schema_version'] = {'const': '2.4'}
    manifest = schema['$defs']['session_manifest']
    manifest['required'].append('pre_measurement_receipt_id')
    manifest['properties']['pre_measurement_receipt_id'] = {'type': 'string', 'minLength': 1}
    manifest['properties']['randomization_version'] = {'const': '2.1'}
    training = {
        'type': 'object', 'additionalProperties': False,
        'properties': {
            'action': {'enum': ['show', 'complete']},
            'material_version': {'type': 'string', 'minLength': 1},
            'assignment_arm': {'enum': ['fixed_open_loop', 'native_bounded_adaptive']},
            'block_index': {'type': 'integer', 'minimum': 0, 'maximum': 7},
            'block_id': {'type': 'string', 'minLength': 1},
            'heading': {'type': 'string', 'minLength': 1},
            'body': {'type': 'string', 'minLength': 1},
            'duration_seconds': {'type': 'integer', 'minimum': 0},
            'candidate_only': {'const': True},
            'presentation_scope': {'const': 'text_plan_preview'},
        },
        'oneOf': [],
    }
    training['required'] = list(training['properties'])
    for index, block, seconds, action in [(0, 'intro', 20, 'show'), (5, 'unavailable', 20, 'show'),
                                           (6, 'recap', 20, 'show'), (7, 'completed', 0, 'complete')]:
        training['oneOf'].append({'properties': {'action': {'const': action}, 'block_index': {'const': index},
                                                'block_id': {'const': block}, 'duration_seconds': {'const': seconds}}})
    training['oneOf'].append({'properties': {'action': {'const': 'show'}, 'block_index': {'minimum': 1, 'maximum': 4},
                                             'block_id': {'enum': ['storm', 'heat', 'snow', 'fade']},
                                             'duration_seconds': {'const': 30}}})
    schema['$defs']['training_payload'] = training
    control = schema['$defs']['control_event']
    control['properties']['event_type']['enum'].append('training')
    control.setdefault('allOf', []).append({
        'if': {'properties': {'event_type': {'const': 'training'}}, 'required': ['event_type']},
        'then': {'properties': {'payload': {'$ref': '#/$defs/training_payload'}}},
    })
    control['allOf'].append({
        'if': {'properties': {'event_type': {'const': 'prepare'}}, 'required': ['event_type']},
        'then': {'properties': {'payload': {'type': 'object', 'required': ['manifest'],
                                           'properties': {'manifest': {'$ref': '#/$defs/session_manifest'}}}}},
    })
    receipt = {
        'type': 'object', 'properties': {
            'schema_version': {'const': '2.4'}, 'message_type': {'const': 'training_receipt'},
            **{key: {'type': 'string', 'minLength': 1} for key in ('receipt_id', 'session_id', 'event_id', 'material_version')},
            'block_index': {'type': 'integer', 'minimum': 0, 'maximum': 7},
            'kind': {'enum': ['presented', 'completed']},
            'unity_frame': {'type': 'integer', 'minimum': 0},
            'rendered_monotonic_ns': {'type': 'integer', 'minimum': 0},
            'evidence_mode': {'enum': ['rendered', 'synthetic']},
        },
    }
    receipt['required'] = list(receipt['properties'])
    schema['$defs']['training_receipt'] = receipt
    schema['oneOf'].append({'$ref': '#/$defs/training_receipt'})
    return schema


if __name__ == '__main__':
    (ROOT / 'runtime-contract-v2.4.schema.json').write_text(json.dumps(build(), indent=2) + '\n', encoding='utf-8')
