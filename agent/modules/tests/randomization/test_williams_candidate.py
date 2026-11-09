"""Development candidate requirements from protocol section 5.3, no real allocation."""
from collections import Counter

from srp_randomization.williams_candidate import candidate_allocations

import pytest
import json
from srp_randomization import load_plan
from srp_randomization.errors import RandomizationError


def test_eight_cell_block_contains_both_conditions_and_all_four_orders():
    rows = candidate_allocations(8, block_sizes=(8,), seed=11)
    assert Counter((r['condition'], r['order_id']) for r in rows) == {
        (condition, order): 1 for condition in ('A', 'B') for order in (1, 2, 3, 4)
    }
    assert {tuple(r['weather_sequence']) for r in rows} == {
        ('storm', 'heat', 'fade', 'snow'), ('heat', 'snow', 'storm', 'fade'),
        ('snow', 'fade', 'heat', 'storm'), ('fade', 'storm', 'snow', 'heat')}


def test_probabilities_use_remaining_cells_and_fixed_williams_prefix():
    rows = candidate_allocations(8, block_sizes=(8,), seed=11)
    first, last = rows[0], rows[-1]
    assert first['joint_cell_probability'] == 1 / 8
    assert first['condition_probability'] == 1 / 2
    assert first['order_probability_given_condition'] == 1 / 4
    assert last['joint_cell_probability'] == last['condition_probability'] == 1
    for row in rows:
        assert row['sequence_step_probabilities'] == [row['order_probability_given_condition'], 1, 1, 1]
        assert row['joint_cell_probability'] == pytest.approx(
            row['condition_probability'] * row['order_probability_given_condition'])


@pytest.mark.parametrize('size', [8, 16])
def test_complete_blocks_balance_positions_and_directed_neighbours(size):
    rows = candidate_allocations(size * 3, block_sizes=(size,), seed=47)
    for block in (1, 2, 3):
        selected = [r for r in rows if r['block'] == block]
        assert set(Counter((r['condition'], r['order_id']) for r in selected).values()) == {size // 8}
        for arm in ('A', 'B'):
            orders = [r['weather_sequence'] for r in selected if r['condition'] == arm]
            for position in range(4):
                assert Counter(order[position] for order in orders) == {w: size // 8 for w in ('storm','heat','snow','fade')}
            pairs = Counter(pair for order in orders for pair in zip(order, order[1:]))
            assert len(pairs) == 12 and set(pairs.values()) == {size // 8}


def test_incomplete_final_block_keeps_original_prefix_instead_of_refilling():
    full = candidate_allocations(100, block_sizes=(8, 16), seed=97)
    for count in (0, 1, 7, 13, 30, 60, 68):
        assert candidate_allocations(count, block_sizes=(8, 16), seed=97) == full[:count]
    assert [r['allocation_index'] for r in full] == list(range(1, 101))


@pytest.mark.parametrize('sizes', [(), (48,), (8, 48)])
def test_legacy_blocks_cannot_be_silently_named_as_the_new_candidate(sizes):
    with pytest.raises(ValueError):
        candidate_allocations(8, block_sizes=sizes, seed=1)


def test_synthetic_candidate_is_not_accepted_as_a_formal_v1_list(tmp_path):
    p = tmp_path / 'candidate.json'
    p.write_text(json.dumps({'scope': 'DEVELOPMENT_ONLY', 'formal_collection_allowed': False,
                            'records': candidate_allocations(8, block_sizes=(8,), seed=11)}))
    with pytest.raises(RandomizationError, match='LIST_FILE_INVALID'):
        load_plan(p)
