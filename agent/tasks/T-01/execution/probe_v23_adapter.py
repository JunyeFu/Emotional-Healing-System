"""Use TouchDesigner's bundled Python to verify its actual adapter source."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'agent/modules/touchdesigner/t01_telemetry_panel'))
from t01_telemetry import T01TelemetryAdapter


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--schema-version', choices=('2.3', '2.4'), default='2.3')
    args = parser.parse_args()
    output = args.output.resolve()
    if not output.is_relative_to(ROOT / 'agent/local') or output.exists():
        raise ValueError('Use a new project-local output')
    fixture = json.loads((ROOT / f'agent/modules/communication/contracts/consumer-fixtures/v{args.schema_version}/unity/cases.json').read_text())
    checks = []
    for case in fixture['cases']:
        if case['kind'] != 'telemetry':
            continue
        adapter = T01TelemetryAdapter()
        result = adapter.ingest_datagram(case['raw'], 0)
        checks.append({'name': case['name'], 'accepted': result.accepted,
                       'expected': case['accepted'], 'code': result.code})
    report = {'scope': 'TOUCHDESIGNER_BUNDLED_PYTHON_ADAPTER_ONLY_NO_TOE_UI_OR_DEVICE',
              'python_version': sys.version.split()[0], 'checks': checks,
              'pass': bool(checks) and all(c['accepted'] == c['expected'] for c in checks)}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report))
    raise SystemExit(0 if report['pass'] else 1)


if __name__ == '__main__':
    main()
