"""Development 2.4 binds pre-measurement and separate text-preview display receipts."""
from copy import deepcopy
from typing import Mapping

from . import runtime_contract as _v21
from . import runtime_contract_v22 as _v22
from . import runtime_contract_v23 as _v23

SCHEMA_VERSION = '2.4'
ContractValidationError = _v21.ContractValidationError
MESSAGE_TYPES = _v23.MESSAGE_TYPES | {'training_receipt'}
KNOWN_FIELDS = {
    **_v23.KNOWN_FIELDS,
    'session_manifest': (*_v23.KNOWN_FIELDS['session_manifest'], 'pre_measurement_receipt_id'),
    'training_receipt': ('schema_version', 'message_type', 'receipt_id', 'session_id', 'event_id',
                         'material_version', 'block_index', 'kind', 'unity_frame',
                         'rendered_monotonic_ns', 'evidence_mode'),
}
TRAINING_FIELDS = ('action', 'material_version', 'assignment_arm', 'block_index', 'block_id',
                   'heading', 'body', 'duration_seconds', 'candidate_only', 'presentation_scope')


def _validate_training_control(payload):
    _v21._require_keys(payload, _v21.KNOWN_FIELDS['control_event'])
    for key in ('session_id', 'event_id', 'clock_domain_id'):
        _v21._require_nonempty_string(payload, key)
    for key in ('control_seq', 'issued_monotonic_ns', 'effective_monotonic_ns'):
        _v21._require_integer(payload, key)
    if payload['effective_monotonic_ns'] < payload['issued_monotonic_ns']:
        _v21._fail('INVALID_TIME_ORDER', 'control effective before issued')
    _v21._require_type(payload, 'payload', Mapping)
    training = payload['payload']
    _v21._require_keys(training, TRAINING_FIELDS)
    _v21._reject_unknown_keys(training, set(TRAINING_FIELDS), 'training')
    for key in ('material_version', 'heading', 'body', 'block_id'):
        _v21._require_nonempty_string(training, key)
    for key in ('block_index', 'duration_seconds'):
        _v21._require_integer(training, key)
    _v21._require_enum(training, 'assignment_arm', set(_v23.ARM_CUES))
    _v21._require_enum(training, 'action', {'show', 'complete'})
    if training['candidate_only'] is not True or training['presentation_scope'] != 'text_plan_preview':
        _v21._fail('TRAINING_PREVIEW_SCOPE_REQUIRED', 'candidate_only/presentation_scope')
    index, block = training['block_index'], training['block_id']
    if training['action'] == 'complete':
        valid = index == 7 and block == 'completed' and training['duration_seconds'] == 0
    else:
        expected = {0: 'intro', 5: 'unavailable', 6: 'recap'}
        valid = (index in expected and block == expected[index] and training['duration_seconds'] == 20
                 or 1 <= index <= 4 and block in _v21.WEATHERS and training['duration_seconds'] == 30)
    if not valid:
        _v21._fail('TRAINING_BLOCK_INVALID', 'action/block_index/block_id/duration_seconds')


def validate_and_filter(message_type, payload):
    if not isinstance(message_type, str) or message_type not in MESSAGE_TYPES:
        _v21._fail('UNKNOWN_MESSAGE_TYPE', str(message_type))
    if not isinstance(payload, Mapping):
        _v21._fail('INVALID_TYPE', 'payload')
    _v21._require_keys(payload, ('schema_version', 'message_type'))
    if payload['schema_version'] != SCHEMA_VERSION:
        _v21._fail('UNSUPPORTED_VERSION', str(payload['schema_version']))
    if payload['message_type'] != message_type:
        _v21._fail('MESSAGE_TYPE_MISMATCH', str(payload['message_type']))
    if message_type == 'session_manifest':
        _v21._require_keys(payload, KNOWN_FIELDS[message_type])
        _v21._validate_manifest(payload)
        _v22._validate_manifest(payload)
        _v21._require_nonempty_string(payload, 'pre_measurement_receipt_id')
        if payload['runtime_mode'] not in ('dev_mock', 'dev_replay'):
            _v21._fail('CANDIDATE_FORMAL_FORBIDDEN', 'runtime_mode')
        if payload['study_stage'] != 'stage_1' or payload['randomization_version'] != '2.1':
            _v21._fail('PRE_MEASUREMENT_VERSION_REQUIRED', 'study_stage/randomization_version')
        expected = _v23.ARM_CUES.get(payload['assignment_arm'])
        if expected is None or payload['cue_mode'] != expected:
            _v21._fail('ASSIGNMENT_CUE_MISMATCH', 'assignment_arm/cue_mode')
        if payload['strategy_version'] is not None:
            _v21._fail('STRATEGY_VERSION_FORBIDDEN', 'strategy_version')
    elif message_type == 'training_receipt':
        _v21._require_keys(payload, KNOWN_FIELDS[message_type])
        for key in ('receipt_id', 'session_id', 'event_id', 'material_version'):
            _v21._require_nonempty_string(payload, key)
        for key in ('block_index', 'unity_frame', 'rendered_monotonic_ns'):
            _v21._require_integer(payload, key)
        _v21._require_enum(payload, 'kind', {'presented', 'completed'})
        _v21._require_enum(payload, 'evidence_mode', {'rendered', 'synthetic'})
        if payload['block_index'] > 7:
            _v21._fail('OUT_OF_RANGE', 'block_index')
    elif message_type == 'control_event' and payload.get('event_type') == 'training':
        _validate_training_control(payload)
    elif message_type == 'control_event' and payload.get('event_type') == 'prepare':
        _v23.validate_and_filter(message_type, {**payload, 'schema_version': '2.3'})
        _v21._require_keys(payload['payload'], ('manifest',))
        manifest = validate_and_filter('session_manifest', payload['payload']['manifest'])
        if manifest['session_id'] != payload['session_id']:
            _v21._fail('PREPARE_SESSION_MISMATCH', 'manifest.session_id')
    else:
        # The unchanged 2.3 message shapes are reused, with only the version tag changed.
        _v23.validate_and_filter(message_type, {**payload, 'schema_version': '2.3'})
    return {key: deepcopy(payload[key]) for key in KNOWN_FIELDS[message_type] if key in payload}
