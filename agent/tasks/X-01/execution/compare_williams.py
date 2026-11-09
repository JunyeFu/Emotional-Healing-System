"""Compare synthetic allocation prefixes, not a formal list export or qualification."""
from collections import Counter
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'agent/modules/randomization'))
from srp_randomization.williams_candidate import candidate_allocations


def report():
    cases = []
    for sizes in ((8,), (16,), (8, 16)):
        for count in (30, 60, 68):
            rows = candidate_allocations(count, block_sizes=sizes, seed=20261105)
            arms = Counter(r['condition'] for r in rows)
            cells = Counter((r['condition'], r['order_id']) for r in rows)
            tail = [r for r in rows if r['block'] == rows[-1]['block']]
            cases.append({'block_sizes_candidate': list(sizes), 'n_synthetic': count,
                          'assigned_conditions': dict(arms),
                          'cell_count_range': [min(cells.values()), max(cells.values())],
                          'last_block_assigned': len(tail), 'last_block_size': tail[0]['block_size'],
                          'last_block_complete': len(tail) == tail[0]['block_size']})
    return {'scope': 'DEVELOPMENT_SYNTHETIC_NOT_FORMAL_LIST',
            'formal_collection_allowed': False, 'uses_outcomes_or_completion': False,
            'source': 'agent/design/design-foundation-20261008/07-protocol-candidate.tex section 5.3',
            'probability_basis': 'ACTUAL_REMAINING_CELLS_BEFORE_DRAW_NOT_PUBLIC_MARGINAL',
            'cases': cases,
            'eight_cell_example': candidate_allocations(8, block_sizes=(8,), seed=20261105)}


if __name__ == '__main__':
    target = ROOT / 'agent/tasks/X-01/outputs/williams-comparison.json'
    target.write_text(json.dumps(report(), ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print('WROTE synthetic comparison; no formal list or participant allocation')
