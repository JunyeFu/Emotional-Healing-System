"""Current consumer fixtures agree with 2.4 scope; native execution is separate."""
import importlib
import json
from pathlib import Path
import runpy
import sys

import pytest
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[2] / 'contracts'
sys.path.insert(0, str(ROOT.parents[1]))
contract = importlib.import_module('communication.runtime_contract_v24')
CASES = json.loads((ROOT / 'consumer-fixtures/v2.4/unity/cases.json').read_text())
VALIDATOR = Draft202012Validator(json.loads((ROOT / 'runtime-contract-v2.4.schema.json').read_text()))


def test_generated_consumer_fixture_is_current():
    assert CASES == runpy.run_path(str(ROOT / 'generate_v24_consumer_fixtures.py'))['build']()
    assert len(CASES['control_trace']) == 27
    assert len(CASES['mirror_cases']) == 6


@pytest.mark.parametrize('case', [case for case in CASES['cases'] if case['schema'] == '2.4'],
                         ids=lambda case: case['name'])
def test_python_schema_and_reference_agree_with_native_consumer_cases(case):
    value = json.loads(case['raw'])
    assert VALIDATOR.is_valid(value) is case['accepted']
    if case['accepted']:
        contract.validate_and_filter(value['message_type'], value)
    else:
        with pytest.raises(contract.ContractValidationError):
            contract.validate_and_filter(value['message_type'], value)
