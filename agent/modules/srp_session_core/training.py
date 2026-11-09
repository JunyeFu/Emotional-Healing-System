"""Select one arm's current candidate text; no media or research permission is implied."""
from dataclasses import dataclass
from typing import Mapping

from .errors import SessionCoreError


@dataclass(frozen=True)
class TrainingBlock:
    block_id: str
    duration_seconds: int
    heading: str
    body: str


@dataclass(frozen=True)
class TrainingPlan:
    material_version: str
    assignment_arm: str
    blocks: tuple[TrainingBlock, ...]


def build_training_plan(material: Mapping, manifest: Mapping) -> TrainingPlan:
    """Validate the current candidate at the material boundary, then select one condition."""
    def text(value):
        if not isinstance(value, str) or not value.strip():
            raise SessionCoreError('TRAINING_MATERIAL_INVALID')
        return value

    try:
        if (material['formal_collection_allowed'] is not False
            or material['formal_training_budget_seconds'] is not None
            or material['candidate_budget_seconds'] != 180
            or material['status'] != 'CANDIDATE_NOT_RESEARCH_FROZEN'
            or material['weather_order'] != 'assignment.weather_sequence'):
            raise SessionCoreError('TRAINING_MATERIAL_INVALID')
        if material['timeline'] != ['neutral_preparation', 'panas_pre', 'allocation_reveal',
                                    'condition_training', 'core_800s', 'panas_post', 'effort_comfort',
                                    'adapted_understanding_scci_interview']:
            raise SessionCoreError('TRAINING_MATERIAL_INVALID')
        arm = manifest['assignment_arm']
        selected = material['conditions'][arm]
        if selected['cue_mode'] != manifest['cue_mode']:
            raise SessionCoreError('TRAINING_MATERIAL_INVALID')
        ids = ('intro', *manifest['weather_sequence'], 'unavailable', 'recap')
        blocks = []
        for index, block_id in enumerate(ids):
            raw = material['blocks'][block_id]
            duration = 30 if 1 <= index <= 4 else 20
            if type(raw['seconds']) is not int or raw['seconds'] != duration:
                raise SessionCoreError('TRAINING_MATERIAL_INVALID')
            body = text(selected[block_id]) if index in (0, 5, 6) else text(raw['body'])
            if index == 0:
                body = text(material['common_instruction']) + '\n' + body
            blocks.append(TrainingBlock(block_id, duration, text(raw['heading']), body))
        return TrainingPlan(text(material['material_version']), arm, tuple(blocks))
    except (KeyError, TypeError) as error:
        raise SessionCoreError('TRAINING_MATERIAL_INVALID') from error
