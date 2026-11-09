import csv
import hashlib
import json
from pathlib import Path
import re
import runpy
import subprocess
import sys

import pytest

TASK = Path(__file__).resolve().parents[1]
ROOT = TASK.parents[2]
PLAN = ROOT / 'agent/governance/planning/2026-08-05_SRP_IJHCI_全项目1-12步规划设计包_v1.0'
PACKAGE = PLAN / '20_产品与场景设计/Q-01_LevelA与独立重建'
git_bytes = runpy.run_path(str(ROOT / 'agent/tools/resolve_frozen_source.py'))['git_source_bytes']


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def test_legacy_roles_and_decision_boundary_preserve_original_contract():
    current = read(TASK / 'outputs/current-level-a.json')
    contract = read(PACKAGE / 'framework_contract_v1.0.json')
    with (PLAN / '24_团队任务与项目治理/05_可领取任务包.csv').open(encoding='utf-8-sig', newline='') as stream:
        row = next(row for row in csv.DictReader(stream) if row['task_id'] == 'Q-01')
    assert current['business_status'] == row['status'] == 'DONE'
    assert current['role_counts'] == {role: value['count'] for role, value in contract['roles'].items()}
    assert current['cvi_dimensions'] == contract['expert_gate']['required_dimensions']
    assert current['i_cvi_min'] == contract['expert_gate']['i_cvi_min']
    assert current['s_cvi_ave_min'] == contract['expert_gate']['s_cvi_ave_min']
    assert current['real_activity'] == current['final_render_review'] == 'NOT_RUN'
    assert current['current_revision_acceptance'] == 'NOT_SIGNED'
    assert not current['real_people_verified']
    assert not current['affect_comparison_gated_by_reconstruction']


def test_current_candidate_uses_eight_reviewers_and_existing_subsets():
    current = read(TASK / 'outputs/current-level-a.json')
    plan = read(ROOT / current['current_review_plan'])
    design = read(ROOT / 'agent/design/design-foundation-20261008/operational-design.json')
    assert current['role_counts_scope'] == 'LEGACY_FRAMEWORK_V1_NOT_CURRENT_ACTIVITY'
    assert plan['unique_reviewers_candidate'] == design['participants']['expert_review'] == 8
    assert plan['independent_rebuilders_subset_candidate'] == design['participants']['independent_rebuilders_subset'] == 2
    assert plan['additional_rebuilders_candidate'] == 0
    assert plan['case_ids'] == design['scenarios'] and len(plan['case_ids']) == 12
    assert plan['transfer_deferred'] == design['participants']['transfer_deferred'] is True
    assert plan['language_review']['preferred_people_within_reviewers'] == 2
    assert plan['language_review']['actual_forward_reviewer'] is None
    assert plan['language_review']['actual_backtranslator'] is None
    assert plan['actual_reviewers'] == [] and plan['actual_completed_count'] is None
    assert plan['frozen_reviewer_count'] is None
    assert not plan['scoring_contract_frozen'] and not plan['formal_collection_allowed']
    assert plan['new_human_acceptance'] == 'NOT_SIGNED'


@pytest.mark.parametrize('name,header', [
    ('current-roster.csv', 'person_code,activity_role,competence_ref,independence_ref,consent_ref,activity_permission_ref,prior_materials_exposure_ref,source_ref'),
    ('current-expert-reviews.csv', 'reviewer_code,review_item_id,material_version,observation_ref,issue_code,severity,disposition,proposed_change_ref,source_ref'),
    ('current-reconstruction-responses.csv', 'reviewer_code,case_id,material_version,stimulus_ref,prior_key_exposure,independent_response_ref,g_interpretation_ref,x_interpretation_ref,mode_interpretation_ref,uncertainty_ref,discrepancy_ref,resolution_ref,source_ref'),
    ('language-review.csv', 'object_id,material_version,forward_reviewer_ref,blind_backtranslator_ref,prior_english_exposure,independent_backtranslation_ref,disagreement_ref,disposition,proposed_wording_ref,reviewer_ref,source_ref'),
])
def test_current_review_templates_have_headers_only(name, header):
    with (TASK / 'outputs' / name).open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream)
        assert reader.fieldnames == header.split(',')
        assert list(reader) == []


def test_backtranslation_input_is_exact_chinese_whitelist():
    draft = read(ROOT / 'agent/design/design-foundation-20261008/operational-design.json')['materials']['primary_measurement']['working_chinese_form']
    public = read(TASK / 'outputs/backtranslation-input.json')
    assert set(public) == {'material_version', 'instruction', 'anchors', 'items'}
    assert public['material_version'] == 'ZH-REVIEW-01'
    assert public['instruction'] == draft['instruction']
    assert public['anchors'] == draft['anchors']
    assert public['items'] == [{'id': item['id'], 'text': item['zh_draft']} for item in draft['items']]
    assert len(public['items']) == 20
    payload = json.dumps(public, ensure_ascii=False)
    for item in draft['items']:
        assert not re.search(r'\b' + item['english'] + r'\b', payload, re.I)
    assert not re.search(r'\b(?:NA|PA|PANAS)\b', payload)
    generator = runpy.run_path(str(TASK / 'execution/build_current_review_materials.py'))
    assert generator['material_files']() == {
        TASK / 'outputs/backtranslation-input.json': (TASK / 'outputs/backtranslation-input.json').read_bytes(),
        ROOT / 'human/tasks/Q-01/backtranslation-input.tex': (ROOT / 'human/tasks/Q-01/backtranslation-input.tex').read_bytes(),
    }


def test_current_degradation_matches_runtime_design():
    current = read(TASK / 'outputs/current-level-a.json')
    mapping = read(ROOT / 'agent/tasks/V-03/outputs/current-mapping.json')
    composition = mapping['confidence_fallback_composition']
    assert current['unusable_actual_display'] == composition['unusable_or_disconnected_rule']
    assert current['fallback_reads_actual_confidence'] == composition['fallback_layer_reads_actual_confidence'] is False
    assert current['unknown_input_may_be_zero_filled'] is False
    assert current['fade_saturation_source'] == 'MODULE_EFFECTIVE_TIME'


def test_sources_and_active_navigation():
    for path in read(TASK / 'inputs/sources.json')['paths']:
        assert (ROOT / path).exists(), path
    for path in (PACKAGE / 'README.md', PACKAGE / '04_课题实际构念与证据矩阵.md',
                 PACKAGE / '07_完整执行SOP与空白报告.md', TASK / 'outputs/current-level-a.md'):
        for link in re.findall(r'\]\(([^)]+)\)', path.read_text(encoding='utf-8')):
            assert (path.parent / link).resolve().exists(), link


def test_archive_bytes_and_signed_sources_unchanged():
    for name, expected in read(TASK / 'inputs/sources.json')['archived_bytes'].items():
        assert hashlib.sha256((TASK / 'archive' / name).read_bytes()).hexdigest().upper() == expected
    protected = [PACKAGE / name for name in ('framework_contract_v1.0.json',
                 '11_第二人审核报告_已签署.md', '02_盲态独立重建任务书.md',
                 '05_盲态材料母版与编号方案.md', '06_重建真值与评分键.md')]
    for path in protected:
        original = git_bytes(ROOT, '7e6deb4', path.relative_to(ROOT).as_posix())
        assert path.read_bytes().replace(b'\r\n', b'\n') == original.replace(b'\r\n', b'\n')
    assert not (PACKAGE / 'tools/summarize_q01.py').exists()
    assert not (PACKAGE / 'tools/validate_q01_materials.py').exists()


def test_empty_csv_cli_is_incomplete_and_refuses_overwrite(tmp_path):
    output = tmp_path / 'result.json'
    command = [sys.executable, str(TASK / 'execution/summarize_q01.py')]
    for flag, name in (('--roster', 'roster.csv'), ('--expert', 'expert_reviews.csv'),
                       ('--reconstruction', 'reconstruction_scores.csv'), ('--adjudication', 'adjudications.csv')):
        command.extend((flag, str(PACKAGE / 'templates' / name)))
    command.extend(('--out', str(output)))
    run = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    assert read(output)['decision'] == 'INCOMPLETE'
    original = output.read_bytes()
    retry = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    assert retry.returncode != 0
    assert 'FileExistsError' in retry.stderr
    assert output.read_bytes() == original
