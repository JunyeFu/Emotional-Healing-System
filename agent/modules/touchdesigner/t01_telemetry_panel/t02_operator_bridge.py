"""Keep asyncio socket work off TouchDesigner's frame callback."""
import asyncio
import secrets
import threading

from .t02_operator_client import TDOperatorClient
from .t02_operator_view import OperatorView


class OperatorBridge:
    def __init__(self):
        self.view = OperatorView()
        self.client = None
        self.loop = None
        self._pair_future = self._request_future = None
        self._close_future = None

    def pair(self, config):
        self.loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        self.client = TDOperatorClient(config['session_id'], config['client_instance_id'], config['capability_token'])
        self._port = config['port']
        self._pair_future = asyncio.run_coroutine_threadsafe(self.client.connect('127.0.0.1', config['port']), self.loop)

    @property
    def can_reconnect(self):
        return (self.client is not None and not self.client.paired and self._pair_future is None
                and self._close_future is None and self.loop.is_running())

    def reconnect(self):
        if not self.can_reconnect:
            raise ValueError('OPERATOR_RECONNECT_NOT_AVAILABLE')
        self.view.disconnect('正在核验请求能力')
        self._pair_future = asyncio.run_coroutine_threadsafe(self.client.connect('127.0.0.1', self._port), self.loop)

    def poll(self):
        if self._pair_future is not None and self._pair_future.done():
            future, self._pair_future = self._pair_future, None
            try:
                future.result()
                self.view.pair(self.client.pair_info)
            except (OSError, ValueError, ConnectionError) as error:
                self.view.disconnect('请求连接或能力核验未通过')
        if self._request_future is not None and self._request_future.done():
            future, self._request_future = self._request_future, None
            try:
                self.view.finish_request(future.result())
            except (OSError, ValueError, ConnectionError) as error:
                self.view.fail_pending(type(error).__name__)
        if self.view.pair_info is not None and not self.client.paired:
            self.view.disconnect('请求连接已断开')

    def submit(self, action):
        self.poll()
        request_id = 'T02UI-' + secrets.token_urlsafe(12)
        self.view.begin_request(action, request_id)
        self._request_future = asyncio.run_coroutine_threadsafe(self.client.request(action, request_id), self.loop)

    def close(self):
        if self.loop is None:
            return None
        if self._close_future is not None:
            return self._close_future
        future = asyncio.run_coroutine_threadsafe(self.client.close(), self.loop)
        future.add_done_callback(lambda _: self.loop.call_soon_threadsafe(self.loop.stop))
        self._close_future = future
        return future

    def _run(self):
        asyncio.set_event_loop(self.loop)
        try:
            self.loop.run_forever()
        finally:
            self.loop.close()
