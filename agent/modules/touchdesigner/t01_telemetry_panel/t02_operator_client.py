"""Candidate TD request client; caller owns UI and explicit in-memory pairing."""
import asyncio
import json

from communication.td_operator_contract import validate_td_message


class TDOperatorClient:
    def __init__(self, session_id, client_instance_id, capability_token):
        self.session_id = session_id
        self.client_instance_id = client_instance_id
        self._token = capability_token
        self.reader = self.writer = None
        self.pair_info = None
        self._request_lock = asyncio.Lock()

    async def connect(self, host, port):
        if host != '127.0.0.1':
            raise ValueError('TD_OPERATOR_LOOPBACK_REQUIRED')
        self.reader, self.writer = await asyncio.open_connection(host, port)
        await self._write(dict(transport_type='hello', transport_version='1.0', schema_version='2.4',
                               role='td', client_instance_id=self.client_instance_id))
        welcome = await self._read()
        if (welcome.get('transport_type') != 'welcome' or welcome.get('accepted') is not True
                or welcome.get('schema_version') != '2.4' or welcome.get('role') != 'td'
                or welcome.get('client_instance_id') != self.client_instance_id):
            await self.close()
            raise ValueError('TD_OPERATOR_HANDSHAKE_REJECTED')
        frame = validate_td_message('operator_pair', dict(schema_version='1.0', message_type='operator_pair',
            runtime_schema_version='2.4', candidate_only=True, session_id=self.session_id,
            request_id='TD-PAIR', capability_token=self._token))
        await self._write(frame)
        response = await self._read()
        if response.get('transport_type') == 'error':
            await self.close()
            raise ValueError('TD_OPERATOR_PAIRING_REJECTED')
        pair = validate_td_message('operator_pair_result', response)
        if not pair['authorized'] or any(pair[key] != frame[key] for key in ('session_id', 'request_id')):
            await self.close()
            raise ValueError('TD_OPERATOR_PAIRING_REJECTED')
        self.pair_info = pair

    @property
    def paired(self):
        return (self.pair_info is not None and self.writer is not None and not self.writer.is_closing()
                and self.reader is not None and not self.reader.at_eof())

    async def request(self, action, request_id):
        frame = validate_td_message('operator_request', dict(schema_version='1.0', message_type='operator_request',
            runtime_schema_version='2.4', candidate_only=True, session_id=self.session_id,
            request_id=request_id, action=action, capability_token=self._token))
        async with self._request_lock:
            await self._write(frame)
            response = await self._read()
            if response.get('transport_type') == 'error':
                raise ValueError(response['error_code'])
            result = validate_td_message('operator_result', response)
            if any(result[key] != frame[key] for key in ('request_id', 'session_id', 'action')):
                raise ValueError('TD_OPERATOR_RESULT_MISMATCH')
            if result['reason_code'] == 'TD_OPERATOR_NOT_AUTHORIZED':
                await self.close()
            return result

    async def close(self):
        self.pair_info = None
        if self.writer is not None:
            self.writer.close()
            await self.writer.wait_closed()
            self.reader = self.writer = None

    async def _write(self, value):
        self.writer.write(json.dumps(value, ensure_ascii=False, allow_nan=False).encode('utf-8') + b'\n')
        await self.writer.drain()

    async def _read(self):
        raw = await self.reader.readline()
        if not raw:
            raise ConnectionError('TD_OPERATOR_CONNECTION_CLOSED')
        return json.loads(raw)
