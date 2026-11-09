"""Explicit development-only TD capability and durable request gateway."""
from dataclasses import dataclass, field
import hmac
import secrets

from communication.td_operator_contract import validate_td_message, TDOperatorContractError
from srp_session_store.errors import StoreError
from srp_session_store.privacy import privacy_lint
from .errors import TransportError
from .models import OperatorRequest


@dataclass(frozen=True)
class TDOperatorCapability:
    session_id: str
    client_instance_id: str
    capability_id: str
    token: str = field(repr=False)

    @classmethod
    def development(cls, session_id, client_instance_id):
        return cls(session_id, client_instance_id, 'TDOP-' + secrets.token_urlsafe(18), secrets.token_urlsafe(32))


class TDOperatorGateway:
    def __init__(self, host, capability):
        from srp_session_store import RecordingSessionCore
        if host.control_server.core is not host.core:
            raise TransportError('TD_OPERATOR_DURABLE_PROXY_REQUIRED')
        snapshot = host.core.snapshot()
        if (not isinstance(host.core, RecordingSessionCore) or snapshot.schema_version != '2.4'
                or snapshot.runtime_mode not in ('dev_mock', 'dev_replay')
                or snapshot.session_id != capability.session_id):
            raise TransportError('TD_OPERATOR_DEVELOPMENT_SCOPE_REQUIRED')
        privacy_lint({'client_instance_id': capability.client_instance_id, 'capability_id': capability.capability_id})
        self.host, self.capability = host, capability
        self.revoked = False
        self.results = {}

    async def handle(self, handshake, message):
        try:
            kind = message.get('message_type')
            if kind not in ('operator_request', 'operator_pair'):
                raise TDOperatorContractError('TD_OPERATOR_REQUEST_KIND_INVALID')
            request = validate_td_message(kind, dict(message))
            safe = {k: v for k, v in request.items() if k != 'capability_token'}
            privacy_lint({'request': safe, 'client_instance_id': handshake.client_instance_id})
        except (TDOperatorContractError, StoreError) as error:
            raise TransportError('TD_OPERATOR_REQUEST_INVALID') from error
        async with self.host._operation_lock:
            snapshot = self.host.core.snapshot()
            allowed = (not self.revoked and handshake.role == 'td' and handshake.client_instance_id == self.capability.client_instance_id
                and request['session_id'] == self.capability.session_id == snapshot.session_id
                and snapshot.schema_version == '2.4' and snapshot.runtime_mode in ('dev_mock', 'dev_replay')
                and hmac.compare_digest(request['capability_token'], self.capability.token))
            if kind == 'operator_pair':
                active = allowed and snapshot.status.value in ('PREPARED', 'RUNNING', 'PAUSED')
                return validate_td_message('operator_pair_result', {**safe, 'message_type': 'operator_pair_result',
                    'authorized': allowed, 'core_status': snapshot.status.value if allowed else None,
                    'allowed_actions': ['manual_mark', 'abort'] if active else [],
                    'reason_code': None if allowed else 'TD_OPERATOR_NOT_AUTHORIZED'})
            prior = self.results.get(request['request_id'])
            if allowed and prior is not None and prior[0] == safe:
                return dict(prior[1])
            reason = None if allowed else 'TD_OPERATOR_NOT_AUTHORIZED'
            if allowed and prior is not None:
                reason = 'TD_OPERATOR_REQUEST_ID_CONFLICT'
            response = {**safe, 'message_type': 'operator_result', 'status': 'rejected',
                'reason_code': reason, 'durably_recorded': False, 'control_delivery': 'not_attempted',
                'control_event_ids': []}
            now = self.host.control_server.now_ns()
            record = dict(session_id=snapshot.session_id, client_instance_id=handshake.client_instance_id,
                request=safe, authorization=dict(capability_id=self.capability.capability_id,
                    scope='DEVELOPMENT_ONLY', decision='authorized' if reason is None else 'rejected', reason_code=reason))
            try:
                self.host.core.record_td_operator_fact('td_operator_request', record, now)
                if reason is None:
                    internal_id = 'td:' + self.capability.capability_id + ':' + request['request_id']
                    update = self.host.core.apply_operator_request(OperatorRequest(internal_id, request['action'], 'TD_OPERATOR_REQUEST'), now)
                    if request['action'] == 'abort' and any(e['event_type'] == 'abort' for e in update.control_events):
                        response.update(status='applied', reason_code=None)
                    else:
                        audit = next(a for a in update.audit_records if a.event_id == internal_id)
                        response.update(status=audit.result, reason_code=audit.reason_code)
                    controls = [event['event_id'] for event in update.control_events]
                    delivered = await self.host._deliver(update, now)
                    applied = {a.event_id for a in delivered.audit_records if a.result == 'applied'}
                    response['control_event_ids'] = controls
                    response['control_delivery'] = ('unity_applied' if all(e in applied for e in controls) else 'failed') if controls else 'not_required'
                response['durably_recorded'] = True
                validate_td_message('operator_result', response)
                self.host.core.record_td_operator_fact('td_operator_result', response, max(now, self.host.control_server.now_ns()))
            except StoreError:
                self.revoked = True
                response.update(status='failed', reason_code='TD_OPERATOR_NOT_COMMITTED', durably_recorded=False)
                if request['action'] == 'manual_mark':
                    response.update(control_event_ids=[], control_delivery='not_attempted')
                return validate_td_message('operator_result', response)
            if allowed and prior is None:
                self.results[request['request_id']] = (safe, dict(response))
            return response
