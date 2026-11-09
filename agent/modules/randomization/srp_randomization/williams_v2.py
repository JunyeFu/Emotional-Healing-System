"""X-01 v2 Williams list contract; research adoption still requires freezing."""
from collections import Counter
from dataclasses import dataclass, field, replace
import hashlib
import hmac
from typing import Any, Iterable

from .errors import RandomizationError
from .generator import _canonical_bytes, _sha256, _stage_key
from .models import AllocationRecord, AllocationReceipt
from .williams_candidate import ORDERS, candidate_allocations


ARMS = {'A': 'fixed_open_loop', 'B': 'native_bounded_adaptive'}


@dataclass(frozen=True)
class WilliamsRecord(AllocationRecord):
    block_size: int
    order_id: int
    remaining_cells_before: int
    joint_cell_probability: float
    order_probability_given_arm: float

    @property
    def sequence_step_probabilities(self) -> tuple[float, ...]:
        return (self.order_probability_given_arm, 1.0, 1.0, 1.0)

    def metadata(self) -> dict[str, Any]:
        return {key: getattr(self, key) for key in (
            'block_size', 'order_id', 'remaining_cells_before',
            'joint_cell_probability', 'order_probability_given_arm',
        )}

    def to_dict(self) -> dict[str, Any]:
        return {**super().to_dict(), **self.metadata()}


@dataclass(frozen=True)
class WilliamsPlan:
    schema_version: str
    randomization_version: str
    stage: str
    block_sizes: tuple[int, ...]
    seed_commitment: str
    records: tuple[WilliamsRecord, ...]
    list_hash: str

    def unsigned_dict(self) -> dict[str, Any]:
        return {'schema_version': self.schema_version,
                'randomization_version': self.randomization_version,
                'stage': self.stage, 'block_sizes': list(self.block_sizes),
                'seed_commitment': self.seed_commitment,
                'records': [r.to_dict() for r in self.records]}

    def calculate_hash(self) -> str:
        return _sha256(_canonical_bytes(self.unsigned_dict()))

    def to_dict(self) -> dict[str, Any]:
        return {**self.unsigned_dict(), 'list_hash': self.list_hash}


@dataclass(frozen=True)
class WilliamsReceipt(AllocationReceipt):
    block_size: int
    order_id: int
    remaining_cells_before: int
    joint_cell_probability: float
    order_probability_given_arm: float

    @property
    def sequence_step_probabilities(self) -> tuple[float, ...]:
        return (self.order_probability_given_arm, 1.0, 1.0, 1.0)

    def policy_decisions(self, session_id: str, created_monotonic_ns: int):
        del session_id, created_monotonic_ns
        return ()  # One allocated order; subsequent modules are deterministic.

    def probability_witness(self):
        return {key: getattr(self, key) for key in (
            'block_size', 'order_id', 'remaining_cells_before', 'joint_cell_probability',
            'order_probability_given_arm', 'arm_behavior_probability',
        )}

    def to_assignment_bundle(self, session_id: str, created_monotonic_ns: int):
        del session_id, created_monotonic_ns
        from srp_session_core.models import WilliamsAssignmentBundle
        return WilliamsAssignmentBundle(
            allocation_index=self.allocation_index, randomization_list_hash=self.randomization_list_hash,
            weather_sequence=self.weather_sequence, permit_id=self.permit_id,
            reservation_id=self.reservation_id, allocation_metadata=self.probability_witness(),
        )


@dataclass(frozen=True)
class PreparedWilliamsReceipt(WilliamsReceipt):
    """Allocation 2.1 binds the pre-measurement receipt before condition reveal."""

    pre_measurement_receipt_id: str = field(kw_only=True)

    def to_assignment_bundle(self, session_id: str, created_monotonic_ns: int):
        del session_id, created_monotonic_ns
        from srp_session_core.models import PreparedWilliamsAssignmentBundle
        return PreparedWilliamsAssignmentBundle(
            allocation_index=self.allocation_index, randomization_list_hash=self.randomization_list_hash,
            weather_sequence=self.weather_sequence, permit_id=self.permit_id,
            reservation_id=self.reservation_id, allocation_metadata=self.probability_witness(),
            pre_measurement_receipt_id=self.pre_measurement_receipt_id,
        )


def generate_williams_list(
    strata: Iterable[str], count_per_stratum: int, seed: bytes,
    *, block_sizes: tuple[int, ...], randomization_version: str = '2.0',
) -> WilliamsPlan:
    if randomization_version not in ('2.0', '2.1'):
        raise RandomizationError('RANDOMIZATION_VERSION_UNSUPPORTED')
    strata = tuple(strata)
    if not strata or any(not isinstance(s, str) or not s for s in strata):
        raise RandomizationError('STRATA_REQUIRED')
    if len(set(strata)) != len(strata):
        raise RandomizationError('STRATA_DUPLICATED')
    if type(count_per_stratum) is not int or count_per_stratum < 1:
        raise RandomizationError('ALLOCATION_COUNT_INVALID')
    if not block_sizes or len(set(block_sizes)) != len(block_sizes) or any(type(s) is not int or s not in (8, 16) for s in block_sizes):
        raise RandomizationError('BLOCK_SIZE_MISMATCH')
    if not isinstance(seed, bytes) or len(seed) < 16:
        raise RandomizationError('SEED_TOO_SHORT')
    domain = 'stage_1_williams_v2' if randomization_version == '2.0' else 'stage_1_williams_v2.1'
    key, commitment = _stage_key(domain, seed)
    records = []
    for stratum in strata:
        stratum_seed = int.from_bytes(hmac.new(key, stratum.encode('utf-8'), hashlib.sha256).digest(), 'big')
        for row in candidate_allocations(count_per_stratum, block_sizes=block_sizes, seed=stratum_seed):
            records.append(WilliamsRecord(
                allocation_index=len(records) + 1, stage='stage_1', stratum=stratum,
                block=row['block'], arm=ARMS[row['condition']],
                weather_sequence=tuple(row['weather_sequence']),
                arm_behavior_probability=row['condition_probability'],
                block_size=row['block_size'], order_id=row['order_id'],
                remaining_cells_before=row['remaining_cells_before'],
                joint_cell_probability=row['joint_cell_probability'],
                order_probability_given_arm=row['order_probability_given_condition'],
            ))
    provisional = WilliamsPlan(randomization_version, randomization_version, 'stage_1',
                               tuple(block_sizes), commitment, tuple(records), '')
    result = replace(provisional, list_hash=provisional.calculate_hash())
    verify_williams_plan(result)
    return result


def verify_williams_plan(plan: WilliamsPlan) -> None:
    if (not isinstance(plan, WilliamsPlan) or plan.schema_version not in ('2.0', '2.1')
        or plan.randomization_version != plan.schema_version):
        raise RandomizationError('RANDOMIZATION_VERSION_UNSUPPORTED')
    if plan.stage != 'stage_1' or not plan.records:
        raise RandomizationError('STAGE_UNSUPPORTED')
    if not plan.block_sizes or len(set(plan.block_sizes)) != len(plan.block_sizes) or any(size not in (8, 16) for size in plan.block_sizes):
        raise RandomizationError('BLOCK_SIZE_MISMATCH')
    from .generator import _HASH
    if not _HASH.fullmatch(plan.seed_commitment):
        raise RandomizationError('SEED_COMMITMENT_INVALID')
    if plan.calculate_hash() != plan.list_hash:
        raise RandomizationError('LIST_HASH_MISMATCH')
    if [r.allocation_index for r in plan.records] != list(range(1, len(plan.records) + 1)):
        raise RandomizationError('ALLOCATION_INDEX_INVALID')
    seen_strata = set()
    current_stratum = None
    block = 0
    cells = []
    for row in plan.records:
        if row.stage != plan.stage or not row.stratum:
            raise RandomizationError('RECORD_STAGE_MISMATCH')
        if row.stratum != current_stratum:
            if row.stratum in seen_strata:
                raise RandomizationError('STRATUM_SEQUENCE_INVALID')
            seen_strata.add(row.stratum)
            current_stratum = row.stratum
            block, cells = 0, []
        if row.block != block:
            if row.block != block + 1 or cells:
                raise RandomizationError('BLOCK_SEQUENCE_INVALID')
            if row.block_size not in plan.block_sizes:
                raise RandomizationError('BLOCK_SIZE_MISMATCH')
            block = row.block
            size = row.block_size
            cells = [(arm, order) for arm in ARMS.values() for order in range(1, 5)] * (size // 8)
        selected = (row.arm, row.order_id)
        counts = Counter(cells)
        arm_count = sum(n for (arm, _), n in counts.items() if arm == row.arm)
        if row.block_size != size or selected not in counts or row.order_id not in range(1, 5):
            raise RandomizationError('WILLIAMS_CELL_INVALID')
        if row.weather_sequence != ORDERS[row.order_id - 1]:
            raise RandomizationError('WILLIAMS_ORDER_MISMATCH')
        if (row.remaining_cells_before != len(cells)
            or row.arm_behavior_probability != arm_count / len(cells)
            or row.joint_cell_probability != counts[selected] / len(cells)
            or row.order_probability_given_arm != counts[selected] / arm_count):
            raise RandomizationError('WILLIAMS_PROBABILITY_INVALID')
        cells.remove(selected)


def plan_from_dict(payload: dict[str, Any]) -> WilliamsPlan:
    import json
    from pathlib import Path
    import jsonschema
    schemas = {'2.0': 'randomization-list-v2.schema.json',
               '2.1': 'randomization-list-v2.1.schema.json'}
    if payload.get('schema_version') not in schemas:
        raise RandomizationError('RANDOMIZATION_VERSION_UNSUPPORTED')
    schema = json.loads((Path(__file__).resolve().parents[1] / 'contracts' / schemas[payload['schema_version']]).read_text(encoding='utf-8'))
    jsonschema.Draft202012Validator(schema).validate(payload)
    records = []
    for item in payload['records']:
        item = dict(item)
        for key in ('allocation_index', 'block', 'block_size', 'order_id', 'remaining_cells_before'):
            item[key] = int(item[key])
        item['weather_sequence'] = tuple(item['weather_sequence'])
        records.append(WilliamsRecord(**item))
    result = WilliamsPlan(payload['schema_version'], payload['randomization_version'], payload['stage'],
                          tuple(int(size) for size in payload['block_sizes']), payload['seed_commitment'], tuple(records), payload['list_hash'])
    verify_williams_plan(result)
    return result
