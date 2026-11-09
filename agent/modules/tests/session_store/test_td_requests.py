"""TD request results are separate from Unity ACK and research admission."""
import asyncio
from dataclasses import replace
import json

import pytest

from srp_session_core import OperatorRequest
from srp_session_core.errors import TransportError
from srp_session_core.config import load_protocol_config
from srp_session_core.operator_requests import TDOperatorCapability
from srp_session_core.transport import ControlServer, SessionRuntimeHost
from srp_session_store import ReplayReader, SessionReplayer
from srp_session_store.errors import StoreError
from touchdesigner.t01_telemetry_panel.t02_operator_client import TDOperatorClient
from touchdesigner.t01_telemetry_panel.t02_operator_bridge import OperatorBridge
from test_training_flow import preview


def test_development_manual_mark_is_durable_without_changing_control(preview):
    core, store, _, _ = preview
    before = core.snapshot()
    result = core.apply_operator_request(OperatorRequest('TD-SYNTHETIC-MARK', 'manual_mark'), 1)
    assert result.snapshot == before
    assert not result.control_events
    assert [e.event_type for e in result.session_events] == ['manual_mark']
    assert result.audit_records[-1].result == 'applied'
    repeated = core.apply_operator_request(OperatorRequest('TD-SYNTHETIC-MARK', 'manual_mark'), 2)
    assert not repeated.session_events
    assert repeated.audit_records[-1].reason_code == 'DUPLICATE_OPERATOR_REQUEST'


async def connect(server, role, client_id):
    reader, writer = await asyncio.open_connection('127.0.0.1',server.bound_port)
    writer.write(json.dumps(dict(transport_type='hello',transport_version='1.0',schema_version='2.4',
                                role=role,client_instance_id=client_id)).encode()+b'\n')
    await writer.drain()
    assert json.loads(await asyncio.wait_for(reader.readline(),2))['accepted']
    return reader,writer


def request(capability, action='manual_mark', request_id='SYNTHETIC-TD-REQUEST'):
    return dict(schema_version='1.0',message_type='operator_request',runtime_schema_version='2.4',
                candidate_only=True,session_id=capability.session_id,request_id=request_id,action=action,
                capability_token=capability.token)


async def send(reader,writer,value):
    writer.write(json.dumps(value).encode()+b'\n'); await writer.drain()
    return json.loads(await asyncio.wait_for(reader.readline(),2))


def test_authorized_request_duplicate_conflict_and_denials_are_durable_and_replayable(preview,tmp_path):
    async def run():
        core,store,_,manifest=preview
        clock=[10]
        server=ControlServer(core,port=0,now_ns=lambda:clock[0])
        host=SessionRuntimeHost(core,server)
        cap=TDOperatorCapability.development(manifest['session_id'],'TD-SYNTHETIC-CLIENT')
        gateway=host.enable_td_operator_requests(cap)
        await server.start(); reader,writer=await connect(server,'td',cap.client_instance_id)
        try:
            frame=request(cap)
            result=await send(reader,writer,frame)
            assert result['message_type']=='operator_result' and result['status']=='applied'
            assert result['durably_recorded'] and result['control_delivery']=='not_required'
            assert not server.unity_connected
            assert await send(reader,writer,frame)==result
            conflict=await send(reader,writer,{**frame,'action':'abort'})
            assert conflict['reason_code']=='TD_OPERATOR_REQUEST_ID_CONFLICT'
            denied=await send(reader,writer,{**frame,'request_id':'SYNTHETIC-DENIED','capability_token':'x'*43})
            assert denied['status']=='rejected' and denied['reason_code']=='TD_OPERATOR_NOT_AUTHORIZED'
            wrong_session=await send(reader,writer,{**frame,'request_id':'SYNTHETIC-WRONG-SESSION','session_id':'OTHER-SESSION'})
            assert wrong_session['status']=='rejected'
            gateway.revoked=True
            assert (await send(reader,writer,frame))['status']=='rejected'
            assert core.snapshot().status.value=='PREPARED'
            summary=core.finish('SYNTHETIC_DONE',20);store.archive.seal(summary,20);store.archive.close()
            source=ReplayReader.open(tmp_path/'sessions',manifest['session_id'])
            assert source.verify(mode='strict').valid and SessionReplayer(source).replay_core().valid
            records=list(source.iter_l1('td_operator_request'))
            assert len(records)==5
            assert len(list(source.iter_l1('td_operator_result')))==5
            assert cap.token not in json.dumps(list(source.iter_l1()))
        finally:
            writer.close();await writer.wait_closed();await server.close()
    asyncio.run(run())


@pytest.mark.parametrize('acknowledge',[True,False])
def test_abort_execution_and_unity_delivery_are_reported_separately(preview,acknowledge):
    async def run():
        core,_,_,manifest=preview; clock=[10]
        cfg=load_protocol_config();cfg=replace(cfg,transport=replace(cfg.transport,ack_timeout_ms=10,max_send_attempts=1,reconnect_grace_ms=10))
        server=ControlServer(core,config=cfg,port=0,now_ns=lambda:clock[0]);host=SessionRuntimeHost(core,server)
        cap=TDOperatorCapability.development(manifest['session_id'],'TD-SYNTHETIC-CLIENT')
        host.enable_td_operator_requests(cap);await server.start()
        ur,uw=await connect(server,'unity','UNITY-SYNTHETIC')
        tr,tw=await connect(server,'td',cap.client_instance_id)
        async def unity():
            event=json.loads(await ur.readline())
            assert event['event_type']=='abort'
            if acknowledge:
                ack=dict(schema_version='2.4',message_type='ack',session_id=manifest['session_id'],
                    event_id=event['event_id'],received_monotonic_ns=10,applied_monotonic_ns=10,
                    unity_frame=2,result='applied',error_code=None)
                uw.write(json.dumps(ack).encode()+b'\n');await uw.drain()
        task=asyncio.create_task(unity())
        try:
            result=await send(tr,tw,request(cap,'abort'))
            await task
            assert result['status']=='applied' and result['durably_recorded']
            assert result['control_delivery']==('unity_applied' if acknowledge else 'failed')
            assert len(result['control_event_ids'])==1
            assert core.snapshot().status.value=='ABORTED'
            assert await send(tr,tw,request(cap,'abort'))==result
        finally:
            if not task.done():task.cancel()
            await asyncio.gather(task,return_exceptions=True)
            for writer in (uw,tw):writer.close();await writer.wait_closed()
            await server.close()
    asyncio.run(run())


@pytest.mark.parametrize('record_type',['td_operator_request','operation_commit','td_operator_result'])
def test_storage_failure_cannot_report_operator_success(preview,monkeypatch,record_type):
    async def run():
        core,store,_,manifest=preview
        server=ControlServer(core,port=0,now_ns=lambda:10);host=SessionRuntimeHost(core,server)
        cap=TDOperatorCapability.development(manifest['session_id'],'TD-SYNTHETIC-CLIENT')
        host.enable_td_operator_requests(cap)
        original=store.archive.append_l1
        def fail(kind,payload,now):
            if kind==record_type:raise StoreError('STORAGE_APPEND_FAILED')
            return original(kind,payload,now)
        monkeypatch.setattr(store.archive,'append_l1',fail)
        await server.start();reader,writer=await connect(server,'td',cap.client_instance_id)
        try:
            result=await send(reader,writer,request(cap))
            assert result['status']=='failed' and not result['durably_recorded']
            assert result['reason_code']=='TD_OPERATOR_NOT_COMMITTED'
            assert core.snapshot().status.value=='ABORTED'
        finally:
            writer.close();await writer.wait_closed();await server.close()
    asyncio.run(run())


def test_request_and_unity_ack_must_share_the_same_durable_proxy(preview):
    core,_,_,manifest=preview
    host=SessionRuntimeHost(core,ControlServer(core.core,port=0))
    cap=TDOperatorCapability.development(manifest['session_id'],'TD-SYNTHETIC-CLIENT')
    with pytest.raises(TransportError,match='DURABLE_PROXY_REQUIRED'):
        host.enable_td_operator_requests(cap)


@pytest.mark.parametrize('case',['disabled','wrong_client','forbidden_action','extra_field','wrong_version','private_identifier'])
def test_default_identity_action_and_frame_boundaries_reject_without_state_change(preview,case):
    async def run():
        core,_,_,manifest=preview;before=core.snapshot()
        server=ControlServer(core,port=0,now_ns=lambda:10);server.expect_schema_version('2.4')
        host=SessionRuntimeHost(core,server)
        cap=TDOperatorCapability.development(manifest['session_id'],'TD-SYNTHETIC-CLIENT')
        if case!='disabled':host.enable_td_operator_requests(cap)
        await server.start()
        reader,writer=await connect(server,'td','TD-OTHER-CLIENT' if case=='wrong_client' else cap.client_instance_id)
        frame=request(cap)
        if case=='forbidden_action':frame['action']='start'
        if case=='extra_field':frame['threshold']=1
        if case=='wrong_version':frame['runtime_schema_version']='2.2'
        if case=='private_identifier':frame['request_id']='13912345678'
        try:
            result=await send(reader,writer,frame)
            if case=='wrong_client':assert result['status']=='rejected' and result['reason_code']=='TD_OPERATOR_NOT_AUTHORIZED'
            else:assert result['transport_type']=='error'
            assert core.snapshot()==before
            assert not server.unity_connected
        finally:
            writer.close();await writer.wait_closed();await server.close()
    asyncio.run(run())


def test_td_client_matches_correlated_results_and_reconnects_without_repeating_mark(preview):
    async def run():
        core,_,_,manifest=preview
        server=ControlServer(core,port=0,now_ns=lambda:10);host=SessionRuntimeHost(core,server)
        cap=TDOperatorCapability.development(manifest['session_id'],'TD-SYNTHETIC-CLIENT')
        host.enable_td_operator_requests(cap);await server.start()
        client=TDOperatorClient(cap.session_id,cap.client_instance_id,cap.token)
        try:
            await client.connect('127.0.0.1',server.bound_port)
            replies=await asyncio.gather(client.request('manual_mark','SYNTHETIC-ONE'),client.request('manual_mark','SYNTHETIC-TWO'))
            assert [r['request_id'] for r in replies]==['SYNTHETIC-ONE','SYNTHETIC-TWO']
            assert all(r['status']=='applied' and r['durably_recorded'] for r in replies)
            count=len([e for e in core.core.session_event_log if e.event_type=='manual_mark'])
            await client.close();await client.connect('127.0.0.1',server.bound_port)
            assert await client.request('manual_mark','SYNTHETIC-ONE')==replies[0]
            assert len([e for e in core.core.session_event_log if e.event_type=='manual_mark'])==count==2
            assert cap.token not in repr(cap)
        finally:
            await client.close();await server.close()
    asyncio.run(run())


@pytest.mark.parametrize('case',['bad_token','wrong_client','disabled'])
def test_client_pairing_requires_verified_capability_without_a_manual_mark(preview,case):
    async def run():
        core,_,_,manifest=preview;before=core.snapshot()
        server=ControlServer(core,port=0,now_ns=lambda:10);server.expect_schema_version('2.4')
        host=SessionRuntimeHost(core,server)
        cap=TDOperatorCapability.development(manifest['session_id'],'TD-SYNTHETIC-CLIENT')
        if case!='disabled':host.enable_td_operator_requests(cap)
        await server.start()
        client=TDOperatorClient(cap.session_id,'OTHER-CLIENT' if case=='wrong_client' else cap.client_instance_id,
                                'x'*43 if case=='bad_token' else cap.token)
        try:
            with pytest.raises(ValueError,match='PAIRING_REJECTED'):
                await client.connect('127.0.0.1',server.bound_port)
            assert core.snapshot()==before
            assert not [e for e in core.core.session_event_log if e.event_type=='manual_mark']
        finally:
            await client.close();await server.close()
    asyncio.run(run())


def test_frame_bridge_pairs_submits_without_blocking_and_closes_owned_loop(preview):
    async def run():
        core,_,_,manifest=preview
        server=ControlServer(core,port=0,now_ns=lambda:10);host=SessionRuntimeHost(core,server)
        cap=TDOperatorCapability.development(manifest['session_id'],'TD-SYNTHETIC-BRIDGE')
        host.enable_td_operator_requests(cap);await server.start();bridge=OperatorBridge()
        async def until(predicate):
            async with asyncio.timeout(2):
                while not predicate():bridge.poll();await asyncio.sleep(.001)
        try:
            bridge.pair(dict(session_id=cap.session_id,client_instance_id=cap.client_instance_id,
                             capability_token=cap.token,port=server.bound_port))
            await until(lambda:bridge.view.can_request)
            bridge.submit('manual_mark')
            assert bridge.view.pending['status']=='waiting'
            await until(lambda:bridge.view.pending is None)
            assert bridge.view.history[-1]['text']=='人工标记已记录'
            before=core.snapshot();bridge.view.ask_abort();bridge.view.cancel_abort()
            assert core.snapshot()==before
        finally:
            future=bridge.close()
            if future is not None:await asyncio.wrap_future(future)
            bridge._thread.join(2)
            assert not bridge._thread.is_alive()
            await server.close()
    asyncio.run(run())
