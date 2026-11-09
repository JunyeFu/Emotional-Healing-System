"""The independent Schema and standard-library validator share candidate boundaries."""
from copy import deepcopy
import json
from pathlib import Path
import sys

import jsonschema
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[3]))
from communication.td_operator_contract import validate_td_message, TDOperatorContractError


REQUEST=dict(schema_version='1.0',message_type='operator_request',runtime_schema_version='2.4',
             candidate_only=True,session_id='S-SYNTHETIC',request_id='SYNTHETIC-REQUEST',
             action='manual_mark',capability_token='c'*43)
RESULT={k:v for k,v in REQUEST.items() if k!='capability_token'}
RESULT.update(message_type='operator_result',status='applied',reason_code=None,
              durably_recorded=True,control_delivery='not_required',control_event_ids=[])
SCHEMA=json.loads((Path(__file__).resolve().parents[2]/'contracts/td-operator-v1.schema.json').read_text())


@pytest.mark.parametrize('kind,change,accepted',[
 ('operator_request',{},True),('operator_result',{},True),
 ('operator_request',{'action':'start'},False),('operator_request',{'runtime_schema_version':'2.2'},False),
 ('operator_request',{'schema_version':'2.4'},False),('operator_request',{'candidate_only':False},False),
 ('operator_request',{'candidate_only':1},False),('operator_request',{'capability_token':'short'},False),
 ('operator_request',{'session_id':'outside/path'},False),('operator_request',{'request_id':None},False),
 ('operator_request',{'extra':1},False),('operator_request',{'capability_token':None},False),
 ('operator_result',{'durably_recorded':False},False),('operator_result',{'durably_recorded':1},False),
 ('operator_result',{'action':'abort'},False),('operator_result',{'control_event_ids':['event']},False),
 ('operator_result',{'control_delivery':'unity_applied'},False),('operator_result',{'reason_code':'free prose'},False),
 ('operator_result',{'action':'abort','control_event_ids':['event'],'control_delivery':'failed'},True),
 ('operator_result',{'status':'failed','durably_recorded':False,'control_delivery':'not_attempted'},True),
])
def test_candidate_contract_concordance(kind,change,accepted):
    value={**deepcopy(REQUEST if kind=='operator_request' else RESULT),**change}
    assert jsonschema.Draft202012Validator(SCHEMA).is_valid(value)==accepted
    if accepted:assert validate_td_message(kind,value)==value
    else:
        with pytest.raises(TDOperatorContractError):validate_td_message(kind,value)


@pytest.mark.parametrize('change,accepted',[
 ({},True),({'authorized':1},False),({'authorized':False},False),({'core_status':None},False),
 ({'allowed_actions':['start']},False),({'action':'manual_mark'},False),
 ({'core_status':'ABORTED','allowed_actions':[]},True),
 ({'authorized':False,'core_status':None,'allowed_actions':[],'reason_code':'TD_OPERATOR_NOT_AUTHORIZED'},True),
])
def test_pair_result_cannot_grant_actions_without_verified_scope(change,accepted):
    base={k:v for k,v in REQUEST.items() if k not in ('action','capability_token')}
    value={**base,'message_type':'operator_pair_result','authorized':True,'core_status':'PREPARED',
           'allowed_actions':['manual_mark','abort'],'reason_code':None,**change}
    assert jsonschema.Draft202012Validator(SCHEMA).is_valid(value)==accepted
    if accepted:assert validate_td_message('operator_pair_result',value)==value
    else:
        with pytest.raises(TDOperatorContractError):validate_td_message('operator_pair_result',value)
