"""Development-only v2.3: one Williams order allocation, deterministic execution."""
from copy import deepcopy
from typing import Mapping

from . import runtime_contract as _v21
from . import runtime_contract_v22 as _v22

SCHEMA_VERSION = '2.3'
ContractValidationError = _v21.ContractValidationError
MESSAGE_TYPES = frozenset(_v22.MESSAGE_TYPES) - {'policy_decision'}
KNOWN_FIELDS = {key: value for key, value in _v22.KNOWN_FIELDS.items() if key in MESSAGE_TYPES}
ARM_CUES = {'fixed_open_loop': 'abstract_pacer', 'native_bounded_adaptive': 'scene_native'}


def validate_allocation_metadata(payload):
    """Check a selected-cell witness; the full list verifier checks its pool."""
    if not isinstance(payload, Mapping):
        _v21._fail('INVALID_TYPE', 'allocation_metadata')
    keys = {'block_size', 'order_id', 'remaining_cells_before', 'joint_cell_probability',
            'order_probability_given_arm', 'arm_behavior_probability'}
    _v21._require_keys(payload, keys)
    _v21._reject_unknown_keys(payload, keys, 'allocation_metadata')
    for key in ('block_size', 'order_id', 'remaining_cells_before'):
        _v21._require_integer(payload, key, minimum=1)
    if payload['block_size'] not in (8, 16) or payload['order_id'] not in (1, 2, 3, 4):
        _v21._fail('INVALID_WILLIAMS_CELL', 'allocation_metadata')
    remaining = payload['remaining_cells_before']
    if remaining > payload['block_size']:
        _v21._fail('INVALID_WILLIAMS_POOL', 'remaining_cells_before')
    for key in ('joint_cell_probability', 'order_probability_given_arm', 'arm_behavior_probability'):
        _v21._require_number(payload, key)
        if not 0 < payload[key] <= 1:
            _v21._fail('OUT_OF_RANGE', key)
    arm_count = round(payload['arm_behavior_probability'] * remaining)
    cell_count = round(payload['joint_cell_probability'] * remaining)
    if (not 1 <= arm_count <= payload['block_size'] // 2
        or not 1 <= cell_count <= payload['block_size'] // 8
        or payload['arm_behavior_probability'] != arm_count / remaining
        or payload['joint_cell_probability'] != cell_count / remaining
        or payload['order_probability_given_arm'] != cell_count / arm_count):
        _v21._fail('INVALID_WILLIAMS_PROBABILITY', 'allocation_metadata')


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
    _v21.VALIDATORS[message_type](payload)
    if message_type == 'session_manifest':
        _v22._validate_manifest(payload)
        if payload['runtime_mode'] not in ('dev_mock', 'dev_replay'):
            _v21._fail('CANDIDATE_FORMAL_FORBIDDEN', 'runtime_mode')
        if payload['study_stage'] != 'stage_1' or payload['randomization_version'] != '2.0':
            _v21._fail('WILLIAMS_VERSION_REQUIRED', 'randomization_version/study_stage')
        expected = ARM_CUES.get(payload['assignment_arm'])
        if expected is None or payload['cue_mode'] != expected:
            _v21._fail('ASSIGNMENT_CUE_MISMATCH', 'assignment_arm/cue_mode')
        if payload['strategy_version'] is not None:
            _v21._fail('STRATEGY_VERSION_FORBIDDEN', 'strategy_version')
    elif message_type == 'telemetry_frame':
        _v22._validate_telemetry(payload)
        if payload['runtime_mode'] not in ('dev_mock', 'dev_replay'):
            _v21._fail('CANDIDATE_FORMAL_FORBIDDEN', 'runtime_mode')
        if payload['policy_decision_id'] is not None:
            _v21._fail('WILLIAMS_POLICY_REFERENCE_FORBIDDEN', 'policy_decision_id')
    return {key: deepcopy(payload[key]) for key in KNOWN_FIELDS[message_type] if key in payload}
