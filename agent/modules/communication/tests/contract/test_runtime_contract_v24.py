"""Schema/reference agreement for the bounded 2.4 text-preview development path."""
from copy import deepcopy
import importlib
import json
from pathlib import Path
import runpy
import sys

import pytest
from jsonschema import Draft202012Validator, FormatChecker

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
contract = importlib.import_module('communication.runtime_contract_v24')
old = importlib.import_module('communication.runtime_contract_v23')
ROOT = Path(__file__).resolve().parents[2] / 'contracts'
SCHEMA = json.loads((ROOT / 'runtime-contract-v2.4.schema.json').read_text())
VALIDATOR = Draft202012Validator(SCHEMA, format_checker=FormatChecker())


def payload(name):
    data = json.loads((ROOT / 'fixtures-v2.2/valid' / name).read_text())
    data['schema_version'] = '2.4'
    if data['message_type'] == 'session_manifest':
        data.update(runtime_mode='dev_replay', source_policy='replay', randomization_version='2.1',
                    assignment_arm='fixed_open_loop', cue_mode='abstract_pacer',
                    pre_measurement_receipt_id='SYNTHETIC-PRE-RECEIPT')
    elif data['message_type'] == 'telemetry_frame':
        data.update(runtime_mode='dev_replay', policy_decision_id=None)
    elif data['message_type'] == 'control_event' and data['event_type'] == 'prepare':
        manifest = payload('session-manifest-formal.json')
        manifest['session_id'] = data['session_id']
        data['payload']['manifest'] = manifest
    return data


def training():
    data = payload('control-event.json')
    data.update(event_type='training', payload=dict(action='show', material_version='SYNTHETIC-MATERIAL',
        assignment_arm='fixed_open_loop', block_index=0, block_id='intro', heading='文字预览',
        body='预设引导', duration_seconds=20, candidate_only=True, presentation_scope='text_plan_preview'))
    return data


def receipt():
    return dict(schema_version='2.4', message_type='training_receipt', receipt_id='SYNTHETIC-RECEIPT',
                session_id='S-SYNTHETIC', event_id='SYNTHETIC-CONTROL', material_version='SYNTHETIC-MATERIAL',
                block_index=0, kind='presented', unity_frame=2, rendered_monotonic_ns=2, evidence_mode='synthetic')


def agrees(data, accepted):
    assert VALIDATOR.is_valid(data) == accepted
    if accepted:
        assert contract.validate_and_filter(data['message_type'], data) == data
    else:
        with pytest.raises(contract.ContractValidationError):
            contract.validate_and_filter(data['message_type'], data)


@pytest.mark.parametrize('name', ['session-manifest-formal.json', 'control-event.json', 'ack.json',
                                  'render-receipt.json', 'telemetry-fade-inhale-2.json'])
def test_existing_message_shapes_are_versioned_without_changing_the_old_contract(name):
    agrees(payload(name), True)


@pytest.mark.parametrize('changes', [{'runtime_mode': 'formal_stage_1', 'source_policy': 'real'},
                                   {'randomization_version': '2.0'}, {'pre_measurement_receipt_id': ''},
                                   {'pre_measurement_receipt_id': None}, {'cue_mode': 'scene_native'}])
def test_pre_measurement_and_candidate_scope_are_required(changes):
    data = payload('session-manifest-formal.json')
    data.update(changes)
    agrees(data, False)


@pytest.mark.parametrize('changes', [{}, {'action': 'complete', 'block_index': 7, 'block_id': 'completed', 'duration_seconds': 0},
                                   {'block_index': 1, 'block_id': 'fade', 'duration_seconds': 30}])
def test_training_controls_and_receipts_have_a_dedicated_development_shape(changes):
    data = training()
    data['payload'].update(changes)
    agrees(data, True)
    agrees(receipt(), True)
    with pytest.raises(old.ContractValidationError):
        old.validate_and_filter('control_event', {**data, 'schema_version': '2.3'})


@pytest.mark.parametrize('changes', [{'candidate_only': False}, {'presentation_scope': 'formal_training'},
                                   {'block_index': 1}, {'duration_seconds': 0}, {'extra': 'unreviewed'}])
def test_training_controls_reject_wrong_block_budget_and_scope(changes):
    data = training()
    data['payload'].update(changes)
    agrees(data, False)


@pytest.mark.parametrize('changes', [{'evidence_mode': 'human_accepted'}, {'block_index': 8},
                                   {'unity_frame': -1}, {'kind': 'understood'}, {'material_version': ''}])
def test_receipt_format_does_not_claim_mastery_or_human_acceptance(changes):
    data = receipt()
    data.update(changes)
    agrees(data, False)


def test_generator_matches_and_missing_pre_measurement_is_rejected():
    assert SCHEMA == runpy.run_path(str(ROOT / 'generate_runtime_contract_v24_schema.py'))['build']()
    data = payload('session-manifest-formal.json')
    del data['pre_measurement_receipt_id']
    agrees(data, False)
    data = receipt()
    data['unknown'] = 'ignored'
    assert VALIDATOR.is_valid(data)
    assert 'unknown' not in contract.validate_and_filter('training_receipt', data)


def test_prepare_control_cannot_omit_the_nested_current_manifest():
    data = payload('control-event.json')
    del data['payload']['manifest']
    agrees(data, False)
