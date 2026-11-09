"""Compare original EFE3 batches against the actual TouchDesigner receiver receipt."""
import json
from collections import Counter
from pathlib import Path
import sys

modules = Path(__file__).resolve().parents[3] / "modules"
sys.path[:0] = [str(modules), str(modules / "acquisition")]
from bigrun.protocol import decode_packet
from bigrun.recording import open_recording
from srp_session_store import session_key


def check(folder, stream_id=None, run="run"):
    expected = []
    wire, times = [], []
    for line in (folder / "efe3.tsv").read_text(encoding="utf-8-sig").splitlines():
        t, value = line.split()
        times.append(float(t))
        wire.append(bytes.fromhex(value))
        packet = decode_packet(wire[-1])
        expected.append([packet.kind, json.loads(json.dumps(packet.samples))])
    rows = [json.loads(s) for s in (folder / "td.jsonl").read_text().splitlines()]
    if stream_id:
        rows = [row for row in rows if row[0] == stream_id]
    actual = [[k, v] for _, _, k, v in rows if k != "status"]
    ok = (bool(expected) and actual == expected and len(rows)>len(actual) and len({r[0] for r in rows}) == 1
          and [r[1] for r in rows] == list(range(1, len(rows)+1)))
    report = dict(match=ok, stream_id=rows[0][0] if rows else None, source="replay", expected=len(expected), received=len(actual),
                  packets=Counter(k for k, _ in actual), status_packets=len(rows)-len(actual))
    if rows:
        reader = open_recording(folder / run / "sessions" / session_key(rows[0][0]))
        packets = {p.packet_seq: (p.payload, p.host_received_monotonic_ns) for p in reader.iter_l0()}
        for rec in reader.iter_l1("bigrun_notification"):
            payload = rec["payload"]
            packets[payload["packet_seq"]] = (bytes.fromhex(payload["raw_hex"]), rec["recorded_monotonic_ns"])
        ordered = [packets[k] for k in sorted(packets)]
        report["raw_bytes_match"] = [x[0] for x in ordered] == wire
        ok = report["match"] = ok and report["raw_bytes_match"]
        if report["raw_bytes_match"]:
            err = sorted(abs((s-ordered[0][1])/1e6 - (t-times[0])*1000) for (_, s), t in zip(ordered, times))
            report.update(duration_s=round(times[-1]-times[0], 6), p95_schedule_error_ms=round(err[int(.95*len(err))],3),
                          max_schedule_error_ms=round(err[-1],3))
    (folder / "comparison.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(report)
    return ok


if __name__ == "__main__":
    sys.exit(not check(Path(sys.argv[1]), *sys.argv[2:]))
