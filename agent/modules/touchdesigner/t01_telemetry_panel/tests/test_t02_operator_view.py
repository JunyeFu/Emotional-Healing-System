"""UI state distinguishes local acknowledgement, permission and durable execution."""
from copy import deepcopy
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from t02_operator_view import OperatorView


PAIR=dict(session_id='S-UI',authorized=True,core_status='PREPARED',allowed_actions=['manual_mark','abort'])


def test_pairing_confirmation_and_pending_do_not_create_optimistic_success():
    view=OperatorView()
    assert not view.can_request and not view.abort_confirmation
    view.pair(PAIR)
    assert view.can_request
    assert view.confirm_abort() is None
    view.ask_abort()
    assert view.abort_confirmation
    view.cancel_abort()
    assert not view.abort_confirmation
    view.begin_request('manual_mark','R-MARK')
    assert not view.can_request and view.pending['status']=='waiting'
    view.finish_request(dict(session_id='S-UI',request_id='R-MARK',action='manual_mark',status='applied',
        durably_recorded=True,control_delivery='not_required',control_event_ids=[],reason_code=None))
    assert view.can_request and view.history[-1]['text']=='人工标记已记录'


def test_alarm_acknowledgement_changes_only_local_alarm_and_preserves_source():
    view=OperatorView();source={'stream_state':'DISCONNECTED','invalid_frames':2,'last_error':'BAD_STEP','fallback_state':'NORMAL'}
    before=deepcopy(source);view.observe('S-UI',source)
    assert len(view.alarms)==2
    item=view.alarms[0];view.acknowledge_alarm(item['id'])
    assert item['acknowledged'] and source==before
    assert view.pending is None and not view.abort_confirmation
    view.observe('S-UI',source)
    assert len(view.alarms)==2
    assert view.alarms[1]['active']
    view.observe('S-UI',{**source,'stream_state':'LIVE'})
    assert not item['active'] and item['acknowledged']
    view.observe('S-UI',{**source,'stream_state':'LIVE','last_error':None})
    assert not view.alarms[1]['active']


def test_python_abort_and_unity_delivery_remain_separate_and_session_switch_disables():
    view=OperatorView();view.pair(PAIR);view.ask_abort();assert view.confirm_abort()=='abort'
    view.begin_request('abort','R-ABORT')
    view.finish_request(dict(session_id='S-UI',request_id='R-ABORT',action='abort',status='applied',
        durably_recorded=True,control_delivery='failed',control_event_ids=['C-ABORT'],reason_code=None))
    assert not view.can_request and view.terminal
    assert 'Python已中止' in view.history[-1]['text'] and '交付失败' in view.history[-1]['text']
    view=OperatorView();view.pair(PAIR);view.ask_abort();view.observe('OTHER',{})
    assert not view.can_request and not view.abort_confirmation


def test_rejected_uncommitted_or_mismatched_result_cannot_be_shown_as_saved():
    view=OperatorView();view.pair(PAIR);view.begin_request('manual_mark','R-MARK')
    view.finish_request(dict(session_id='S-UI',request_id='R-MARK',action='manual_mark',status='failed',
        durably_recorded=False,control_delivery='not_attempted',control_event_ids=[],reason_code='TD_OPERATOR_NOT_COMMITTED'))
    assert not view.can_request and '失败' in view.history[-1]['text']
