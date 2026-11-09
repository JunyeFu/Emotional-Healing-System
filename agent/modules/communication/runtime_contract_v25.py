"""Development 2.5: explicit bounded-cycle candidate plans, not render evidence."""
from copy import deepcopy
from typing import Mapping

from . import runtime_contract as _v21
from . import runtime_contract_v24 as _v24

SCHEMA_VERSION = '2.5'
ContractValidationError = _v21.ContractValidationError
MESSAGE_TYPES = _v24.MESSAGE_TYPES | {'breath_receipt'}
KNOWN_FIELDS = {**_v24.KNOWN_FIELDS,
    'session_manifest': (*_v24.KNOWN_FIELDS['session_manifest'], 'bounded_control_config'),
    'breath_receipt': ('schema_version', 'message_type', 'receipt_id', 'session_id', 'event_id',
        'cycle_instance_id', 'step_id', 'kind', 'client_instance_id', 'clock_domain_id',
        'unity_frame', 'rendered_monotonic_ns', 'evidence_mode', 'presentation_scope')}
PARAMETER_FIELDS = frozenset(('parameter_set_id', 'slowdown_limit', 'single_change_limit',
    'return_rate', 'rate_window_cycles', 'stability_window_cycles', 'phase_window_cycles',
    'rate_tolerance', 'phase_offset_min_ns', 'phase_span_limit_ns',
    'phase_alignment_tolerance_ns', 'freshness_limit_ns', 'buffer_single_limit_ns',
    'buffer_total_limit_ns', 'absolute_step_limits_seconds'))
BREATH_FIELDS = frozenset(('candidate_id', 'candidate_only', 'evidence_scope', 'module_id',
    'module_position', 'parameter_set_id', 'rule', 'mode', 'action', 'scale', 'reason',
    'requested_scale', 'actual_feedback_mode', 'used_cycle_ids', 'cycle_index',
    'cycle_instance_id', 'planned_start_ns', 'planned_end_ns', 'steps',
    'interrupted_cycle_instance_id', 'remaining_exposure_ns', 'buffer_elapsed_ns',
    'buffer_total_used_ns', 'buffer_remaining_ns', 'resume_transition_remaining_ns'))


def _integer(payload, key, minimum=0):
    if type(payload[key]) is not int:
        _v21._fail('INVALID_INTEGER', key)
    _v21._require_integer(payload, key, minimum)


def _validate_config(config):
    if not isinstance(config, Mapping):
        _v21._fail('INVALID_TYPE', 'bounded_control_config')
    keys = {'candidate_id', 'candidate_only', 'resume_transition_ns', 'modules'}
    _v21._require_keys(config, keys)
    _v21._reject_unknown_keys(config, keys, 'bounded_control_config')
    _v21._require_nonempty_string(config, 'candidate_id')
    _integer(config, 'resume_transition_ns')
    if config['candidate_only'] is not True:
        _v21._fail('BOUNDED_CANDIDATE_REQUIRED', 'candidate_only')
    if not isinstance(config['modules'], Mapping) or set(config['modules']) != set(_v21.WEATHERS):
        _v21._fail('BOUNDED_MODULES_REQUIRED', 'modules')
    for params in config['modules'].values():
        if not isinstance(params, Mapping):
            _v21._fail('INVALID_TYPE', 'module parameters')
        _v21._require_keys(params, PARAMETER_FIELDS)
        _v21._reject_unknown_keys(params, PARAMETER_FIELDS, 'module parameters')
        _v21._require_nonempty_string(params, 'parameter_set_id')
        for key in PARAMETER_FIELDS - {'parameter_set_id', 'absolute_step_limits_seconds'}:
            _v21._require_number(params, key)
            if params[key] < 0:
                _v21._fail('OUT_OF_RANGE', key)
            if key.endswith('_ns') or key.endswith('_cycles'):
                _integer(params, key,
                    minimum=1 if key.endswith('_cycles') or key == 'freshness_limit_ns' else 0)
        if not isinstance(params['absolute_step_limits_seconds'], Mapping):
            _v21._fail('INVALID_TYPE', 'absolute_step_limits_seconds')
        for key in params['absolute_step_limits_seconds']:
            _v21._require_number(params['absolute_step_limits_seconds'], key)


def _validate_breath(payload):
    _v21._validate_control({**payload, 'event_type': 'pause'})
    body = payload['payload']
    _v21._require_keys(body, BREATH_FIELDS)
    _v21._reject_unknown_keys(body, BREATH_FIELDS, 'breath_control')
    for key in ('candidate_id', 'module_id', 'parameter_set_id'):
        _v21._require_nonempty_string(body, key)
    _v21._require_enum(body, 'module_id', _v21.WEATHERS)
    _v21._require_enum(body, 'rule', {f'R{i:02d}' for i in range(1, 11)})
    _v21._require_enum(body, 'mode', {'IDEAL_TRACKING', 'SLOWDOWN', 'RETURN', 'PHASE_BUFFER',
        'NEUTRAL', 'PAUSED', 'RESUME_TRANSITION', 'ENDING', 'STOPPED'})
    _v21._require_enum(body, 'action', {'START_NEW_CYCLE', 'WITHDRAW', 'WAIT_NATURAL'})
    _v21._require_enum(body, 'actual_feedback_mode', {'NOT_PRESENTED', 'PERSONAL_RESPONSE',
        'UNAVAILABLE', 'NEUTRAL', 'NEUTRAL_RELIABLE_RESPONSE'})
    for key in ('module_position', 'remaining_exposure_ns', 'buffer_elapsed_ns',
                'buffer_total_used_ns', 'buffer_remaining_ns', 'resume_transition_remaining_ns'):
        _integer(body, key)
    _v21._require_number(body, 'scale')
    if body['scale'] < 0 or body['module_position'] > 3:
        _v21._fail('OUT_OF_RANGE', 'scale/module_position')
    for key in ('reason', 'interrupted_cycle_instance_id'):
        if body[key] is not None:
            _v21._require_nonempty_string(body, key)
    if body['requested_scale'] is not None:
        _v21._require_number(body, 'requested_scale')
        if body['requested_scale'] < 0:
            _v21._fail('OUT_OF_RANGE', 'requested_scale')
    if (body['candidate_only'] is not True
            or body['evidence_scope'] != 'DEVELOPMENT_PLAN_NOT_APPLIED_OR_RENDERED'):
        _v21._fail('BOUNDED_CANDIDATE_REQUIRED', 'candidate_only/evidence_scope')
    if (not isinstance(body['used_cycle_ids'], list)
            or any(not isinstance(x, str) or not x for x in body['used_cycle_ids'])):
        _v21._fail('INVALID_TYPE', 'used_cycle_ids')
    if not isinstance(body['steps'], list):
        _v21._fail('INVALID_TYPE', 'steps')
    if body['action'] == 'START_NEW_CYCLE':
        _v21._require_nonempty_string(body, 'cycle_instance_id')
        for key in ('cycle_index', 'planned_start_ns', 'planned_end_ns'):
            _integer(body, key)
        cursor = body['planned_start_ns']
        if not body['steps'] or cursor != payload['effective_monotonic_ns']:
            _v21._fail('BOUNDED_PLAN_TIME_INVALID', 'start/steps')
        for step in body['steps']:
            if not isinstance(step, Mapping):
                _v21._fail('INVALID_TYPE', 'planned step')
            keys = {'step_id', 'phase', 'duration_ns', 'planned_start_ns', 'planned_end_ns'}
            _v21._require_keys(step, keys)
            _v21._reject_unknown_keys(step, keys, 'planned step')
            _v21._require_nonempty_string(step, 'step_id')
            _v21._require_enum(step, 'phase', {'inhale', 'exhale', 'hold'})
            _integer(step, 'duration_ns', minimum=1)
            _integer(step, 'planned_start_ns')
            _integer(step, 'planned_end_ns')
            if step['planned_start_ns'] != cursor or step['planned_end_ns'] != cursor + step['duration_ns']:
                _v21._fail('BOUNDED_PLAN_TIME_INVALID', 'step interval')
            cursor = step['planned_end_ns']
        if cursor != body['planned_end_ns'] or cursor - body['planned_start_ns'] > body['remaining_exposure_ns']:
            _v21._fail('BOUNDED_PLAN_TIME_INVALID', 'end/budget')
        phases = _v24._v22.STEP_PHASES[body['module_id']]
        if ([s['step_id'] for s in body['steps']] != list(phases)
                or any(s['phase'] != phases.get(s['step_id']) for s in body['steps'])):
            _v21._fail('BOUNDED_STEP_IDENTITY_INVALID', 'steps')
    elif (body['steps'] or any(body[key] is not None for key in
            ('cycle_index', 'cycle_instance_id', 'planned_start_ns', 'planned_end_ns'))):
        _v21._fail('BOUNDED_WITHDRAW_MUST_NOT_PLAN', 'steps/cycle')


def validate_and_filter(message_type, payload):
    if not isinstance(payload, Mapping):
        _v21._fail('INVALID_TYPE', 'payload')
    if payload.get('schema_version') != SCHEMA_VERSION:
        _v21._fail('UNSUPPORTED_VERSION', str(payload.get('schema_version')))
    if payload.get('message_type') != message_type:
        _v21._fail('MESSAGE_TYPE_MISMATCH', str(payload.get('message_type')))
    if message_type not in MESSAGE_TYPES:
        _v21._fail('UNKNOWN_MESSAGE_TYPE', str(message_type))
    if message_type == 'breath_receipt':
        _v21._require_keys(payload, KNOWN_FIELDS[message_type])
        _v21._reject_unknown_keys(payload, set(KNOWN_FIELDS[message_type]), 'breath_receipt')
        for key in ('receipt_id', 'session_id', 'event_id', 'client_instance_id', 'clock_domain_id'):
            _v21._require_nonempty_string(payload, key)
        for key in ('unity_frame', 'rendered_monotonic_ns'):
            _integer(payload, key)
        _v21._require_enum(payload, 'kind', {'step_presented', 'withdrawn'})
        _v21._require_enum(payload, 'evidence_mode', {'synthetic', 'rendered'})
        if (payload['presentation_scope'] != 'development_bounded_control'
                or payload['clock_domain_id'] != 'unity:' + payload['client_instance_id']):
            _v21._fail('BREATH_RECEIPT_SCOPE_INVALID', 'presentation_scope/clock_domain_id')
        if payload['kind'] == 'step_presented':
            for key in ('cycle_instance_id', 'step_id'):
                _v21._require_nonempty_string(payload, key)
        elif payload['cycle_instance_id'] is not None or payload['step_id'] is not None:
            _v21._fail('BREATH_WITHDRAWAL_IDENTITY_INVALID', 'cycle_instance_id/step_id')
    elif message_type == 'control_event' and payload.get('event_type') == 'breath_control':
        _validate_breath(payload)
    elif message_type == 'control_event' and payload.get('event_type') == 'prepare':
        _v21._validate_control(payload)
        manifest = validate_and_filter('session_manifest', payload['payload']['manifest'])
        if manifest['session_id'] != payload['session_id']:
            _v21._fail('PREPARE_SESSION_MISMATCH', 'manifest.session_id')
    else:
        _v24.validate_and_filter(message_type, {**payload, 'schema_version': '2.4'})
        if message_type == 'session_manifest':
            _v21._require_keys(payload, KNOWN_FIELDS[message_type])
            _validate_config(payload['bounded_control_config'])
    return {key: deepcopy(payload[key]) for key in KNOWN_FIELDS[message_type] if key in payload}
