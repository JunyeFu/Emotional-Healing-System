"""Launch a private native TD candidate with an in-memory paired synthetic host."""
import argparse
import asyncio
from copy import deepcopy
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import time

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / 'agent/modules'))
from communication.contracts.generate_v24_consumer_fixtures import control_trace, SyntheticExposure
from srp_session_core import SessionCore, RuntimeDependencies
from srp_session_core.models import PreparedWilliamsAssignmentBundle
from srp_session_core.operator_requests import TDOperatorCapability
from srp_session_core.transport import ControlServer, SessionRuntimeHost
from srp_session_store import DurableManifestStore, RecordingSessionCore, ReplayReader, SessionReplayer


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def prepare_toe(out, reopen=None):
    td = out / 'td'; td.mkdir()
    source = Path(reopen).resolve() if reopen else REPO / 'agent/modules/touchdesigner/t01_telemetry_panel/T01_TelemetryPanel.toe'
    original = source.read_bytes()
    toe = td / 'T02_OperatorProbe.toe'; toe.write_bytes(original)
    if reopen:
        return toe, source, original
    tools = Path('D:/TouchDesigner/bin')
    expansion = subprocess.run([str(tools / 'toeexpand.exe'), str(toe)], capture_output=True)
    node = Path(str(toe) + '.dir') / 'project1/T01_TelemetryPanel/Runtime/render_execute.text'
    raw = node.read_bytes()
    if raw[:2] != b'2\n' or raw[27:28] != b'\n' or struct.unpack('>I', raw[23:27])[0] != len(raw[27:]):
        raise ValueError('UNEXPECTED_NATIVE_DAT_FORMAT')
    builder = Path(__file__).with_name('build_operator_workbench.py')
    candidate = td / 'T02_OperatorWorkbench.candidate.toe'
    code = f'''from pathlib import Path
import json,traceback
_t02_built=False
def onFrameStart(frame):
    global _t02_built
    if _t02_built:return
    _t02_built=True
    try:
        p=Path({str(builder)!r})
        ns=dict(globals(),__file__=str(p),__name__='t02_private_build')
        exec(compile(p.read_text(encoding='utf-8'),str(p),'exec'),ns)
        ns['build'](Path({str(candidate)!r}))
    except Exception:
        Path({str(out/'error.json')!r}).write_text(json.dumps({{'error':traceback.format_exc()}}),encoding='utf-8')
        me.par.active=False
        raise
'''.encode('utf-8')
    node.write_bytes(raw[:23] + struct.pack('>I', len(code) + 1) + b'\n' + code)
    collapse = subprocess.run([str(tools / 'toecollapse.exe'), str(toe)], capture_output=True)
    write(out / 'native-tool-result.json', dict(expand_returncode=expansion.returncode, collapse_returncode=collapse.returncode))
    if toe.read_bytes() == original:
        raise RuntimeError('NATIVE_COLLAPSE_DID_NOT_UPDATE_PRIVATE_PROJECT')
    return toe, source, original


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--reopen', type=Path)
    parser.add_argument('--unpaired', action='store_true')
    args = parser.parse_args(); out = args.out.resolve()
    if not out.is_relative_to(REPO / 'agent/local') or out.exists():
        raise ValueError('Use a new project-local probe output')
    out.mkdir(parents=True)
    toe, source, original = prepare_toe(out, args.reopen)
    manifest = deepcopy(control_trace('native_bounded_adaptive')[0]['payload']['manifest'])
    manifest['session_id'] = 'S-SYNTHETIC-T02-WORKBENCH'
    assignment = PreparedWilliamsAssignmentBundle(allocation_index=manifest['allocation_index'],
        randomization_list_hash=manifest['randomization_list_hash'], weather_sequence=tuple(manifest['weather_sequence']),
        reservation_id='RSV-SYNTHETIC-UI', permit_id='PERMIT-SYNTHETIC-UI',
        pre_measurement_receipt_id=manifest['pre_measurement_receipt_id'],
        allocation_metadata=dict(block_size=8, order_id=1, remaining_cells_before=8,
            arm_behavior_probability=.5, joint_cell_probability=.125, order_probability_given_arm=.25))
    store = DurableManifestStore.development(out / 'recording')
    deps = RuntimeDependencies.development(); deps.manifest_store = store; deps.exposure_gate = SyntheticExposure()
    core = RecordingSessionCore(SessionCore(dependencies=deps), store)
    server = ControlServer(core, port=0); server.expect_schema_version('2.4'); host = SessionRuntimeHost(core, server)
    await server.start(); port = server.bound_port
    with (REPO.parent / '全局端口注册表.md').open('a', encoding='utf-8') as file:
        file.write(f'\n2026-11-06 SRP T-02 UI探针：127.0.0.1 TCP {port}动态控制；TD只读UDP5005已预查空闲并登记，MCP9981不启动。\n')
    async def unity():
        reader, writer = await asyncio.open_connection('127.0.0.1', port)
        try:
            writer.write(json.dumps(dict(transport_type='hello', transport_version='1.0', schema_version='2.4',
                role='unity', client_instance_id='SYNTHETIC-UI-UNITY')).encode() + b'\n'); await writer.drain()
            assert json.loads(await reader.readline())['accepted']
            while raw := await reader.readline():
                event = json.loads(raw); now = time.monotonic_ns()
                ack = dict(schema_version='2.4', message_type='ack', session_id=manifest['session_id'],
                    event_id=event['event_id'], received_monotonic_ns=now, applied_monotonic_ns=now,
                    unity_frame=event['control_seq'], result='applied', error_code=None)
                writer.write(json.dumps(ack).encode() + b'\n'); await writer.drain()
                if event['event_type'] == 'abort':break
        finally:writer.close(); await writer.wait_closed()
    unity_task = asyncio.create_task(unity()); process = None
    try:
        await host.prepare(manifest, assignment, time.monotonic_ns())
        cap = TDOperatorCapability.development(manifest['session_id'], 'TD-SYNTHETIC-WORKBENCH')
        gateway = host.enable_td_operator_requests(cap)
        env = dict(os.environ, SRP_T02_UI_PROBE_ROOT=str(out))
        if not args.unpaired:
            env['SRP_T02_PAIRING'] = json.dumps(dict(session_id=cap.session_id, client_instance_id=cap.client_instance_id,
                                                   capability_token=cap.token, port=port))
        startup = subprocess.STARTUPINFO(); startup.dwFlags = subprocess.STARTF_USESHOWWINDOW; startup.wShowWindow = 0
        process = subprocess.Popen(['D:/TouchDesigner/bin/TouchDesigner.exe', str(toe)], env=env, startupinfo=startup,
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        write(out / 'live.json', dict(pid=process.pid, port=port, session_id=manifest['session_id'], probe_root=str(out),
                                     candidate=str(out / 'td/T02_OperatorWorkbench.candidate.toe')))
        handled = None; ready = False
        while process.poll() is None:
            if (out / 'error.json').exists():raise RuntimeError((out / 'error.json').read_text(encoding='utf-8'))
            if not ready and (out / 'ui-ready.json').exists():
                ready = True; print('TD_UI_READY ' + str(out), flush=True)
            command = out / 'backend-command.json'
            if command.exists():
                value = json.loads(command.read_text(encoding='utf-8'))
                if value['id'] != handled:
                    handled = value['id']; kind = value['kind']
                    if kind == 'stop':break
                    if kind == 'revoke':gateway.revoked = True
                    elif kind == 'reauthorize':gateway.revoked = False
                    elif kind != 'state':raise ValueError('UNKNOWN_BACKEND_PROBE_COMMAND')
                    rows = list(ReplayReader.open(out / 'recording', manifest['session_id']).iter_l1())
                    write(out / ('backend-' + handled + '.json'), dict(core_status=core.snapshot().status.value,
                        manual_marks=sum(r['record_type']=='session_event' and r['payload']['event_type']=='manual_mark' for r in rows),
                        requests=sum(r['record_type']=='td_operator_request' for r in rows)))
            await asyncio.sleep(.1)
        if process.poll() is not None and process.returncode:
            raise RuntimeError('OWNED_TD_EXITED_' + str(process.returncode))
        summary = core.finish('SYNTHETIC_UI_PROBE_END', time.monotonic_ns())
        store.archive.seal(summary, time.monotonic_ns()); store.archive.close()
        reader = ReplayReader.open(out / 'recording', manifest['session_id'])
        rows = list(reader.iter_l1()); assert cap.token not in json.dumps(rows)
        assert original == source.read_bytes()
        write(out / 'host-result.json', dict(scope='NATIVE_TD_UI_SYNTHETIC_HOST_AND_UNITY_ACK_NO_DEVICE_OR_HUMAN_ACCEPTANCE',
            archive_valid=reader.verify(mode='strict').valid, replay_valid=SessionReplayer(reader).replay_core().valid,
            original_toe_preserved=True, capability_token_recorded=False, core_status=summary.status))
    finally:
        if process is not None and process.poll() is None:process.terminate(); process.wait()
        if not unity_task.done():unity_task.cancel()
        await asyncio.gather(unity_task, return_exceptions=True)
        await server.close()
        if store.archive is not None:store.archive.close()
        with (REPO.parent / '全局端口注册表.md').open('a', encoding='utf-8') as file:
            file.write(f'\n2026-11-06 SRP T-02 UI探针结束：TCP {port}关闭，确切任务TD进程退出；UDP5005待最终核对。\n')


if __name__ == '__main__':asyncio.run(main())
