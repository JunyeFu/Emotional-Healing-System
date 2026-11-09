"""Synthetic development allocation; deliberately separate from v1 formal lists."""
from random import Random
from collections import Counter

ORDERS = (
    ('storm', 'heat', 'fade', 'snow'),
    ('heat', 'snow', 'storm', 'fade'),
    ('snow', 'fade', 'heat', 'storm'),
    ('fade', 'storm', 'snow', 'heat'),
)


def candidate_allocations(count: int, *, block_sizes: tuple[int, ...], seed: int) -> list[dict]:
    if count < 0 or not block_sizes or any(size not in (8, 16) for size in block_sizes):
        raise ValueError('Use a nonnegative count and candidate block sizes 8/16')
    rng = Random(seed)
    rows = []
    block = 0
    while len(rows) < count:
        block += 1
        size = rng.choice(block_sizes)
        cells = [(condition, order) for condition in ('A', 'B') for order in range(1, 5)] * (size // 8)
        while cells and len(rows) < count:
            remaining = len(cells)
            counts = Counter(cells)
            condition, order = cells.pop(rng.randrange(len(cells)))
            condition_count = sum(n for (arm, _), n in counts.items() if arm == condition)
            order_probability = counts[condition, order] / condition_count
            rows.append({'allocation_index': len(rows) + 1, 'block': block, 'block_size': size,
                         'condition': condition, 'order_id': order,
                         'weather_sequence': list(ORDERS[order - 1]),
                         'remaining_cells_before': remaining,
                         'joint_cell_probability': counts[condition, order] / remaining,
                         'condition_probability': condition_count / remaining,
                         'order_probability_given_condition': order_probability,
                         # Each of the four orders has a distinct first weather.
                         'sequence_step_probabilities': [order_probability, 1, 1, 1]})
    return rows
