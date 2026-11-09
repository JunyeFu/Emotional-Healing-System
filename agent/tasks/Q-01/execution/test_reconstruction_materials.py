"""Current rule-reconstruction preparation, never independent human answers."""
from copy import deepcopy
import json
from pathlib import Path
import runpy

TASK = Path(__file__).resolve().parents[1]
ROOT = TASK.parents[2]


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def test_all_twelve_cases_have_three_inputs_and_separate_private_criteria():
    public = read(TASK / 'outputs/reconstruction-inputs.json')
    private = read(TASK / 'outputs/reconstruction-coordinator-candidate.json')
    design = read(ROOT / 'agent/design/design-foundation-20261008/operational-design.json')
    assert [c['source_case_id'] for c in private['cases']] == design['scenarios']
    assert [c['case_id'] for c in public['cases']] == [f'C{i:02}' for i in range(1, 13)]
    assert len(public['rules']) == 10
    assert [r['id'] for r in public['rules']] == [f'R{i:02}' for i in range(1, 11)]
    for given, key in zip(public['cases'], private['cases']):
        assert set(given) == {'case_id', 'structure', 'setup', 'observations'}
        assert given['case_id'] == key['case_id']
        assert given['observations'] == key['observations']
        assert len(given['observations']) == len(key['criteria']) == 3
        assert all(set(stage) == {'point', 'facts'} for stage in given['observations'])
    assert not private['scoring_frozen']
    assert private['actual_responses'] == [] and private['real_activity'] == 'NOT_RUN'
    assert private['scope'] == 'COORDINATOR_CANDIDATE_NOT_FROZEN_OR_HUMAN_VALIDATION'


def test_public_projection_excludes_all_coordinator_fields():
    private = read(TASK / 'outputs/reconstruction-coordinator-candidate.json')
    generator = runpy.run_path(str(TASK / 'execution/build_reconstruction_materials.py'))
    changed = deepcopy(private)
    changed['cases'][0]['criteria'][0]['mode_B'] = 'PRIVATE_SENTINEL_DO_NOT_DISTRIBUTE'
    changed['cases'][0]['new_private_note'] = 'PRIVATE_SENTINEL_DO_NOT_DISTRIBUTE'
    projected = generator['public_payload'](changed)
    text = json.dumps(projected, ensure_ascii=False)
    assert 'PRIVATE_SENTINEL_DO_NOT_DISTRIBUTE' not in text
    assert all(case['source_case_id'] not in text for case in private['cases'])
    assert projected == read(TASK / 'outputs/reconstruction-inputs.json')
    for path, data in generator['material_files']().items():
        assert path.read_bytes() == data


def test_criteria_preserve_known_missing_unknown_and_unresolved_branches():
    private = read(TASK / 'outputs/reconstruction-coordinator-candidate.json')
    cases = {c['source_case_id']: c for c in private['cases']}
    assert cases['FD02']['x_evidence_class'] == 'KNOWN_MISSING_STEP'
    assert cases['FD07']['x_evidence_class'] == 'UNKNOWN_STEP_WITH_KNOWN_PARTIAL_DATA'
    assert cases['FD04']['x_evidence_class'] == 'MISSING_SIGNAL_NOT_BEHAVIOR_FAILURE'
    assert cases['FD03']['x_evidence_class'] == 'CROSS_CYCLE_BY_ACQUISITION_TIME'
    assert cases['ST02']['criteria'][2]['decision_status'] == 'CONDITIONAL_INPUT_INSUFFICIENT'
    assert cases['FD05']['criteria'][2]['decision_status'] == 'CONDITIONAL_INPUT_INSUFFICIENT'
    assert '不能由G补造X' in private['comparison_process']


def test_current_plan_links_prepared_candidates_without_releasing_activity():
    plan = read(TASK / 'outputs/current-review-plan.json')
    assert plan['reconstruction_input_status'] == 'RULE_RECONSTRUCTION_INPUTS_PREPARED_NOT_RENDERING_OR_ACTIVITY_ACCEPTANCE'
    assert (ROOT / plan['reconstruction_public_input']).is_file()
    assert (ROOT / plan['reconstruction_private_criteria_candidate']).is_file()
    assert plan['current_scoring_contract'] is None and not plan['scoring_contract_frozen']
    assert plan['actual_completed_count'] is None and plan['actual_results'] == []
    assert plan['transfer_deferred'] and not plan['transfer_claim_allowed']
