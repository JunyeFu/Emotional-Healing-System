import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

MODULES = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(MODULES), str(MODULES / "acquisition")]
from bigrun.td_stream import TDPublisher
from bigrun_preview import BigRunPreview


@pytest.mark.parametrize("replay", [False, True])
def test_status_with_uncalibrated_proxy_accepted_only_by_matching_receiver(replay):
    publisher = TDPublisher(SimpleNamespace(source_policy="replay" if replay else "real",
                                            path="test", session_id="fixture"), None, None, replay=replay)
    publisher.socket.close()
    publisher.socket = Mock()
    publisher.status(SimpleNamespace(is_connected=True, resp_estimator=None),
                     {"respiration_proxy": None, "heart_rate_bpm": 81})
    raw, _ = publisher.socket.sendto.call_args.args
    now = json.loads(raw)["sent_monotonic_ns"]
    receiver = BigRunPreview(allow_replay=replay)
    assert receiver.ingest(raw, now)
    assert receiver.status["connected"]
    assert not BigRunPreview(allow_replay=not replay).ingest(raw, now)
