"""T-01 consumes the same versioned telemetry cases as the Unity codec."""
import json
from pathlib import Path
import sys
import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'touchdesigner/t01_telemetry_panel'))
from t01_telemetry import T01TelemetryAdapter


@pytest.mark.parametrize(('version', 'count'), [('2.3', 9), ('2.4', 13)])
def test_versioned_and_legacy_telemetry_cases_preserve_candidate_and_step_boundaries(version, count):
    fixture = json.loads((ROOT / f'communication/contracts/consumer-fixtures/v{version}/unity/cases.json').read_text())
    checked = 0
    for case in fixture['cases']:
        if case['kind'] != 'telemetry':
            continue
        adapter = T01TelemetryAdapter()
        result = adapter.ingest_datagram(case['raw'], 0)
        assert result.accepted == case['accepted'], (case['name'], result)
        if result.accepted:
            snapshot = adapter.read_snapshot(0)
            original = json.loads(case['raw'])
            assert snapshot.telemetry['schema_version'] == original['schema_version']
            if original['schema_version'] in ('2.3', '2.4'):
                assert snapshot.telemetry['target_step_id'] == original['target_step_id']
        checked += 1
    assert checked == count
