"""Real TD Python / TCP / durable host proof with synthetic gates and Unity ACK."""
import argparse
import asyncio
from copy import deepcopy
import json
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parents[4]
sys.path.insert(0,str(ROOT/'agent/modules'))
from communication.contracts.generate_v24_consumer_fixtures import control_trace, SyntheticExposure
from srp_session_core import SessionCore, RuntimeDependencies
from srp_session_core.models import PreparedWilliamsAssignmentBundle
from srp_session_core.operator_requests import TDOperatorCapability
from srp_session_core.transport import ControlServer, SessionRuntimeHost
from srp_session_store import DurableManifestStore, RecordingSessionCore, ReplayReader, SessionReplayer


def registry(text):
    with (ROOT.parent/'全局端口注册表.md').open('a',encoding='utf-8') as file:
        file.write('\n2026-11-06 SRP T-02原生消费者验证：'+text+'\n')


async def scenario(out,arm,td_python):
    manifest=deepcopy(control_trace(arm)[0]['payload']['manifest'])
    manifest['session_id']='S-SYNTHETIC-TD-'+('A' if arm=='fixed_open_loop' else 'B')
    assignment=PreparedWilliamsAssignmentBundle(allocation_index=manifest['allocation_index'],
        randomization_list_hash=manifest['randomization_list_hash'],weather_sequence=tuple(manifest['weather_sequence']),
        reservation_id='RSV-SYNTHETIC-TD',permit_id='PERMIT-SYNTHETIC-TD',
        pre_measurement_receipt_id=manifest['pre_measurement_receipt_id'],
        allocation_metadata=dict(block_size=8,order_id=1,remaining_cells_before=8,
          arm_behavior_probability=.5,joint_cell_probability=.125,order_probability_given_arm=.25))
    store=DurableManifestStore.development(out/'recording')
    deps=RuntimeDependencies.development();deps.manifest_store=store;deps.exposure_gate=SyntheticExposure()
    core=RecordingSessionCore(SessionCore(dependencies=deps),store)
    server=ControlServer(core,port=0);server.expect_schema_version('2.4');host=SessionRuntimeHost(core,server)
    await server.start();port=server.bound_port
    registry(f'{arm}仅127.0.0.1 TCP {port}，OS动态端口；无UDP/设备/TOE界面，结束关闭。')
    async def unity():
        reader,writer=await asyncio.open_connection('127.0.0.1',port)
        try:
            writer.write(json.dumps(dict(transport_type='hello',transport_version='1.0',schema_version='2.4',
                                        role='unity',client_instance_id='SYNTHETIC-UNITY-ACK')).encode()+b'\n')
            await writer.drain();assert json.loads(await reader.readline())['accepted']
            while raw:=await reader.readline():
                event=json.loads(raw);assert event['event_type'] in ('prepare','abort')
                now=time.monotonic_ns()
                ack=dict(schema_version='2.4',message_type='ack',session_id=manifest['session_id'],
                    event_id=event['event_id'],received_monotonic_ns=now,applied_monotonic_ns=now,
                    unity_frame=event['control_seq'],result='applied',error_code=None)
                writer.write(json.dumps(ack).encode()+b'\n');await writer.drain()
                if event['event_type']=='abort':break
        finally:writer.close();await writer.wait_closed()
    unity_task=asyncio.create_task(unity())
    try:
        await host.prepare(manifest,assignment,time.monotonic_ns())
        cap=TDOperatorCapability.development(manifest['session_id'],'TD-SYNTHETIC-NATIVE')
        host.enable_td_operator_requests(cap)
        process=await asyncio.create_subprocess_exec(str(td_python),'-B','-X','utf8',
            str(Path(__file__).with_name('probe_td_operator_client.py')),
            stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
        config=dict(session_id=manifest['session_id'],client_instance_id=cap.client_instance_id,
                    capability_token=cap.token,port=port)
        stdout,stderr=await process.communicate(json.dumps(config).encode())
        if process.returncode:raise RuntimeError('TD Python probe failed: '+stderr.decode('utf-8','replace'))
        native=json.loads(stdout)
        summary=core.finish('SYNTHETIC_OPERATOR_PROBE',time.monotonic_ns())
        store.archive.seal(summary,time.monotonic_ns());store.archive.close()
        reader=ReplayReader.open(out/'recording',manifest['session_id'])
        integrity=reader.verify(mode='strict');replay=SessionReplayer(reader).replay_core()
        records=list(reader.iter_l1());assert cap.token not in json.dumps(records)
        result=dict(scope='REAL_TD_PYTHON_TCP_DURABLE_HOST_SYNTHETIC_GATES_AND_UNITY_ACK_NO_UI_OR_DEVICE',
            arm=arm,core_status=summary.status,archive_valid=integrity.valid,replay_valid=replay.valid,
            request_records=sum(r['record_type']=='td_operator_request' for r in records),
            result_records=sum(r['record_type']=='td_operator_result' for r in records),
            capability_token_recorded=False,native=native)
        assert result['archive_valid'] and result['replay_valid'] and result['request_records']==result['result_records']==2
        (out/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        return result
    finally:
        await server.close();await unity_task
        if store.archive is not None:store.archive.close()
        registry(f'{arm} TCP {port}测试监听关闭，TD Python子进程已退出，未启UDP。')


async def main():
    parser=argparse.ArgumentParser();parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--td-python',type=Path,default=Path('D:/TouchDesigner/bin/python.exe'));args=parser.parse_args()
    out=args.out.resolve()
    if not out.is_relative_to(ROOT/'agent/local') or out.exists():raise ValueError('Use a new project-local output')
    out.mkdir(parents=True)
    reports=[]
    for arm in ('fixed_open_loop','native_bounded_adaptive'):
        target=out/arm;target.mkdir();reports.append(await scenario(target,arm,args.td_python))
    (out/'results.json').write_text(json.dumps(reports,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps([dict(arm=r['arm'],python=r['native']['python_version'],requests=r['request_records'],
                          archive=r['archive_valid'],replay=r['replay_valid']) for r in reports]))


if __name__=='__main__':asyncio.run(main())
