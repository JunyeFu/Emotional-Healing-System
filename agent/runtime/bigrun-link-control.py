"""Hardware-only minimal comparator. No device access unless --live is explicit."""
import argparse
import asyncio
from collections import Counter
import json
from pathlib import Path
import sys
import time

modules = Path(__file__).resolve().parents[1] / "modules"
sys.path[:0] = [str(modules / "acquisition"), str(modules)]
from bigrun.driver import BigRunDriver
from bigrun.protocol import decode_packet
from bleak.exc import BleakError


class CounterOnly:
    def __init__(self):
        self.counts = Counter()
        self.first = self.last = None
        self.max_gap = 0
        self.latest = {}

    def gatt_snapshot(self, services, mtu):
        self.mtu = mtu

    def record(self, raw, stamp):
        packet = decode_packet(raw)
        self.counts[packet.kind] += 1
        if packet.samples and packet.kind in ("ecg", "acc", "hr", "rr"):
            self.latest[packet.kind] = stamp
            self.first = self.first or stamp
            self.max_gap = max(self.max_gap, stamp - (self.last or stamp))
            self.last = stamp
        return packet


async def probe(address, seconds):
    rec = CounterOnly()
    driver = BigRunDriver(address, rec, desktop_profile=True)
    started = time.monotonic()
    reason = "duration_elapsed"
    try:
        await driver.connect()
        await driver.start_streaming()
        done, _ = await asyncio.wait({driver.failure}, timeout=seconds)
        if done:
            await driver.failure
    except (OSError, RuntimeError, BleakError) as exc:
        reason = f"{type(exc).__name__}: {exc}"
    finally:
        finished = time.monotonic_ns()
        ages = {k: (finished-stamp)/1e9 for k, stamp in rec.latest.items()}
        await driver.stop()
        print(json.dumps(dict(reason=reason, phase=driver.connection_phase, seconds=time.monotonic()-started,
                              packets=rec.counts, span_s=(rec.last-rec.first)/1e9 if rec.first else None,
                              channel_age_s=ages,
                              max_gap_s=rec.max_gap/1e9), indent=2))
    return reason == "duration_elapsed" and all(ages.get(k, float("inf")) < 3 for k in ("ecg", "acc"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", required=True)
    parser.add_argument("--address", required=True)
    parser.add_argument("--seconds", type=int, default=600)
    args = parser.parse_args()
    if args.seconds <= 0:
        parser.error("--seconds must be positive")
    sys.exit(not asyncio.run(probe(args.address, args.seconds)))
