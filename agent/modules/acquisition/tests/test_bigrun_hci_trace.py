"""Synthetic host/controller events; no device acceptance implied."""
import csv
import json
from pathlib import Path
import struct
import sys

import pytest

AGENT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(AGENT / "runtime"))
from bigrun_hci import decode


def test_target_disconnect_attribution_with_reused_handle(tmp_path):
    tshark = AGENT / "local/tools/bigrun-trace/tshark/tshark.exe"
    if not tshark.is_file():
        pytest.skip("Local TShark is not provisioned")
    peer = "c2:22:61:0b:c5:c7"

    def connected(address):
        return (bytes.fromhex("043e13010001000001") + bytes.fromhex(address.replace(":", ""))[::-1]
                + bytes.fromhex("18000000c80000"))

    capture = tmp_path / "synthetic.pcap"
    with capture.open("wb") as stream:
        stream.write(struct.pack("<IHHIIII", 0xa1b2c3d4, 2, 4, 0, 0, 65535, 201))
        for i, (direction, body) in enumerate([
                (1, connected(peer)), (0, bytes.fromhex("01060403010013")),
                (1, bytes.fromhex("04050400010016")), (1, connected("00:11:22:33:44:55")),
                (1, bytes.fromhex("04050400010008"))]):
            packet = struct.pack(">I", direction) + body
            stream.write(struct.pack("<IIII", 100+i, 0, len(packet), len(packet)) + packet)
    decode(capture, tshark, peer, tmp_path)
    summary = json.loads((tmp_path / "hci-summary.json").read_text())
    assert summary["disconnects"] == [{"connected_frame": "1", "disconnected_frame": "3", "reason": "0x16"}]
    with (tmp_path / "target-hci.csv").open() as output:
        assert [r["event"] for r in csv.DictReader(output)] == [
            "le_connected", "host_disconnect_command", "disconnect_complete"]
