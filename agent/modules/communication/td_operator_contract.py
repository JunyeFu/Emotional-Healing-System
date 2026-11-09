"""Independent candidate TD request/result contract; not a Unity control ACK."""
import re


class TDOperatorContractError(ValueError):
    pass


BASE = {'schema_version', 'message_type', 'runtime_schema_version', 'candidate_only',
        'session_id', 'request_id', 'action'}
RESULT = {'status', 'reason_code', 'durably_recorded', 'control_delivery', 'control_event_ids'}
PAIR_RESULT = {'authorized', 'allowed_actions', 'reason_code', 'core_status'}


def validate_td_message(kind, payload):
    pairing = kind in ('operator_pair', 'operator_pair_result')
    extra = {'capability_token'} if kind in ('operator_request', 'operator_pair') else (PAIR_RESULT if pairing else RESULT)
    base = BASE - {'action'} if pairing else BASE
    if kind not in ('operator_request', 'operator_result', 'operator_pair', 'operator_pair_result') or not isinstance(payload, dict) or set(payload) != base | extra:
        raise TDOperatorContractError('TD_OPERATOR_FIELDS_INVALID')
    if (payload['schema_version'] != '1.0' or payload['message_type'] != kind
            or payload['runtime_schema_version'] != '2.4' or payload['candidate_only'] is not True):
        raise TDOperatorContractError('TD_OPERATOR_VERSION_OR_SCOPE_INVALID')
    for key in ('session_id', 'request_id'):
        if not isinstance(payload[key], str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}', payload[key]):
            raise TDOperatorContractError('TD_OPERATOR_IDENTIFIER_INVALID')
    if not pairing and payload['action'] not in ('manual_mark', 'abort'):
        raise TDOperatorContractError('TD_OPERATOR_ACTION_FORBIDDEN')
    if kind in ('operator_request', 'operator_pair'):
        token = payload['capability_token']
        if not isinstance(token, str) or not re.fullmatch(r'[A-Za-z0-9_-]{32,128}', token):
            raise TDOperatorContractError('TD_OPERATOR_CAPABILITY_INVALID')
    elif kind == 'operator_pair_result':
        status = payload['core_status']
        if type(payload['authorized']) is not bool or status not in (None, 'PREPARED', 'RUNNING', 'PAUSED', 'COMPLETED', 'ABORTED'):
            raise TDOperatorContractError('TD_OPERATOR_PAIR_RESULT_INVALID')
        active = payload['authorized'] and status in ('PREPARED', 'RUNNING', 'PAUSED')
        if payload['allowed_actions'] != (['manual_mark', 'abort'] if active else []):
            raise TDOperatorContractError('TD_OPERATOR_PAIR_ACTIONS_INVALID')
        if payload['authorized']:
            if status is None or payload['reason_code'] is not None:
                raise TDOperatorContractError('TD_OPERATOR_PAIR_AUTHORITY_INVALID')
        elif status is not None or payload['reason_code'] != 'TD_OPERATOR_NOT_AUTHORIZED':
            raise TDOperatorContractError('TD_OPERATOR_PAIR_REJECTION_INVALID')
    else:
        if payload['status'] not in ('applied', 'rejected', 'failed'):
            raise TDOperatorContractError('TD_OPERATOR_RESULT_INVALID')
        if payload['reason_code'] is not None and (not isinstance(payload['reason_code'], str)
                or not re.fullmatch(r'[A-Z0-9_]{1,96}', payload['reason_code'])):
            raise TDOperatorContractError('TD_OPERATOR_REASON_INVALID')
        if type(payload['durably_recorded']) is not bool:
            raise TDOperatorContractError('TD_OPERATOR_DURABILITY_INVALID')
        if payload['control_delivery'] not in ('not_required', 'unity_applied', 'failed', 'not_attempted'):
            raise TDOperatorContractError('TD_OPERATOR_DELIVERY_INVALID')
        if not isinstance(payload['control_event_ids'], list) or not all(
                isinstance(value, str) and value for value in payload['control_event_ids']):
            raise TDOperatorContractError('TD_OPERATOR_CONTROL_IDS_INVALID')
        if payload['status'] == 'applied' and not payload['durably_recorded']:
            raise TDOperatorContractError('TD_OPERATOR_UNCOMMITTED_SUCCESS')
        if payload['status'] == 'applied' and payload['action'] == 'abort' and (
                not payload['control_event_ids'] or payload['control_delivery'] not in ('unity_applied', 'failed')):
            raise TDOperatorContractError('TD_OPERATOR_ABORT_DELIVERY_REQUIRED')
        if payload['action'] == 'manual_mark' and (payload['control_event_ids']
                or payload['control_delivery'] not in ('not_required', 'not_attempted')):
            raise TDOperatorContractError('TD_OPERATOR_MARK_CANNOT_CONTROL_UNITY')
    return dict(payload)
