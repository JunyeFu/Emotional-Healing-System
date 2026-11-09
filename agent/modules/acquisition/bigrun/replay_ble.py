"""Replay a TShark TSV of EFE3 notifications (relative seconds, hex value)."""
import asyncio
from pathlib import Path
from types import SimpleNamespace

from .connector import PreviewConnector


async def run(path, output):
    rows = [(float(t), bytes.fromhex(h)) for t, h in
            (line.split() for line in Path(path).read_text(encoding="utf-8-sig").splitlines())]
    if not rows or any(len(v) != 20 for _, v in rows):
        raise ValueError("Expected original 20-byte EFE3 notifications")

    class Peripheral:
        def __init__(self, target, disconnected_callback, **kwargs):
            self.end = disconnected_callback
            self.is_connected = False
            self.task = None

        async def connect(self):
            self.is_connected = True

        async def start_notify(self, char, callback):
            self.notify = callback

        async def write_gatt_char(self, char, data, **kwargs):
            if data.startswith(bytes.fromhex("fc14040001")):
                self.task = asyncio.create_task(self.stream())

        async def stream(self):
            loop = asyncio.get_running_loop()
            start = loop.time()
            for t, value in rows:
                await asyncio.sleep(max(0, start + (t - rows[0][0]) - loop.time()))
                self.notify(None, value)
            await asyncio.sleep(.6)
            self.is_connected = False
            self.end(self)

        async def stop_notify(self, char):
            pass

        async def disconnect(self):
            self.is_connected = False
            if self.task:
                self.task.cancel()
                await asyncio.gather(self.task, return_exceptions=True)

    connector = PreviewConnector(Path(output), lambda e: None, replay_client=Peripheral)
    await connector.run(SimpleNamespace(name="BigRun replay", address="REPLAY"), reconnect=False)
