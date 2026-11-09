"""The Williams development wire contract preserves the signed older versions."""
from copy import deepcopy
import importlib
import json
from pathlib import Path
import runpy
import sys

import pytest
from jsonschema import Draft202012Validator, FormatChecker

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
contract = importlib.import_module('communication.runtime_contract_v23')
ROOT = Path(__file__).resolve().parents[2] / 'contracts'
SCHEMA = json.loads((ROOT / 'runtime-contract-v2.3.schema.json').read_text())
VALIDATOR = Draft202012Validator(SCHEMA, format_checker=FormatChecker())


def payload(name):
    data = json.loads((ROOT / 'fixtures-v2.2/valid' / name).read_text())
    data['schema_version'] = '2.3'
    if data['message_type'] == 'session_manifest':
        data.update(runtime_mode='dev_replay', source_policy='replay', randomization_version='2.0',
                    assignment_arm='fixed_open_loop', cue_mode='abstract_pacer')
    elif data['message_type'] == 'telemetry_frame':
        data['runtime_mode'] = 'dev_replay'
        data['policy_decision_id'] = None
    return data


def agrees(data, accepted):
    assert VALIDATOR.is_valid(data) == accepted
    if accepted:
        assert contract.validate_and_filter(data['message_type'], data) == data
    else:
        with pytest.raises(contract.ContractValidationError):
            contract.validate_and_filter(data['message_type'], data)


@pytest.mark.parametrize('name', ['session-manifest-formal.json', 'control-event.json', 'ack.json',
                                  'render-receipt.json', 'telemetry-fade-inhale-2.json'])
def test_schema_and_reference_accept_supported_messages(name):
    agrees(payload(name), True)


@pytest.mark.parametrize('changes', [
    {'schema_version': '2.2'}, {'runtime_mode': 'formal_stage_1', 'source_policy': 'real'},
    {'randomization_version': '1.0'}, {'cue_mode': 'scene_native'},
    {'assignment_arm': 'abstract_pacer'}, {'strategy_version': 'SYNTHETIC-POLICY'},
    {'breath_protocol_config_hash': 'sha256:invalid'}, {'schema_version': []},
])
def test_candidate_scope_and_malformed_messages_are_rejected(changes):
    data = payload('session-manifest-formal.json')
    data.update(deepcopy(changes))
    agrees(data, False)


def test_assigned_whole_order_does_not_accept_legacy_policy_messages():
    agrees(payload('policy-decision.json'), False)


def test_formal_telemetry_is_also_outside_the_candidate_contract():
    data = payload('telemetry-fade-inhale-2.json')
    data['runtime_mode'] = 'formal_stage_1'
    agrees(data, False)


def test_whole_order_telemetry_cannot_reference_a_per_module_policy_decision():
    data = payload('telemetry-fade-inhale-2.json')
    data['policy_decision_id'] = 'SYNTHETIC-STALE-PER-MODULE-POLICY'
    agrees(data, False)


def test_schema_matches_generator_and_unknown_fields_do_not_enter_runtime():
    assert SCHEMA == runpy.run_path(str(ROOT / 'generate_runtime_contract_v23_schema.py'))['build']()
    data = payload('session-manifest-formal.json')
    data['unknown_new_field'] = True
    assert VALIDATOR.is_valid(data)
    assert 'unknown_new_field' not in contract.validate_and_filter('session_manifest', data)
