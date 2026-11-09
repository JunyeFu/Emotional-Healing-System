"""Offline smoke test of packaged UI, WinRT imports and real archive machinery."""
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import tkinter as tk

from .desktop import ConnectorApp
from .recording import CandidateRecording, open_recording
from .winrt_profile import EctriWinRTClient


def check():
    root = tk.Tk()
    root.withdraw()
    app = ConnectorApp(root)
    with TemporaryDirectory() as tmp:
        rec = CandidateRecording(tmp, "PACKAGE-CHECK", "replay", {"mode_requested": "observe"})
        rec.record(bytes.fromhex("140600001cdd") + bytes(14), time.monotonic_ns())
        rec.close("ABORTED")
        if not open_recording(rec.path).verify().valid:
            raise RuntimeError("Offline archive verification failed")
    app.events.put({"type": "telemetry", "phase": "receiving", "heart_rate_bpm": 73.0,
                    "elapsed_s": 4, "data_age_s": .2, "latest": {"hr": 73.0},
                    "packet_counts": {"hr": 1}, "curves": {}})
    app.events.put({"type": "state", "phase": "disconnected", "error": "offline check"})
    app.poll()
    if (len(app.views.tabs()) != 3 or app.hr.get() != "--" or not app.messages
            or "HR 1" not in app.counts.get()):
        raise RuntimeError("Offline UI verification failed")
    app.close()
    root.mainloop()
    return {"status": "passed", "backend": EctriWinRTClient.__name__, "source": "replay",
            "hardware_accessed": False}
